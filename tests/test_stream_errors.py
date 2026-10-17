import json
import unittest
from unittest.mock import patch
from starlette.requests import Request
from app.services import stream_proxy as stream
from app.services.safe_http import UnsafeURL

class StreamErrorTests(unittest.IsolatedAsyncioTestCase):
    async def test_upstream_signed_address_and_cookie_never_reach_error_body(self):
        for error in (RuntimeError('failure https://cdn.example/v?token=secret Cookie: secret'),RuntimeError('HTTP Error 429 https://cdn.example/v?token=secret'),UnsafeURL('private https://secret')):
            with self.subTest(error=type(error).__name__),patch.object(stream,'safe_get',side_effect=error):
                response=await stream.stream_media(Request({'type':'http','headers':[]}), 'https://public.example/v','v.mp4')
            data=json.loads(response.body)
            self.assertIn('code',data['detail']);self.assertIn('action',data['detail'])
            self.assertNotIn(b'secret',response.body);self.assertNotIn(b'cdn.example',response.body)

    async def test_slot_exhaustion_uses_same_error_schema(self):
        with patch.object(stream._slots,'acquire',return_value=False):
            response=await stream.stream_media(Request({'type':'http','headers':[]}), 'https://public.example/v','v.mp4')
        self.assertEqual(response.status_code,429)
        self.assertEqual(json.loads(response.body)['detail']['code'],'busy')
