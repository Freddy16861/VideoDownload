import os
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from app.main import app
from app.extractors.base import ParsedResult,StreamFormat

class CompatQualityTests(unittest.TestCase):
    def request(self,quality,formats):
        result=ParsedResult(platform='bilibili',platform_name='B',title='fixture',formats=formats)
        with patch.dict(os.environ,{'FREDDEAZY_MODE':'local','ORBIT_API_KEY':''}),patch('app.main.route_and_parse',return_value=result):
            return TestClient(app).post('/api/json',json={'url':'https://www.bilibili.com/video/fixture','videoQuality':quality}).json()

    def fmt(self,height,**kwargs):return StreamFormat(id=str(height),label=str(height),quality=str(height),direct_url=f'https://cdn.example/{height}.mp4',**kwargs)

    def test_no_format_below_cap_returns_error_instead_of_higher_download(self):
        result=self.request('360',[self.fmt(1080)])
        self.assertEqual(result['status'],'error')
        self.assertEqual(result['error']['code'],'error.api.quality_unavailable')
        self.assertNotIn('url',result)

    def test_unsorted_formats_select_highest_within_cap(self):
        result=self.request('720',[self.fmt(360),self.fmt(1080),self.fmt(720)])
        self.assertEqual(result['status'],'tunnel');self.assertIn('720.mp4',result['url']);self.assertNotIn('1080.mp4',result['url'])

    def test_unknown_resolution_is_not_assumed_safe_but_max_can_use_it(self):
        unknown=StreamFormat(id='original',label='original',direct_url='https://cdn.example/unknown.mp4')
        self.assertEqual(self.request('360',[unknown])['status'],'error')
        self.assertEqual(self.request('max',[unknown])['status'],'tunnel')

    def test_dimensions_are_used_when_quality_label_is_missing(self):
        fmt=StreamFormat(id='720',label='HD',width=1280,height=720,direct_url='https://cdn.example/720.mp4')
        self.assertEqual(self.request('720',[fmt])['status'],'tunnel')
