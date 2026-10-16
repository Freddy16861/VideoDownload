"""Live, end-to-end sample checks using the project's unchanged HTTP API."""
import concurrent.futures
import json
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'validation_reddit_upgrade'
OUT.mkdir(exist_ok=True)
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
with socket.socket() as sock:
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
BASE = f'http://127.0.0.1:{port}'

def api(path, body=None, method=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=120) as response:
        return json.load(response)

def check(platform, urls):
    records = []
    for index, url in enumerate(urls):
        record = {'platform': platform, 'url': url, 'passed': False}
        started = time.time()
        job_id = None
        try:
            parsed = api('/api/parse', {'url': url})
            record.update(parse_status=parsed['status'], title=parsed.get('title'))
            if parsed['status'] != 'ok':
                raise RuntimeError(parsed.get('error', 'parse failed'))
            record['formats'] = len(parsed.get('formats', []))
            job = api('/api/jobs', {'url': url, 'title': parsed['title'][:200], 'quality': 'max'})
            job_id = job['id']
            deadline = time.time() + 150
            while time.time() < deadline:
                job = api('/api/jobs/' + job_id)
                if job['status'] in ('ready', 'error', 'cancelled'):
                    break
                time.sleep(0.5)
            record['job_status'] = job['status']
            if job['status'] != 'ready':
                raise RuntimeError(job.get('error', 'download timed out'))
            path = OUT / f'{platform}-{index}.mp4'
            with urllib.request.urlopen(BASE + job['download_url'], timeout=60) as response:
                path.write_bytes(response.read())
            probe = subprocess.run(['ffprobe', '-v', 'error', '-show_streams', '-show_format',
                                    '-of', 'json', str(path)], capture_output=True, encoding='utf-8', timeout=20)
            if probe.returncode:
                raise RuntimeError(probe.stderr[:400])
            info = json.loads(probe.stdout)
            record.update(bytes=path.stat().st_size, file=str(path),
                          tracks=[{k: stream.get(k) for k in ('codec_type', 'codec_name', 'width', 'height')}
                                  for stream in info['streams']], duration=info['format'].get('duration'))
            record['passed'] = any(s['codec_type'] == 'video' for s in info['streams'])
        except Exception as exc:
            record['error'] = str(exc)[:1200]
        finally:
            if job_id:
                try:
                    api('/api/jobs/' + job_id, method='DELETE')
                except Exception:
                    pass
        record['elapsed_seconds'] = round(time.time() - started, 2)
        records.append(record)
        print(json.dumps(record, ensure_ascii=False), flush=True)
        if record['passed'] and platform != 'reddit':
            break
    return records

if __name__ == '__main__':
    samples = {
        'tiktok': ['https://www.tiktok.com/@patroxofficial/video/6742501081818877190',
                   'https://www.tiktok.com/@leenabhushan/video/6748451240264420610'],
        'weibo': ['https://m.weibo.cn/status/4189191225395228',
                  'https://weibo.com/7827771738/N4xlMvjhI'],
        'reddit': ['https://www.reddit.com/r/aww/comments/90bu6w/heat_index_was_110_degrees_so_we_offered_him_a/',
                   'https://www.reddit.com/r/videos/comments/6rrwyj/that_small_heart_attack/',
                   'https://www.reddit.com/r/Unexpected/comments/1cl9h0u/the_insurance_claim_will_be_interesting/'],
    }
    if len(sys.argv) > 1:
        samples = {key: value for key, value in samples.items() if key in sys.argv[1:]}
    records = []
    with (OUT / 'server.log').open('wb') as log:
        proc = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'app.main:app', '--host',
                                 '127.0.0.1', '--port', str(port)], cwd=ROOT, stdout=log, stderr=log)
        try:
            for attempt in range(60):
                try:
                    api('/api/health')
                    break
                except Exception:
                    time.sleep(0.2)
            else:
                raise RuntimeError('test server did not start')
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                futures = [pool.submit(check, platform, urls) for platform, urls in samples.items()]
                for future in concurrent.futures.as_completed(futures):
                    records.extend(future.result())
                    (OUT / 'results.json').write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding='utf-8')
        finally:
            proc.terminate()
            proc.wait(timeout=20)
