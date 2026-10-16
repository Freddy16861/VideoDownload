import tempfile
import unittest
from pathlib import Path
from app.services import jobs

class ExpiryTests(unittest.TestCase):
    def test_ready_file_disappears_without_leaking_local_path(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'media.mp4';path.write_bytes(b'fixture')
            jobs._jobs['expiry-test']={'id':'expiry-test','status':'ready','path':str(path),'download_url':'/api/file/media.mp4'}
            try:
                self.assertNotIn('path',jobs.snapshot('expiry-test'))
                path.unlink()
                result=jobs.snapshot('expiry-test')
                self.assertEqual(result['status'],'error')
                self.assertEqual(result['error_info']['code'],'file_expired')
                self.assertNotIn('download_url',result)
            finally:jobs._jobs.pop('expiry-test')
