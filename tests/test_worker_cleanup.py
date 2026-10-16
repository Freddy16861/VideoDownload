"""Locked progress snapshots must not change a finished worker's outcome."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from app.services import download_manager as dm


class WorkerCleanupTests(unittest.TestCase):
    def run_locked_cleanup(self, returncode):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            output = root / "cleanup-test_final.mp4"
            output.write_bytes(b"completed media fixture")
            template = root / "cleanup-test.%(ext)s"
            progress = root / "cleanup-test.progress.json"
            progress.write_text("{}", encoding="utf-8")
            proc = Mock()
            proc.returncode = returncode
            proc.poll.return_value = returncode
            proc.communicate.return_value = (json.dumps({"path": str(output)}).encode(), None)
            original_unlink = Path.unlink

            def unlink(path, *args, **kwargs):
                if path == progress:
                    raise PermissionError(32, "Progress snapshot is being read")
                return original_unlink(path, *args, **kwargs)

            with patch.object(dm, "TEMP_DIR", root), patch.object(dm.subprocess, "Popen", return_value=proc), patch.object(Path, "unlink", unlink):
                if returncode:
                    with self.assertRaisesRegex(RuntimeError, "下载任务失败"):
                        dm._run_worker("https://public.example/video", str(template), "720", False, "generic", False)
                else:
                    result = dm._run_worker("https://public.example/video", str(template), "720", False, "generic", False)
                    self.assertEqual(Path(result), output)
                    self.assertTrue(output.exists())
                self.assertNotIn(template.stem, dm._storage_reservations)
                self.assertNotIn(proc, dm._workers)
                self.assertNotIn("cleanup-test", dm._worker_paths)

    def test_success_survives_progress_file_lock_and_releases_budget(self):
        self.run_locked_cleanup(0)

    def test_failure_keeps_original_error_and_releases_budget(self):
        self.run_locked_cleanup(1)


if __name__ == "__main__":
    unittest.main()
