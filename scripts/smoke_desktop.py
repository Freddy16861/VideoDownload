"""Exercise the built executable with a restricted PATH and a real public sample."""
import argparse
import json
import os
import re
import subprocess
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="https://twitter.com/captainamerica/status/719944021058060289")
    parser.add_argument("--merge-sample", action="store_true", help="Also verify a Bilibili 360p merged download")
    args = parser.parse_args()
    exe = ROOT / "dist" / "Freddeazy" / "Freddeazy.exe"
    artifacts = ROOT / "dist" / "smoke"
    artifacts.mkdir(exist_ok=True)
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    env["PATH"] = str(Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32")
    env["FREDDEAZY_DATA_DIR"] = str(artifacts / "本地数据 test")
    records = []
    diagnostics = json.loads(subprocess.check_output([str(exe), "--diagnostics"], env=env, text=True, encoding="utf-8"))
    assert diagnostics["frozen"]
    bundle = exe.parent / "_internal"
    for path in diagnostics["tools"].values():
        assert path and Path(path).is_relative_to(bundle), diagnostics
    records.append({"check": "bundled_tools_without_system_path", "passed": True, "diagnostics": diagnostics})
    log_path = artifacts / "server.log"
    process = None
    base = None
    job_id = None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def request(path, body=None, headers=None):
        encoded = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(base + path, data=encoded, headers={"Content-Type": "application/json", **(headers or {})})
        return opener.open(req, timeout=40)

    def api(path, body=None):
        with request(path, body) as response:
            return json.load(response)

    with log_path.open("wb") as log:
        try:
            process = subprocess.Popen([str(exe), "--no-browser"], cwd=artifacts, env=env, stdout=log, stderr=log)
            for _ in range(150):
                if process.poll() is not None:
                    raise RuntimeError(log_path.read_text(encoding="utf-8", errors="replace"))
                text = log_path.read_text(encoding="utf-8", errors="replace")
                match = re.search(r"http://127\.0\.0\.1:\d+", text)
                if match:
                    base = match.group()
                    try:
                        health = api("/api/health")
                        break
                    except OSError:
                        pass
                time.sleep(0.2)
            else:
                raise RuntimeError("Packaged server did not become ready")
            assert health["status"] == "ok"
            with request("/") as response:
                assert response.status == 200 and b"Freddeazy" in response.read()
            records.append({"check": "frozen_http_ui", "passed": True})
            # A malformed worker request must produce a controlled error, not launch another UI.
            worker = subprocess.run([str(exe), "--worker"], input=b"{}", env=env, capture_output=True, timeout=20)
            assert worker.returncode == 1 and b"Traceback" not in worker.stderr
            records.append({"check": "frozen_worker_dispatch", "passed": True})
            parsed = api("/api/parse", {"url": args.url})
            assert parsed["status"] == "ok", parsed
            job = api("/api/jobs", {"url": args.url, "title": "portable-smoke", "quality": "1080"})
            job_id = job["id"]
            for _ in range(240):
                job = api("/api/jobs/" + job_id)
                if job["status"] in ("ready", "error", "cancelled"):
                    break
                time.sleep(0.5)
            assert job["status"] == "ready", job
            video = artifacts / "download.mp4"
            with request(job["download_url"]) as response:
                video.write_bytes(response.read())
            assert video.stat().st_size == job["bytes"]
            with request(job["download_url"], headers={"Range": "bytes=0-255"}) as response:
                assert response.status == 206 and len(response.read()) == 256
            probe = json.loads(subprocess.check_output([diagnostics["tools"]["ffprobe"], "-v", "error", "-show_streams", "-of", "json", str(video)], text=True, encoding="utf-8"))
            kinds = [stream["codec_type"] for stream in probe["streams"]]
            assert "video" in kinds and "audio" in kinds
            assert api("/api/health")["active"]["workers"] == 0
            records.append({"check": "frozen_real_download_and_range", "passed": True, "url": args.url, "bytes": video.stat().st_size, "tracks": kinds})
            cases = [
                ("mp3", args.url, {"is_audio": True}, ["audio"]),
                ("mute", args.url, {"mute": True}, ["video"]),
            ]
            if args.merge_sample:
                cases.append(("bilibili_merge", "https://www.bilibili.com/video/BV117411r7R1", {"quality": "360"}, ["video", "audio"]))
            for label, sample_url, options, expected_tracks in cases:
                job = api("/api/jobs", {"url": sample_url, "title": label, "quality": "1080", **options})
                job_id = job["id"]
                for _ in range(480):
                    job = api("/api/jobs/" + job_id)
                    if job["status"] in ("ready", "error", "cancelled"):
                        break
                    time.sleep(0.5)
                assert job["status"] == "ready", job
                result_path = artifacts / (label + (".mp3" if label == "mp3" else ".mp4"))
                with request(job["download_url"]) as response:
                    result_path.write_bytes(response.read())
                result_probe = json.loads(subprocess.check_output([diagnostics["tools"]["ffprobe"], "-v", "error", "-show_streams", "-of", "json", str(result_path)], text=True, encoding="utf-8"))
                result_kinds = [stream["codec_type"] for stream in result_probe["streams"]]
                assert sorted(result_kinds) == sorted(expected_tracks), result_kinds
                if label == "mp3":
                    assert result_probe["streams"][0]["codec_name"] == "mp3"
                records.append({"check": "frozen_" + label, "passed": True, "url": sample_url, "bytes": result_path.stat().st_size, "tracks": result_kinds})
                print("Passed: " + label, flush=True)

        except Exception as exc:
            records.append({"check": "smoke", "passed": False, "error": str(exc)})
            raise
        finally:
            if process and process.poll() is None:
                if job_id and base:
                    try:
                        opener.open(urllib.request.Request(base + "/api/jobs/" + job_id, method="DELETE"), timeout=5).close()
                        for _ in range(30):
                            if api("/api/health")["active"]["workers"] == 0:
                                break
                            time.sleep(0.2)
                    except OSError:
                        pass
                process.terminate()
                process.wait(timeout=20)
            (ROOT / "DESKTOP_VALIDATION.json").write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(records, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
