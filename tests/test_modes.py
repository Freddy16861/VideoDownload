"""Contracts across entry points and remote browser access."""
import json
import os
import socket
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from app import access, runtime
from app.launcher import bind_listener
from app.main import app

ROOT = Path(__file__).resolve().parents[1]


class EntryPointTests(unittest.TestCase):
    def test_mode_defaults_and_data_isolation(self):
        env = {k: v for k, v in os.environ.items() if k not in
               ("FREDDEAZY_MODE", "FREDDEAZY_DATA_DIR", "HOST", "PORT", "ORBIT_API_KEY")}
        for mode in ("local", "server", "desktop"):
            args = [sys.executable, "run.py", "--mode", mode, "--diagnostics"]
            info = json.loads(subprocess.check_output(args, cwd=ROOT, env=env))
            self.assertEqual(info["mode"], mode)
            self.assertEqual(info["host"], "0.0.0.0" if mode == "server" else "127.0.0.1")
            self.assertEqual(Path(info["data"]), Path(env.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "Freddeazy" if mode == "desktop" else ROOT)

    def test_local_cannot_accidentally_listen_publicly(self):
        result = subprocess.run([sys.executable, "run.py", "--host", "0.0.0.0"], cwd=ROOT, capture_output=True)
        self.assertEqual(result.returncode, 2)

    def test_server_requires_key_before_listening(self):
        env = {k: v for k, v in os.environ.items() if k != "ORBIT_API_KEY"}
        result = subprocess.run([sys.executable, "run.py", "--mode", "server", "--port", "0"], cwd=ROOT, env=env, capture_output=True)
        self.assertEqual(result.returncode, 2)

    def test_explicit_occupied_port_fails_and_fallback_retains_socket(self):
        with bind_listener("127.0.0.1", 0) as occupied:
            port = occupied.getsockname()[1]
            with self.assertRaises(OSError):
                bind_listener("127.0.0.1", port)
            if port < 65535:
                with bind_listener("127.0.0.1", port, fallback=True) as fallback:
                    self.assertGreater(fallback.getsockname()[1], port)

    def test_source_desktop_worker_keeps_python_protocol(self):
        with patch.dict(os.environ, {"FREDDEAZY_MODE": "desktop"}), patch.object(sys, "frozen", False, create=True):
            self.assertEqual(runtime.worker_command(), [sys.executable, "-m", "app.services.worker"])


class ServerAccessTests(unittest.TestCase):
    def setUp(self):
        self.environment = patch.dict(os.environ, {"FREDDEAZY_MODE": "server", "ORBIT_API_KEY": "test-access-key"})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        # A remote peer ensures loopback-only policy cannot hide missing authentication.
        self.client = TestClient(app, client=("203.0.113.20", 4567))

    def login(self):
        return self.client.post("/auth/session", json={"key": "test-access-key"})

    def test_login_required_then_browser_can_use_api_and_logout(self):
        self.assertEqual(self.client.get("/", follow_redirects=False).status_code, 303)
        self.assertIn('data-i18n="login.keyLabel"', self.client.get("/login").text)
        self.assertEqual(self.client.get("/api/health").status_code, 401)
        response = self.login()
        self.assertEqual(response.status_code, 200)
        self.assertIn("HttpOnly", response.headers["set-cookie"])
        self.assertIn("SameSite=strict", response.headers["set-cookie"])
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/api/health").status_code, 200)
        self.assertEqual(self.client.get("/api/health").json()["runtime_mode"], "server")
        result = self.client.post("/api/detect", json={"url": "https://www.tiktok.com/@user/video/123"})
        self.assertEqual(result.json()["platform"], "tiktok")
        self.assertEqual(self.client.get("/api/file/missing.mp4").status_code, 404)
        self.client.delete("/auth/session")
        self.assertEqual(self.client.get("/api/health").status_code, 401)

    def test_wrong_key_cross_site_and_header_auth(self):
        self.assertEqual(self.client.post("/auth/session", json={"key": "wrong"}).status_code, 401)
        self.assertEqual(self.client.post("/auth/session", json={"key": "test-access-key"}, headers={"Origin": "https://evil.example"}).status_code, 403)
        self.assertEqual(self.client.get("/api/health", headers={"X-API-Key": "test-access-key"}).status_code, 200)

    def test_expired_tampered_sessions_and_key_rotation(self):
        self.login()
        token = self.client.cookies.get(access.COOKIE)
        for bad in (token + "changed", "broken", "0:x.bad"):
            self.client.cookies.set(access.COOKIE, bad, domain="testserver.local", path="/")
            self.assertEqual(self.client.get("/api/health").status_code, 401)
        self.login()
        with patch.object(access.time, "time", return_value=time.time() + access.SESSION_SECONDS + 1):
            self.assertEqual(self.client.get("/api/health").status_code, 401)
        with patch.dict(os.environ, {"ORBIT_API_KEY": "new-key"}):
            self.assertEqual(self.client.get("/api/health").status_code, 401)

    def test_server_without_key_fails_closed_even_on_loopback(self):
        with patch.dict(os.environ, {"ORBIT_API_KEY": ""}):
            self.assertEqual(TestClient(app).get("/api/health").status_code, 503)

    def test_local_mode_stays_local_without_login(self):
        with patch.dict(os.environ, {"ORBIT_API_KEY": "", "FREDDEAZY_MODE": "local"}):
            self.assertEqual(TestClient(app).get("/").status_code, 200)
            self.assertEqual(TestClient(app).get("/api/health").status_code, 200)
            self.assertEqual(self.client.get("/api/health").status_code, 403)

    def test_https_sessions_are_secure(self):
        client = TestClient(app, base_url="https://testserver")
        response = client.post("/auth/session", json={"key": "test-access-key"})
        self.assertIn("Secure", response.headers["set-cookie"])


if __name__ == "__main__":
    unittest.main()
