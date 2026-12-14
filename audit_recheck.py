"""Offline regression review. No real network, package upgrades or user-file deletion."""
import json
import os
import socket
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlparse, parse_qs
from starlette.requests import Request
import app.main as main
from app.extractors import ytdlp_engine
from app.extractors.base import ParsedResult, StreamFormat
from app.services import stream_proxy, download_manager

observations = []
def check(name, actual, expected):
    observations.append({'check': name, 'observed': actual, 'expected': expected, 'meets_requirement': actual == expected})

def proxy_target(response):
    return parse_qs(urlparse(response['url']).query)['url'][0]

def video(q):
    return StreamFormat(id=str(q), label=str(q), quality=str(q), direct_url=f'https://cdn.example.invalid/{q}.mp4')

async def review():
    req = SimpleNamespace(base_url='http://audit.local/')
    def result(formats):
        return ParsedResult(platform='youtube', platform_name='YouTube', title='probe', formats=formats)
    async def parsed(url):
        return result([video(2160), video(1440), video(1080)])
    with patch.object(main, 'route_and_parse', parsed):
        response = await main.cobalt_compat(main.CobaltRequest(url='mock', videoQuality='1440'), req)
        check('1440_quality_cap', proxy_target(response), 'https://cdn.example.invalid/1440.mp4')
        response = await main.cobalt_compat(main.CobaltRequest(url='mock', downloadMode='audio'), req)
        check('no_audio_track_is_error', response['status'], 'error')
        auto = await main.cobalt_compat(main.CobaltRequest(url='mock', downloadMode='auto'), req)
        muted = await main.cobalt_compat(main.CobaltRequest(url='mock', downloadMode='mute'), req)
        check('mute_has_distinct_processing', muted != auto, True)

    original = 'https://www.youtube.com/watch?v=offline-probe'
    info = {'title':'offline', 'formats':[
        {'format_id':'v', 'height':1080, 'width':1920, 'ext':'mp4', 'url':'https://cdn.example.invalid/video-only.mp4', 'acodec':'none', 'vcodec':'avc1'},
        {'format_id':'a', 'ext':'m4a', 'url':'https://cdn.example.invalid/audio.m4a', 'vcodec':'none', 'acodec':'mp4a', 'filesize':100},
    ]}
    ydl = SimpleNamespace(extract_info=lambda *args, **kwargs:info)
    with patch.object(ytdlp_engine.yt_dlp, 'YoutubeDL') as factory:
        factory.return_value.__enter__.return_value = ydl
        extracted = ytdlp_engine._extract_sync(original, 'youtube')
    async def real_schema(url):
        return extracted
    with patch.object(main, 'route_and_parse', real_schema):
        audio = await main.cobalt_compat(main.CobaltRequest(url=original, downloadMode='audio'), req)
        check('real_ytdlp_schema_audio_not_webpage', proxy_target(audio) == original, False)
        auto = await main.cobalt_compat(main.CobaltRequest(url=original), req)
        check('dash_uses_merge_download_path', '/api/download' in auto['url'] or '/api/file/' in auto['url'], True)

    with patch.object(stream_proxy.socket, 'getaddrinfo', side_effect=socket.gaierror('mock DNS failure')):
        check('dns_failure_denied', stream_proxy.is_safe_url('https://unresolved.example.invalid/media'), False)
    upstream = SimpleNamespace(status_code=200, headers={'Content-Type':'audio/mp4'}, url='http://127.0.0.1/private', close=lambda:None)
    public_dns = [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('93.184.216.34', 443))]
    with patch.object(stream_proxy.socket, 'getaddrinfo', return_value=public_dns), \
         patch.object(stream_proxy.requests, 'get', return_value=upstream) as get:
        response = await stream_proxy.stream_media(Request({'type':'http','headers':[]}), 'https://public.example.invalid/redirect', 'audio.mp3')
        check('private_redirect_response_rejected', response.status_code, 403)
        check('automatic_redirects_disabled', get.call_args.kwargs.get('allow_redirects'), False)
        check('mp3_content_type_after_conversion', response.headers['content-type'], 'audio/mpeg')

    # Only this isolated directory is subject to cleaner probes.
    with tempfile.TemporaryDirectory(prefix='audit-recheck-', dir=Path(__file__).parent) as folder:
        probe_dir = Path(folder)
        file = probe_dir / 'prepared.mp4'
        file.write_bytes(b'offline')
        calls = []
        async def prepare(**kwargs):
            calls.append(kwargs['url'])
            return str(file)
        with patch.object(main, 'prepare_download', prepare):
            await main.api_prepare(main.PrepareRequest(url='http://127.0.0.1/private'))
        check('prepare_rejects_private_target_before_downloader', calls, [])

        file.unlink()
        active = probe_dir / 'active.mp4.part'
        active.write_bytes(b'in-progress')
        os.utime(active, (time.time()-301, time.time()-301))
        with patch.object(download_manager, 'TEMP_DIR', probe_dir), \
             patch.object(download_manager, '_inflight_tasks', {'active':SimpleNamespace(done=lambda:False)}):
            download_manager.purge_expired_temp_files()
        check('cleaner_preserves_active_fragment', active.exists(), True)
        if active.exists():
            active.unlink()
        fresh = probe_dir / 'active.mp4.part'
        with fresh.open('wb') as handle:
            handle.truncate(2 * 1024 * 1024)
        with patch.object(download_manager, 'TEMP_DIR', probe_dir), \
             patch.object(download_manager, '_inflight_tasks', {'active':SimpleNamespace(done=lambda:False)}):
            download_manager.purge_expired_temp_files(max_dir_size_mb=1)
        check('quota_preserves_active_fragment', fresh.exists(), True)

probe = review()
try:
    probe.send(None)
except StopIteration:
    pass
else:
    raise RuntimeError('Unexpected asynchronous I/O in offline audit')
output = Path(__file__).parent / 'docs' / 'reports' / 'AUDIT_RECHECK_RESULTS.json'
output.write_text(json.dumps(observations, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps(observations, ensure_ascii=False, indent=2))
print('Requirement failures:', sum(not item['meets_requirement'] for item in observations))
raise SystemExit(1 if any(not item['meets_requirement'] for item in observations) else 0)
