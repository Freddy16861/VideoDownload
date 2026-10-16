"""Exercise shared source entry points and the newly built executable over HTTP."""
import argparse
import hashlib
import http.cookiejar
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "validation_modes"
SAMPLES = {
    "tiktok": "https://www.tiktok.com/@patroxofficial/video/6742501081818877190",
    "reddit": "https://www.reddit.com/r/aww/comments/90bu6w/heat_index_was_110_degrees_so_we_offered_him_a/",
}


def verify(mode, frozen=False, media=True, quality="1080"):
    label = "desktop-frozen" if frozen else mode
    folder = OUT / label
    folder.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    for name in ("ORBIT_API_KEY", "FREDDEAZY_MODE", "FREDDEAZY_DATA_DIR", "PYTHONPATH", "PYTHONHOME", "FREDDEAZY_SECURE_COOKIE"):
        env.pop(name, None)
    data = folder / "运行数据 test"
    env["FREDDEAZY_DATA_DIR"] = str(data)
    key = secrets.token_urlsafe(32)
    if mode == "server":
        env["ORBIT_API_KEY"] = key
    if frozen:
        command = [str(ROOT / "dist" / "Freddeazy" / "Freddeazy.exe")]
        env["PATH"] = str(Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32")
    else:
        command = [sys.executable, str(ROOT / "run.py"), "--mode", mode]
    diagnostics = json.loads(subprocess.check_output(command + ["--diagnostics"], cwd=folder, env=env))
    assert diagnostics["mode"] == mode, diagnostics
    assert diagnostics["frozen"] == frozen, diagnostics
    assert Path(diagnostics["data"]) == data, diagnostics
    if frozen:
        bundle = ROOT / "dist" / "Freddeazy" / "_internal"
        assert all(path and Path(path).is_relative_to(bundle) for path in diagnostics["tools"].values()), diagnostics
        worker = subprocess.run(command + ["--worker"], input=b"{}", env=env, capture_output=True, timeout=30)
        assert worker.returncode == 1 and b"Traceback" not in worker.stderr, worker.stderr
    records = [{"check": "runtime_and_data", "passed": True, "diagnostics": diagnostics}]
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(jar))
    base = None

    def request(path, body=None, headers=None, method=None):
        encoded = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(base + path, data=encoded, method=method,
                                     headers={"Content-Type": "application/json", **(headers or {})})
        return opener.open(req, timeout=90)

    def api(path, body=None, method=None):
        with request(path, body, method=method) as response:
            return json.load(response)

    with (folder / "server.log").open("wb") as log:
        proc = subprocess.Popen(command + ["--no-browser", "--port", "0"], cwd=folder, env=env, stdout=log, stderr=log)
        try:
            for _ in range(200):
                if proc.poll() is not None:
                    raise RuntimeError((folder / "server.log").read_text(encoding="utf-8", errors="replace"))
                match = re.search(r"http://127\.0\.0\.1:\d+", (folder / "server.log").read_text(encoding="utf-8", errors="replace"))
                if match:
                    base = match.group()
                    try:
                        with request("/login" if mode == "server" else "/api/health") as response:
                            if response.status == 200:
                                break
                    except OSError:
                        pass
                time.sleep(0.2)
            else:
                raise RuntimeError("Server did not become ready")
            if mode == "server":
                try:
                    api("/api/health")
                except urllib.error.HTTPError as exc:
                    assert exc.code == 401
                else:
                    raise AssertionError("Server allowed unauthenticated API")
                assert api("/auth/session", {"key": key})["status"] == "ok"
                records.append({"check": "browser_session_login", "passed": True})
            health = api("/api/health")
            assert health["status"] == "ok" and health["runtime_mode"] == mode
            assert api("/api/project")["mode"] == mode
            with request("/overview") as response:
                assert "三种打开方式" in response.read().decode("utf-8")
            records.append({"check": "project_overview", "passed": True})
            with request("/") as response:
                assert b"Freddeazy" in response.read()
            records.append({"check": "ui_and_health", "passed": True})
            cases = [(name, url, False, False) for name, url in SAMPLES.items()] if media else []
            if frozen and media and "tiktok" in SAMPLES:
                cases += [("tiktok-audio", SAMPLES["tiktok"], True, False), ("tiktok-muted", SAMPLES["tiktok"], False, True)]
            for name, url, audio, muted in cases:
                started = time.monotonic()
                parsed = api("/api/parse", {"url": url})
                assert parsed["status"] == "ok", parsed
                job = api("/api/jobs", {"url": url, "title": label + "-" + name,
                                       "quality": quality, "is_audio": audio, "mute": muted})
                job_id = job["id"]
                try:
                    deadline = time.monotonic() + 620
                    while time.monotonic() < deadline:
                        job = api("/api/jobs/" + job_id)
                        if job["status"] in ("ready", "error", "cancelled"):
                            break
                        time.sleep(0.4)
                    assert job["status"] == "ready", job
                    output = folder / (name + (".mp3" if audio else ".mp4"))
                    with request(job["download_url"]) as response:
                        output.write_bytes(response.read())
                    assert output.stat().st_size == job["bytes"]
                    with request(job["download_url"], headers={"Range": "bytes=0-255"}) as response:
                        assert response.status == 206 and len(response.read()) == 256
                    probe = diagnostics["tools"]["ffprobe"]
                    info = json.loads(subprocess.check_output([probe, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(output)]))
                    kinds = [stream["codec_type"] for stream in info["streams"]]
                    assert kinds == ["audio"] if audio else "video" in kinds
                    if muted:
                        assert "audio" not in kinds
                    if audio:
                        assert info["streams"][0]["codec_name"] == "mp3"
                    if name.startswith("tiktok-"):
                        original = next(record for record in records if record["check"] == "tiktok")
                        assert abs(float(info["format"]["duration"]) - float(original["duration"])) < 1
                    if name == "tiktok":
                        assert "audio" in kinds
                    records.append({"check": name, "passed": True, "url": url,
                                    "bytes": output.stat().st_size, "tracks": kinds,
                                    "duration": info["format"]["duration"], "seconds": round(time.monotonic() - started, 2)})
                    print(label + ": " + name + " passed", flush=True)
                finally:
                    api("/api/jobs/" + job_id, method="DELETE")
            assert api("/api/health")["active"]["workers"] == 0
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=30)
    return {"mode": label, "passed": True, "checks": records}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-frozen", action="store_true")
    parser.add_argument("--no-media", action="store_true")
    args = parser.parse_args()
    OUT.mkdir(exist_ok=True)
    results = []
    try:
        for mode, frozen in [("local", False), ("server", False), ("desktop", False)] + ([] if args.skip_frozen else [("desktop", True)]):
            results.append(verify(mode, frozen, media=not args.no_media and (mode != "desktop" or frozen)))
    except Exception as exc:
        results.append({"passed": False, "error": str(exc)})
        raise
    finally:
        report = {"results": results, "docker_available": bool(shutil.which("docker")),
                  "media_checks_requested": not args.no_media}
        exe = ROOT / "dist" / "Freddeazy-Windows-x64.zip"
        if exe.exists():
            with exe.open("rb") as source:
                report["desktop_zip_sha256"] = hashlib.file_digest(source, "sha256").hexdigest()
        report_name = "report-startup.json" if args.no_media else "report.json"
        (OUT / report_name).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("All runtime mode checks passed", flush=True)


if __name__ == "__main__":
    main()
