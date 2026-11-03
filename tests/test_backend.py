import asyncio
import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from fastapi.testclient import TestClient
from starlette.requests import Request
from app.main import app
from app.services import safe_http as net, stream_proxy as stream, download_manager as dm
from app.services import jobs
from app.extractors import kuaishou_engine as ks
from app.extractors import douyin_engine as dy
from app.extractors import xhs_engine as xhs

def upstream(data=b'fixture', status=200, headers=None, url='https://public.example/media'):
    obj = SimpleNamespace(status_code=status, headers=headers or {}, url=url,
                          iter_content=lambda **kwargs:iter([data]), close=lambda:None)
    return obj

PUBLIC = [('public.example',443,['93.184.216.34'])]

class NetworkTests(unittest.TestCase):
    def test_multicast_rejected(self):
        self.assertFalse(net._public_ip('224.0.0.1'))

    def test_supplied_cookies_scoped_and_read_only(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'cookies.txt'
            text='# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tFALSE\t0\tAUTH\ttest\n.example.com\tTRUE\t/\tFALSE\t0\tOTHER\tprivate\n.youtube.com\tTRUE\t/\tFALSE\t1\tEXPIRED\texpired\n'
            p.write_text(text,encoding='utf-8')
            jar=net.scoped_cookiejar(p,'youtube')
            self.assertEqual([c.name for c in jar],['AUTH'])
            with net.SecureYoutubeDL({'cookiefile':str(p),'orbit_platform':'youtube','quiet':True,'proxy':''}):pass
            self.assertEqual(p.read_text(encoding='utf-8'),text)

    def test_rejects_private_credentials_and_ports(self):
        for url in ['file:///tmp/a','http://127.0.0.1/a','http://user:pw@example.com/a','https://example.com:9000/a']:
            self.assertFalse(net.is_safe_url(url))

    def test_dns_failure_closed(self):
        with patch.object(net.socket,'getaddrinfo',side_effect=OSError('DNS failed')):
            self.assertFalse(net.is_safe_url('https://example.com/a'))

    def test_redirect_loop_is_error(self):
        r=upstream(status=302,headers={'Location':'/media'})
        with patch.object(net,'public_addresses',return_value=PUBLIC[0]),patch.object(net.requests,'get',return_value=r):
            with self.assertRaisesRegex(RuntimeError,'循环'):
                net.safe_get(r.url,stream=True)

    def test_valid_redirect_reads_final_payload_and_pins_ip(self):
        redirect=upstream(status=302,headers={'Location':'/final'})
        final=upstream(data=b'actual media',url='https://public.example/final')
        with patch.object(net,'public_addresses',return_value=PUBLIC[0]),patch.object(net.requests,'get',side_effect=[redirect,final]) as get:
            response=net.safe_get(redirect.url,stream=True)
            self.assertEqual(b''.join(response.iter_content()),b'actual media')
            self.assertEqual(get.call_count,2)
            self.assertFalse(get.call_args.kwargs['allow_redirects'])
            self.assertIn(b'public.example:443:93.184.216.34',get.call_args.kwargs['curl_options'][net.CurlOpt.RESOLVE])

    def test_redirect_to_private_never_requested(self):
        r=upstream(status=302,headers={'Location':'http://127.0.0.1/a'})
        with patch.object(net,'public_addresses',side_effect=[PUBLIC[0],net.UnsafeURL('private')]),patch.object(net.requests,'get',return_value=r) as get:
            with self.assertRaises(net.UnsafeURL): net.safe_get(r.url,stream=True)
            self.assertEqual(get.call_count,1)

    def test_connection_time_resolver_denies_rebinding(self):
        token=net._guard.set(True)
        try:
            with patch.object(net,'_resolver',return_value=[(2,1,6,'',('127.0.0.1',443))]):
                with self.assertRaises(net.UnsafeURL):net._guarded_resolver('public.example',443)
        finally:net._guard.reset(token)

    def test_page_size_bounded(self):
        with patch.object(net,'public_addresses',return_value=PUBLIC[0]),patch.object(net.requests,'get',return_value=upstream(b'x'*(4*1024*1024+1))):
            with self.assertRaisesRegex(RuntimeError,'大小'):net.safe_get('https://public.example/a')

    def test_redirect_does_not_leak_credentials(self):
        redirect=upstream(status=302,headers={'Location':'https://other.example/final'})
        with patch.object(net,'public_addresses',return_value=PUBLIC[0]),patch.object(net.requests,'get',side_effect=[redirect,upstream()]) as get:
            net.safe_get('https://public.example/start',stream=True,headers={'Cookie':'guest=test','Authorization':'test'})
            self.assertNotIn('Cookie',get.call_args.kwargs['headers'])
            self.assertNotIn('Authorization',get.call_args.kwargs['headers'])

class MediaTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory(prefix='orbit-test-')
        cls.folder=Path(cls.temp.name)
        cls.audio=cls.folder/'audio.m4a';cls.video=cls.folder/'video.mp4'
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','sine=frequency=440:duration=1','-c:a','aac','-y',str(cls.audio)],check=True)
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=blue:s=160x90:r=10:d=1','-i',str(cls.audio),'-c:v','mpeg4','-c:a','copy','-shortest','-y',str(cls.video)],check=True)
    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()

    async def consume(self,response):
        data=b''
        async for chunk in response.body_iterator:data+=chunk
        if response.background:await response.background()
        return data

    async def test_mp3_actual_codec(self):
        with patch.object(stream,'safe_get',return_value=upstream(self.audio.read_bytes())):
            response=await stream.stream_media(Request({'type':'http','headers':[]}), 'https://public.example/a','audio.mp3')
            self.assertEqual(response.status_code,200)
            path=self.folder/'out.mp3';path.write_bytes(await self.consume(response))
            dm._probe(path,audio=True)

    async def test_mute_actual_tracks(self):
        with patch.object(stream,'safe_get',return_value=upstream(self.video.read_bytes())):
            response=await stream.stream_media(Request({'type':'http','headers':[]}), 'https://public.example/a','video.mp4',mute=True)
            self.assertEqual(response.status_code,200)
            path=self.folder/'muted.mp4';path.write_bytes(await self.consume(response))
            dm._probe(path,muted=True)

    async def test_invalid_media_fails_before_200(self):
        with patch.object(stream,'safe_get',return_value=upstream(b'broken media')):
            response=await stream.stream_media(Request({'type':'http','headers':[]}), 'https://public.example/a','audio.mp3')
            self.assertEqual(response.status_code,502)

    async def test_upstream_404_not_transcoded(self):
        with patch.object(stream,'safe_get',return_value=upstream(b'error',status=404)),patch.object(stream.subprocess,'run') as run:
            response=await stream.stream_media(Request({'type':'http','headers':[]}), 'https://public.example/a','audio.mp3')
            self.assertEqual(response.status_code,404);run.assert_not_called()

    async def test_transform_range_not_forwarded(self):
        with patch.object(stream,'safe_get',return_value=upstream(self.audio.read_bytes())) as get:
            response=await stream.stream_media(Request({'type':'http','headers':[(b'range',b'bytes=20-30')]}), 'https://public.example/a','audio.mp3')
            await self.consume(response)
            self.assertNotIn('Range',get.call_args.kwargs['headers'])
            self.assertNotIn('Content-Range',response.headers)

    async def test_limit_rejects_and_releases_slot(self):
        with patch.object(stream,'safe_get',return_value=upstream(headers={'Content-Length':str(stream.MAX_BYTES+1)})):
            response=await stream.stream_media(Request({'type':'http','headers':[]}), 'https://public.example/a','video.mp4')
            self.assertEqual(response.status_code,413)

    async def test_truncated_direct_stream_errors(self):
        with patch.object(stream,'safe_get',return_value=upstream(b'123',headers={'Content-Length':'9'})):
            response=await stream.stream_media(Request({'type':'http','headers':[]}), 'https://public.example/a','video.mp4')
            with self.assertRaisesRegex(RuntimeError,'不完整'):await self.consume(response)

    async def test_repeated_failures_release_budget(self):
        for _ in range(3):
            with patch.object(stream,'safe_get',return_value=upstream(b'broken media')):
                response=await stream.stream_media(Request({'type':'http','headers':[]}), 'https://public.example/a','audio.mp3')
                self.assertEqual(response.status_code,502)
        with patch.object(stream,'safe_get',return_value=upstream(self.audio.read_bytes())):
            response=await stream.stream_media(Request({'type':'http','headers':[]}), 'https://public.example/a','audio.mp3')
            self.assertEqual(response.status_code,200);await self.consume(response)

    async def test_cancel_during_open_releases_upstream(self):
        closed=[]
        r=upstream();r.close=lambda:closed.append(True)
        def slow_open(*args,**kwargs):
            time.sleep(0.15)
            return r
        with patch.object(stream,'safe_get',side_effect=slow_open):
            task=asyncio.create_task(stream.stream_media(Request({'type':'http','headers':[]}), 'https://public.example/a','video.mp4'))
            await asyncio.sleep(0.02);task.cancel()
            with self.assertRaises(asyncio.CancelledError):await task
            await asyncio.sleep(0.2)
        self.assertTrue(closed)

    async def test_empty_source_fails_before_success(self):
        with patch.object(stream,'safe_get',return_value=upstream(b'')):
            response=await stream.stream_media(Request({'type':'http','headers':[]}), 'https://public.example/a','video.mp4')
            self.assertEqual(response.status_code,502)

    async def test_html_not_saved_as_video(self):
        with patch.object(stream,'safe_get',return_value=upstream(b'<html>blocked</html>',headers={'Content-Type':'text/html'})):
            response=await stream.stream_media(Request({'type':'http','headers':[]}), 'https://public.example/a','video.mp4')
            self.assertEqual(response.status_code,502)

    async def test_cancel_during_conversion_releases_budget(self):
        def chunks(**kwargs):
            time.sleep(0.15)
            yield self.audio.read_bytes()
        r=upstream();r.iter_content=chunks
        with patch.object(stream,'safe_get',return_value=r):
            task=asyncio.create_task(stream.stream_media(Request({'type':'http','headers':[]}), 'https://public.example/a','audio.mp3'))
            await asyncio.sleep(0.03);task.cancel()
            with self.assertRaises(asyncio.CancelledError):await task
            await asyncio.sleep(0.2)
        with patch.object(stream,'safe_get',return_value=upstream(self.audio.read_bytes())):
            response=await stream.stream_media(Request({'type':'http','headers':[]}), 'https://public.example/a','audio.mp3')
            self.assertEqual(response.status_code,200);await self.consume(response)

    async def test_asgi_disconnect_closes_stream(self):
        closed=[];r=upstream(b'media');r.close=lambda:closed.append(True)
        with patch.object(stream,'safe_get',return_value=r):
            response=await stream.stream_media(Request({'type':'http','headers':[]}), 'https://public.example/a','video.mp4')
        async def send(message):raise OSError('disconnected')
        async def receive():return {'type':'http.disconnect'}
        with self.assertRaises(Exception):
            await response({'type':'http','method':'GET','asgi':{'spec_version':'2.4'},'headers':[]},receive,send)
        self.assertTrue(closed)

class FileTests(unittest.IsolatedAsyncioTestCase):
    async def test_counted_readers_survive_long_transfer(self):
        with tempfile.TemporaryDirectory() as td,patch.object(dm,'_active_file_leases',{}):
            p=Path(td)/'video.mp4';p.write_bytes(b'abcdef')
            a=dm.ManagedFileResponse(p);b=dm.ManagedFileResponse(p)
            with patch.object(dm.time,'time',return_value=time.time()+100000):
                self.assertTrue(dm.is_file_active(p));self.assertFalse(dm.cleanup_file(p))
            dm.release_file_lease(p);self.assertTrue(dm.is_file_active(p))
            dm.release_file_lease(p);self.assertFalse(dm.is_file_active(p))

    async def test_response_release_on_send_failure(self):
        with tempfile.TemporaryDirectory() as td,patch.object(dm,'_active_file_leases',{}):
            p=Path(td)/'video.mp4';p.write_bytes(b'abcdef');r=dm.ManagedFileResponse(p)
            async def send(message):raise RuntimeError('disconnected')
            async def receive():return {'type':'http.disconnect'}
            with self.assertRaises(RuntimeError):await r({'type':'http','method':'GET','headers':[],'extensions':{}},receive,send)
            self.assertFalse(dm.is_file_active(p))

    async def test_old_generation_does_not_delete_new(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'video.mp4';p.write_bytes(b'old');g=dm.generation(p);mtime=p.stat().st_mtime
            p.write_bytes(b'new generation');os.utime(p,(mtime+0.5,mtime+0.5))
            self.assertFalse(dm.cleanup_file(p,expected_generation=g));self.assertTrue(p.exists())

class ApiTests(unittest.TestCase):
    def test_private_inputs_rejected(self):
        client=TestClient(app)
        response=client.post('/api/parse',json={'url':'http://127.0.0.1/private'})
        self.assertEqual(response.json()['status'],'error')
        response=client.post('/api/prepare',json={'url':'http://127.0.0.1/private'})
        self.assertEqual(response.status_code,403)

    def test_cross_site_rejected(self):
        client=TestClient(app)
        r=client.post('/api/parse',json={'url':'http://127.0.0.1/a'},headers={'Origin':'https://evil.example'})
        self.assertEqual(r.status_code,403)

    def test_running_engine_update_disabled(self):
        self.assertEqual(TestClient(app).post('/api/system/update').status_code,409)

    def test_file_range_and_reader_release(self):
        with tempfile.TemporaryDirectory() as td,patch('app.main.TEMP_DIR',Path(td)),patch.object(dm,'_active_file_leases',{}):
            p=Path(td)/'video.mp4';p.write_bytes(b'abcdef')
            r=TestClient(app).get('/api/file/video.mp4',headers={'Range':'bytes=1-3'})
            self.assertEqual(r.status_code,206);self.assertEqual(r.content,b'bcd');self.assertFalse(dm.is_file_active(p))

    def test_if_range_etag_stable_after_read(self):
        with tempfile.TemporaryDirectory() as td,patch('app.main.TEMP_DIR',Path(td)),patch.object(dm,'_active_file_leases',{}):
            p=Path(td)/'video.mp4';p.write_bytes(b'abcdef')
            client=TestClient(app);first=client.get('/api/file/video.mp4')
            partial=client.get('/api/file/video.mp4',headers={'Range':'bytes=2-4','If-Range':first.headers['etag']})
            self.assertEqual(partial.status_code,206);self.assertEqual(partial.content,b'cde')

    def test_logs_not_downloadable(self):
        self.assertEqual(TestClient(app).get('/api/file/anything.log').status_code,404)

    def test_health_does_not_claim_platforms_available(self):
        r=TestClient(app).get('/api/health').json()
        self.assertFalse(r['automatic_upgrade']);self.assertIn('separate',r['platform_availability'])

    def test_optional_key_enforced(self):
        with patch.dict(os.environ,{'ORBIT_API_KEY':'unit-test-key'}):
            client=TestClient(app)
            self.assertEqual(client.get('/api/health').status_code,401)
            self.assertEqual(client.get('/api/health',headers={'x-api-key':'unit-test-key'}).status_code,200)

class JobTests(unittest.IsolatedAsyncioTestCase):
    async def test_ready_job_has_real_result(self):
        with tempfile.TemporaryDirectory() as td,patch.object(jobs,'_jobs',{}):
            p=Path(td)/'result.mp4';p.write_bytes(b'fixture')
            async def prepare(*args,**kwargs):return str(p)
            with patch.object(dm,'prepare_download',prepare):
                result=await jobs.create_job('https://public.example/a','title','360',False)
                await jobs._jobs[result['id']]['task']
            result=jobs.snapshot(result['id'])
            self.assertEqual(result['status'],'ready');self.assertEqual(result['bytes'],7)
            self.assertEqual(result['download_url'],'/api/file/result.mp4?filename=title.mp4')

    async def test_job_cancel_stops_owned_download(self):
        async def prepare(*args,**kwargs):await asyncio.Event().wait()
        with patch.object(jobs,'_jobs',{}),patch.object(dm,'prepare_download',prepare),patch.object(dm,'cancel_download') as stop:
            result=await jobs.create_job('https://public.example/a','title','360',False)
            await asyncio.sleep(0)
            result=await jobs.cancel_job(result['id'])
            self.assertEqual(result['status'],'cancelled');stop.assert_not_called()

class WorkerTests(unittest.TestCase):
    def test_same_resolution_prefers_reported_bitrate(self):
        from app.services.safe_http import SecureYoutubeDL
        low={'format_id':'z-low','url':'https://public.example/low','width':720,'height':1280,'vcodec':'unknown','acodec':'unknown','ext':'mp4','tbr':500}
        high={**low,'format_id':'a-high','url':'https://public.example/high','tbr':1500}
        with SecureYoutubeDL({'quiet':True,'format_sort':['res','br']}) as ydl:
            info={'formats':[low,high]};ydl.sort_formats(info)
            selected=list(dm.select_video(info,720))
        self.assertEqual(selected[0]['format_id'],'a-high')
    def test_portrait_high_quality_not_shadowed_by_lower_stream(self):
        low={'format_id':'low','url':'https://public.example/low','width':540,'height':960,'vcodec':'h264','acodec':'aac','ext':'mp4'}
        high={**low,'format_id':'high','url':'https://public.example/high','width':1080,'height':1920,'vcodec':'vp9'}
        selected=list(dm.select_video({'formats':[low,high]},1080))
        self.assertEqual(selected[0]['format_id'],'high')

    def test_unavailable_quality_not_silently_upgraded(self):
        fmt={'format_id':'hd','url':'https://public.example/high','width':1080,'height':1920,'vcodec':'h264','acodec':'aac','ext':'mp4'}
        with self.assertRaisesRegex(RuntimeError,'画质'):list(dm.select_video({'formats':[fmt]},360))

    def test_separate_tracks_explicitly_merged(self):
        v={'format_id':'v','url':'https://public.example/video','width':640,'height':360,'vcodec':'h264','acodec':'none','ext':'mp4','protocol':'https'}
        a={'format_id':'a','url':'https://public.example/audio','vcodec':'none','acodec':'aac','ext':'m4a','protocol':'https'}
        selected=list(dm.select_video({'formats':[a,v]},360))[0]
        self.assertEqual(selected['requested_formats'],[v,a])

    def test_worker_timeout_reaps_owned_process(self):
        real=subprocess.Popen;children=[]
        def launch(command,**kwargs):
            if command[-1]=='app.services.worker':
                command=[command[0],'-c','import time;time.sleep(20)']
            proc=real(command,**kwargs);children.append(proc);return proc
        with patch.object(dm,'MAX_SECONDS',0.15),patch.object(dm.subprocess,'Popen',side_effect=launch):
            with self.assertRaisesRegex(RuntimeError,'时间限制'):
                dm._run_worker('https://public.example/a',str(dm.TEMP_DIR/'test_worker.%(ext)s'),'360',False,'generic',False)
        self.assertTrue(children);self.assertIsNotNone(children[0].poll())

    def test_budget_rejects_excess_reservation(self):
        with patch.object(dm,'MAX_DISK_BYTES',1):
            with self.assertRaisesRegex(RuntimeError,'预算'):dm.reserve_storage('over-budget',2)

class AdapterTests(unittest.TestCase):
    def test_xhs_matches_target_and_video_cover_is_not_album(self):
        target={'noteId':'target','type':'video','title':'right',
                'imageList':[{'urlDefault':'https://public.example/cover.jpg'}],
                'video':{'media':{'stream':{'h264':[{'masterUrl':'https://public.example/video','width':1280,'height':720}]}}}}
        response=upstream(url='https://www.xiaohongshu.com/explore/target?xsec_token=test')
        response.text='<script>window.__INITIAL_STATE__='+json.dumps({'note':{'noteDetailMap':{'other':{'note':{'title':'wrong'}},'target':{'note':target}}}})+'</script>'
        with patch.object(xhs,'safe_get',return_value=response),patch.object(xhs,'cookie_header',return_value=''):
            result=xhs._extract_xhs_sync(response.url)
        self.assertEqual(result.title,'right');self.assertFalse(result.gallery)
        self.assertEqual(result.formats[0].width,1280)

    def test_xhs_missing_target_never_returns_recommendation(self):
        response=upstream(url='https://www.xiaohongshu.com/explore/missing?xsec_token=test')
        response.text='<script>window.__INITIAL_STATE__='+json.dumps({'note':{'noteDetailMap':{'other':{'note':{'noteId':'other','imageList':[{'url':'https://public.example/wrong.jpg'}]}}}}})+'</script>'
        with patch.object(xhs,'safe_get',return_value=response),patch.object(xhs,'cookie_header',return_value=''):
            self.assertEqual(xhs._extract_xhs_sync(response.url).status,'error')

    def test_xhs_mobile_nested_note(self):
        response=upstream(url='https://www.xiaohongshu.com/discovery/item/target?xsec_token=test')
        response.text='<script>window.__INITIAL_STATE__='+json.dumps({'noteData':{'data':{'noteData':{'noteId':'target','type':'normal','title':'mobile','imageList':[{'url':'https://public.example/image.jpg'}]}}}})+'</script>'
        with patch.object(xhs,'safe_get',return_value=response),patch.object(xhs,'cookie_header',return_value=''):
            result=xhs._extract_xhs_sync(response.url)
        self.assertEqual(result.title,'mobile');self.assertEqual(len(result.gallery),1)

    def test_douyin_feed_never_returns_recommended_item(self):
        response=upstream();response.json=lambda:{'status_code':0,'aweme_list':[{'aweme_id':'other','video':{'play_addr':{'url_list':['https://public.example/wrong']}}}]}
        with patch.object(dy,'safe_get',return_value=response):self.assertIsNone(dy._mobile_detail('target'))

    def test_douyin_feed_backup_and_real_audio_source(self):
        first=upstream();first.json=lambda:{'status_code':0,'aweme_list':[]}
        second=upstream();second.json=lambda:{'status_code':0,'aweme_list':[{'aweme_id':'target','video':{'width':720,'height':1280,'duration':2000,'play_addr':{'url_list':['https://public.example/video']}},'music':{'play_url':{'url_list':['https://public.example/background']}}}]}
        with patch.object(dy,'safe_get',side_effect=[first,second]):result=dy._mobile_detail('target')
        self.assertEqual(result.duration,2)
        self.assertEqual(result.formats[0].quality,'720')
        self.assertEqual(result.formats[-1].direct_url,'https://public.example/video')

    def test_douyin_browser_fallback_and_cookie_guidance(self):
        from app.extractors import douyin_browser as browser
        failed=dy.ParsedResult(status='error',platform='douyin',platform_name='抖音',error='x')
        item={'aweme_id':'123','video':{'width':720,'height':1280,'play_addr':{'url_list':['https://public.example/video']}}}
        with patch.object(dy,'cached_aweme',return_value=None),patch.object(dy,'_mobile_detail',return_value=None),\
             patch.object(dy,'safe_get',side_effect=OSError()),patch.object(dy,'_extract_sync',return_value=failed):
            with patch.object(dy,'fetch_aweme',return_value=item):
                result=dy._extract_douyin_sync('https://www.douyin.com/video/123')
            self.assertEqual((result.status,result.formats[0].direct_url),('ok','https://public.example/video'))
            with patch.object(dy,'fetch_aweme',side_effect=browser.BrowserUnavailable()):
                self.assertEqual(dy._extract_douyin_sync('https://www.douyin.com/video/123').error,dy.DOUYIN_COOKIE_ERROR)
            with patch.object(dy,'fetch_aweme',side_effect=browser.PostUnavailable('抖音作品不存在')):
                self.assertEqual(dy._extract_douyin_sync('https://www.douyin.com/video/123').error,'抖音作品不存在')

    def test_douyin_browser_result_is_reused_by_the_download_worker(self):
        import os,tempfile,time
        from pathlib import Path
        from app.extractors import douyin_browser as browser
        item={'aweme_id':'123','video':{'width':720,'height':1280,'play_addr':{'url_list':['https://public.example/video']}}}
        with tempfile.TemporaryDirectory() as folder,\
             patch.object(browser,'_cache_file',side_effect=lambda aid:Path(folder)/f'douyin-detail-{aid}.json'):
            browser._store('123',item)
            self.assertEqual(browser.cached_aweme('123'),item)
            self.assertIsNone(browser.cached_aweme('456'))
            with patch.object(dy,'_mobile_detail') as feed:
                result=dy._extract_douyin_sync('https://www.douyin.com/video/123')
            feed.assert_not_called()
            self.assertEqual(result.formats[0].direct_url,'https://public.example/video')
            old=time.time()-browser.CACHE_SECONDS-1
            os.utime(Path(folder)/'douyin-detail-123.json',(old,old))
            self.assertIsNone(browser.cached_aweme('123'))

    def test_douyin_browser_matches_only_the_requested_detail(self):
        from app.extractors import douyin_browser as browser
        response=lambda url:type('R',(),{'url':url})()
        self.assertTrue(browser._is_detail(response('https://www.douyin.com/aweme/v1/web/aweme/detail/?a=1&aweme_id=123'),'123'))
        self.assertFalse(browser._is_detail(response('https://www.douyin.com/aweme/v1/web/aweme/detail/?aweme_id=1234'),'123'))
        self.assertFalse(browser._is_detail(response('https://www.douyin.com/aweme/v1/web/tab/feed/?aweme_id=123'),'123'))
        with self.assertRaises(browser.PostUnavailable):browser.fetch_aweme('../x')
        self.assertFalse(browser._is_detail(response('https://evil.example/aweme/v1/web/aweme/detail/?aweme_id=123'),'123'))
        self.assertEqual(browser._user_agent('Mozilla/5.0 HeadlessChrome/156.0 Edg/156.0'),'Mozilla/5.0 Chrome/156.0 Edg/156.0')
        self.assertIsNone(browser._post({'aweme_detail':None},'123'))

    def test_domestic_worker_uses_adapter_not_webpage_extractor(self):
        from app.extractors.domestic_media import media_info
        result=dy._build_result_from_aweme({'video':{'width':720,'height':1280,'play_addr':{'url_list':['https://public.example/video']}}})
        with patch.object(dy,'_extract_douyin_sync',return_value=result):info=media_info('https://www.douyin.com/video/123','douyin')
        self.assertEqual(info['formats'][0]['url'],'https://public.example/video')
        self.assertEqual(info['formats'][0]['width'],720)

    def test_kuaishou_desktop_shell_falls_back_to_mobile_page(self):
        shell=upstream(url='https://www.kuaishou.com/short-video/target');shell.text='window.__APOLLO_STATE__={}'
        mobile=upstream(url='https://v.m.chenzhongtech.com/fw/photo/target')
        mobile.text='window.INIT_STATE='+json.dumps({'cache':{'photo':{'photoId':'42','share_info':'photoId=target','mainMvUrls':[{'url':'https://public.example/video'}],'width':720,'height':1280}}})
        with patch.object(ks,'safe_get',side_effect=[shell,mobile]),patch.object(ks,'cookie_header',return_value=''):result=ks._extract(shell.url)
        self.assertEqual(result.status,'ok');self.assertEqual(result.formats[0].quality,'720')

    def test_mobile_kuaishou_numeric_id_matches_exact_share_id(self):
        photo={'photoId':'12345','share_info':'userId=u&photoId=target',
               'caption':'mobile','width':720,'height':1280,
               'mainMvUrls':[{'url':'https://public.example/source.mp4'}]}
        data={'cache':{'photo':photo}}
        result=ks._mobile_photo(data,'target')
        self.assertEqual(ks._build(result).formats[0].direct_url,'https://public.example/source.mp4')
        self.assertIsNone(ks._mobile_photo(data,'other'))

    def test_mobile_kuaishou_album_not_fake_video(self):
        photo={'photoId':'12345','share_info':'photoId=target','caption':'album'}
        data={'cache':{'photo':photo,'atlas':{'cdn':['p2.a.yximgs.com'],'list':['/ufile/atlas/image.jpg']}}}
        result=ks._build(ks._mobile_photo(data,'target'))
        self.assertFalse(result.formats);self.assertEqual(len(result.gallery),1)
        self.assertEqual(result.default_filename,'album.jpg')

    def test_kuaishou_exact_item_not_recommendation(self):
        data={'items':[{'id':'other','photoUrl':'https://public.example/other'},
                       {'id':'target','photoUrl':'https://public.example/target'}]}
        self.assertEqual(ks._find_photo(data,'target')['photoUrl'],'https://public.example/target')
        self.assertIsNone(ks._find_photo(data,'missing'))

    def test_kuaishou_page_embedded_metadata(self):
        r=upstream(url='https://www.kuaishou.com/short-video/target')
        r.text='window.__APOLLO_STATE__='+json.dumps({'photo':{'id':'target','photoUrl':'https://public.example/video','width':1080,'height':1920,'caption':'fixture'}})
        with patch.object(ks,'safe_get',return_value=r),patch.object(ks,'cookie_header',return_value=''):result=ks._extract(r.url)
        self.assertEqual(result.status,'ok');self.assertEqual(result.formats[0].quality,'1080')

if __name__=='__main__':unittest.main(verbosity=2)
