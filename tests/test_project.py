import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from app.main import app
from app import project


class ProjectTests(unittest.TestCase):
    def test_links_match_real_mode_and_overview_is_available(self):
        for mode in ('local', 'server', 'desktop'):
            with patch.dict(os.environ, {'FREDDEAZY_MODE': mode, 'ORBIT_API_KEY': 'overview-test-key', 'FREDDEAZY_SERVER_URL': ''}):
                client = TestClient(app, headers={'X-API-Key': 'overview-test-key'})
                self.assertEqual(client.get('/overview').status_code, 200)
                info = client.get('/api/project').json()
                self.assertEqual(info['mode'], mode)
                for key, expected in (('local_url', 'local'), ('server_url', 'server'), ('desktop_url', 'desktop')):
                    self.assertEqual(info[key], '/' if mode == expected else None)

    def test_server_overview_requires_login(self):
        with patch.dict(os.environ, {'FREDDEAZY_MODE': 'server', 'ORBIT_API_KEY': 'overview-test-key'}):
            client = TestClient(app)
            self.assertEqual(client.get('/overview', follow_redirects=False).status_code, 303)
            self.assertEqual(client.get('/api/project').status_code, 401)

    def test_server_address_never_exposes_embedded_credentials(self):
        for value in ('javascript:alert(1)', 'https://user:secret@example.com', 'not a URL'):
            with patch.dict(os.environ, {'FREDDEAZY_SERVER_URL': value}):
                self.assertIsNone(project.configured_server())
        with patch.dict(os.environ, {'FREDDEAZY_SERVER_URL': 'https://downloads.example.com/'}):
            self.assertEqual(project.configured_server(), 'https://downloads.example.com/')

    def test_local_package_supports_ranges_but_server_does_not_offer_local_files(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'dist').mkdir()
            (root / 'dist/Freddeazy-Windows-x64.zip').write_bytes(b'portable-fixture' * 100)
            with patch.object(project, 'resource_root', return_value=root), patch.object(project, 'is_frozen', return_value=False), patch.dict(os.environ, {'FREDDEAZY_MODE': 'local', 'ORBIT_API_KEY': ''}):
                client = TestClient(app)
                self.assertTrue(client.get('/api/project').json()['desktop_download'])
                response = client.get('/api/project/desktop-package', headers={'Range': 'bytes=0-15'})
                self.assertEqual(response.status_code, 206)
                self.assertEqual(len(response.content), 16)
            with patch.object(project, 'resource_root', return_value=root), patch.dict(os.environ, {'FREDDEAZY_MODE': 'server', 'ORBIT_API_KEY': 'overview-test-key'}):
                client = TestClient(app, headers={'X-API-Key': 'overview-test-key'})
                self.assertIsNone(client.get('/api/project').json()['desktop_download'])
                self.assertEqual(client.get('/api/project/desktop-package').status_code, 404)


if __name__ == '__main__':
    unittest.main()
