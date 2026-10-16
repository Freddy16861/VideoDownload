import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from yt_dlp.networking import Request, Response
from yt_dlp.networking.exceptions import TransportError
from app.services import download_manager as dm
from app.services.errors import DownloadFailure
from app.extractors.bilibili_mirrors import RangeValidator

class IntegrityTests(unittest.TestCase):
    def test_expected_audio_is_required_but_silent_original_is_allowed(self):
        data={'streams':[{'codec_type':'video','width':640,'height':360}],'format':{'duration':'10'}}
        result=subprocess.CompletedProcess([],0,json.dumps(data),'')
        with patch.object(dm.subprocess,'run',return_value=result):
            dm._probe('fixture.mp4',expected_duration=10)
            with self.assertRaises(DownloadFailure):dm._probe('fixture.mp4',expected_audio=True)

    def test_unknown_duration_nan_and_short_media_cannot_pass(self):
        for duration in ('NaN','2'):
            data={'streams':[{'codec_type':'video','width':640,'height':360}],'format':{'duration':duration}}
            with patch.object(dm.subprocess,'run',return_value=subprocess.CompletedProcess([],0,json.dumps(data),'')):
                with self.assertRaises(RuntimeError):dm._probe('fixture.mp4',expected_duration=10)

    def test_readable_metadata_with_decode_error_fails_strict_validation(self):
        data={'streams':[{'codec_type':'video','width':640,'height':360}],'format':{'duration':'10'}}
        with patch.object(dm.subprocess,'run',side_effect=[subprocess.CompletedProcess([],0,json.dumps(data),''),subprocess.CompletedProcess([],1)]):
            with self.assertRaises(DownloadFailure):dm._probe('fixture.mp4',strict=True)

    def test_actual_media_basic_and_strict(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'video.mp4'
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=s=160x90:d=1','-c:v','mpeg4',str(path)],check=True)
            dm._probe(path,strict=True,expected_duration=1)
            with self.assertRaises(DownloadFailure):dm._probe(path,expected_audio=True)

class RangeTests(unittest.TestCase):
    def response(self,headers,status=206):return Response(io.BytesIO(b'123'), 'https://cdn.example/v',headers,status=status)
    def test_bad_or_ignored_ranges_never_append(self):
        request=Request('https://cdn.example/v',headers={'Range':'bytes=3-5'})
        bad=[({'Content-Range':'bytes 0-2/9','Content-Length':'3'},206),
             ({'Content-Length':'9'},200),
             ({'Content-Range':'bytes 3-5/9','Content-Length':'2'},206)]
        for headers,status in bad:
            with self.assertRaises(TransportError):RangeValidator().validate(request,self.response(headers,status))

    def test_object_change_between_chunks_is_rejected(self):
        validator=RangeValidator()
        validator.validate(Request('https://cdn.example/v',headers={'Range':'bytes=0-2'}),self.response({'Content-Range':'bytes 0-2/9','ETag':'one'}))
        for total,etag in ((10,'one'),(9,'two')):
            with self.assertRaises(TransportError):
                validator.validate(Request('https://cdn.example/v',headers={'Range':'bytes=3-5'}),self.response({'Content-Range':f'bytes 3-5/{total}','ETag':etag}))

class ResponseLengthTests(unittest.TestCase):
    def test_content_range_still_bounds_a_response_without_content_length(self):
        from app.extractors.bilibili_mirrors import CompleteResponse
        response=Response(io.BytesIO(b'ab'),'https://cdn.example/v',{'Content-Range':'bytes 0-4/9'},status=206)
        checked=CompleteResponse(response)
        self.assertEqual(checked.read(5),b'ab')
        with self.assertRaises(TransportError):checked.read(5)

    def test_overlong_response_is_rejected(self):
        from app.extractors.bilibili_mirrors import CompleteResponse
        checked=CompleteResponse(Response(io.BytesIO(b'abcdef'),'https://cdn.example/v',{'Content-Length':'3'}))
        with self.assertRaises(TransportError):checked.read(9)

    def test_known_etag_survives_a_chunk_with_no_etag(self):
        validator=RangeValidator()
        def piece(start,etag=None):
            headers={'Content-Range':f'bytes {start}-{start+2}/9'}
            if etag:headers['ETag']=etag
            return Response(io.BytesIO(b'123'),'https://cdn.example/v',headers,status=206)
        for start,etag in ((0,'old'),(3,None)):
            validator.validate(Request('https://cdn.example/v',headers={'Range':f'bytes={start}-{start+2}'}),piece(start,etag))
        with self.assertRaises(TransportError):validator.validate(Request('https://cdn.example/v',headers={'Range':'bytes=6-8'}),piece(6,'new'))
