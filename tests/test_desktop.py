import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from app import runtime
from scripts.configure_release import release_metadata
from app.services.updater import perform_upgrade_sync


class DesktopTests(unittest.TestCase):
    def test_frozen_worker_uses_same_executable(self):
        with patch.object(sys, "frozen", True, create=True):
            self.assertEqual(runtime.worker_command(), [sys.executable, "--worker"])

    def test_source_worker_keeps_module_protocol(self):
        with patch.object(sys, "frozen", False, create=True):
            self.assertEqual(runtime.worker_command(), [sys.executable, "-m", "app.services.worker"])

    def test_frozen_data_is_separate_from_bundle(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"LOCALAPPDATA": folder}, clear=True), patch.object(sys, "frozen", True, create=True):
            self.assertEqual(runtime.data_root(), Path(folder) / "Freddeazy")
            self.assertNotEqual(runtime.data_root(), runtime.resource_root())

    def test_explicit_data_override(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"FREDDEAZY_DATA_DIR": folder}):
            self.assertEqual(runtime.data_root(), Path(folder).resolve())

    def test_frozen_update_never_spawns_pip(self):
        with patch.object(sys, "frozen", True, create=True), patch("subprocess.run") as run:
            self.assertFalse(perform_upgrade_sync()["success"])
            run.assert_not_called()

    def test_release_hash_comes_from_artifact(self):
        with tempfile.TemporaryDirectory() as folder:
            artifact = Path(folder) / "app.zip"
            artifact.write_bytes(b"release fixture")
            result = release_metadata("https://downloads.example/app.zip", artifact, "0.1.0")
            self.assertEqual(result["windows"]["sha256"], hashlib.sha256(artifact.read_bytes()).hexdigest())
            self.assertEqual(result["windows"]["bytes"], artifact.stat().st_size)

    def test_release_rejects_credentials_and_non_https(self):
        for url in ("http://example.com/a.zip", "https://user:pass@example.com/a.zip", "javascript:alert(1)"):
            with self.assertRaises(ValueError):
                release_metadata(url, Path("missing.zip"), "0.1.0")


if __name__ == "__main__":
    unittest.main()
