import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from app.extractors.xhs_engine import _extract_xhs_sync
from app.extractors.domestic_media import media_info
from app.services.download_manager import select_video

class XhsFormatTests(unittest.TestCase):
    def parse(self):
        streams=[{'masterUrl':'https://cdn.example/high.mp4','width':1920,'height':1080,'videoBitrate':2000},
                 {'masterUrl':'https://cdn.example/low.mp4','width':1280,'height':720,'videoBitrate':1000},
                 {'backupUrls':['https://cdn.example/low.mp4'],'width':1280,'height':720,'videoBitrate':1000}]
        note={'title':'fixture','type':'video','video':{'media':{'stream':{'h264':streams}}}}
        state={'note':{'noteDetailMap':{'fixture':{'note':note}}}}
        response=SimpleNamespace(url='https://www.xiaohongshu.com/explore/fixture',text='<script>window.__INITIAL_STATE__='+json.dumps(state)+'</script>')
        with patch('app.extractors.xhs_engine.safe_get',return_value=response),patch('app.extractors.xhs_engine.cookie_header',return_value=''):
            return _extract_xhs_sync(response.url)

    def test_all_quality_levels_survive_and_duplicate_urls_are_removed(self):
        result=self.parse()
        self.assertEqual([f.height for f in result.formats],[1080,720])
        self.assertEqual(len({f.id for f in result.formats}),2)

    def test_720_selection_works_through_domestic_download_adapter(self):
        result=self.parse()
        with patch('app.extractors.xhs_engine._extract_xhs_sync',return_value=result):
            info=media_info('https://www.xiaohongshu.com/explore/fixture','xiaohongshu')
        chosen=list(select_video(info,720))
        self.assertEqual(chosen[0]['height'],720)
        self.assertEqual(chosen[0]['url'],'https://cdn.example/low.mp4')
        with self.assertRaises(RuntimeError):list(select_video(info,360))
