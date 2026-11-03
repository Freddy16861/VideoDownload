import asyncio
import errno
import json
import unittest
from unittest.mock import patch
from app.services.errors import classify, DownloadFailure
from app.services import jobs

class ErrorTests(unittest.TestCase):
    def test_categories_and_no_speculation_from_403(self):
        cases = [('HTTP Error 429','rate_limited'),('HTTP Error 403','access_denied'),
                 ('HTTP Error 410','source_expired'),('HTTP Error 404','unavailable'),
                 ('Postprocessing: conversion failed','processing'),('Remote end closed connection','network'),
                 ('requested format is not available','quality_unavailable'),('下载已取消','cancelled')]
        for text, code in cases:
            with self.subTest(text=text): self.assertEqual(classify(RuntimeError(text)).code, code)

    def test_typed_disk_and_phase_failures(self):
        self.assertEqual(classify(OSError(errno.ENOSPC,'disk')).code,'storage')
        self.assertEqual(classify(ValueError('invalid json'),'validating').code,'integrity')
        from app.services.safe_http import UnsafeURL
        self.assertEqual(classify(UnsafeURL('http error 503')).code,'unsafe_url')

    def test_douyin_cookie_guidance_names_the_folder(self):
        from app.extractors.douyin_engine import DOUYIN_COOKIE_ERROR
        from app.config import COOKIES_DIR
        payload=classify(RuntimeError(DOUYIN_COOKIE_ERROR),'extracting').public()
        self.assertEqual(payload['code'],'douyin_cookie')
        self.assertEqual(payload['vars'],{'path':str(COOKIES_DIR)})
        self.assertIn(str(COOKIES_DIR),payload['action']); self.assertNotIn('{path}',payload['action'])
        with patch.dict('os.environ',{'FREDDEAZY_MODE':'server'}):
            self.assertEqual(classify(RuntimeError(DOUYIN_COOKIE_ERROR)).public()['vars'],{'path':'cookies'})
        self.assertEqual(classify(RuntimeError('抖音作品不存在、已删除或仅作者可见')).code,'unavailable')

    def test_public_output_has_no_upstream_secrets(self):
        payload=classify(RuntimeError('HTTP Error 403 https://user:pass@cdn.example/v?token=secret Cookie: secret')).public()
        text=json.dumps(payload)
        self.assertNotIn('secret',text); self.assertNotIn('cdn.example',text)
        self.assertEqual(DownloadFailure.from_public(payload).public(),payload)

class JobErrors(unittest.IsolatedAsyncioTestCase):
    async def test_job_keeps_string_and_adds_safe_metadata(self):
        with patch.object(jobs.dm,'prepare_download',side_effect=RuntimeError('HTTP Error 429 https://secret')):
            job=await jobs.create_job('https://public.example/v','video','720',False)
            await jobs._jobs[job['id']]['task']
            result=jobs.snapshot(job['id'])
        self.assertEqual(result['status'],'error')
        self.assertIsInstance(result['error'],str)
        self.assertEqual(result['error_info']['code'],'rate_limited')
        self.assertNotIn('secret',json.dumps(result))
        jobs._jobs.pop(job['id'])

class ProtocolTests(unittest.TestCase):
    def test_worker_stdout_preserves_safe_category_across_process_boundary(self):
        import subprocess
        import sys
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            payload={'url':'https://public.example/v?token=secret','output_path':str(Path(folder)/'fixture.%(ext)s'),'quality':'invalid'}
            result=subprocess.run([sys.executable,'-m','app.services.worker'],input=json.dumps(payload).encode(),capture_output=True,timeout=10)
        self.assertEqual(result.returncode,1)
        self.assertEqual(json.loads(result.stdout)['error']['code'],'quality_unavailable')
        self.assertNotIn(b'secret',result.stdout)

    def test_ambiguous_domestic_access_error_stays_ambiguous(self):
        error=classify(RuntimeError('平台限制访问或分享链接已失效；可能需要 Cookie'))
        self.assertEqual(error.code,'access_denied')
        self.assertNotIn('已失效',str(error))
