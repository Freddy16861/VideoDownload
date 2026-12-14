"""Third review: inspect actual fixture bytes, not only URL/header changes.
All upstream responses are mocked. Fixtures/cleaner probes use an isolated dir.
"""
import json
import subprocess
import tempfile
import time
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlparse, parse_qs
from fastapi import BackgroundTasks
from starlette.requests import Request
import app.main as main
from app.extractors import router
from app.extractors.base import ParsedResult, StreamFormat
from app.services import stream_proxy, download_manager

results = []
def check(name, actual, expected):
    results.append({'check':name, 'observed':actual, 'expected':expected, 'passed':actual == expected})

def drive(coro):
    try:
        coro.send(None)
    except StopIteration as stop:
        return stop.value
    raise RuntimeError('Unexpected real async I/O')

def probe(path):
    command = ['ffprobe','-v','error','-show_entries','stream=codec_name,codec_type','-show_entries','format=format_name','-of','json',str(path)]
    return json.loads(subprocess.run(command, capture_output=True, text=True, check=True).stdout)

def capture(body, **kwargs):
    return SimpleNamespace(body=b''.join(body), **kwargs)

with tempfile.TemporaryDirectory(prefix='audit-media-', dir=Path(__file__).parent) as folder:
    work = Path(folder)
    source_audio = work / 'source.m4a'
    source_video = work / 'source.mp4'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','sine=frequency=440:duration=1','-c:a','aac','-y',str(source_audio)], check=True)
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=blue:s=160x90:r=10:d=1','-i',str(source_audio),'-c:v','mpeg4','-c:a','copy','-shortest','-y',str(source_video)], check=True)
    request = Request({'type':'http','headers':[]})
    source_bytes = source_audio.read_bytes()
    upstream = SimpleNamespace(status_code=200, headers={'Content-Type':'audio/mp4'}, url='https://cdn.example.invalid/audio.m4a', iter_content=lambda **kwargs:iter([source_bytes]), close=lambda:None)
    with patch.object(stream_proxy, 'is_safe_url', return_value=True), \
         patch.object(stream_proxy.requests, 'get', return_value=upstream), \
         patch.object(stream_proxy, 'StreamingResponse', capture):
        response = drive(main.api_stream(request, url=upstream.url, filename='download.mp3', referer=''))
    audio_out = work / 'download.mp3'
    audio_out.write_bytes(response.body)
    media = probe(audio_out)
    check('mp3_payload_codec', media['streams'][0]['codec_name'], 'mp3')
    check('mp3_payload_matches_header', media['streams'][0]['codec_name'] == 'mp3' and response.headers.get('Content-Type') == 'audio/mpeg', True)

    async def parsed(url):
        return ParsedResult(platform='mock', platform_name='mock', title='fixture', formats=[StreamFormat(id='360',label='360',quality='360', direct_url='https://cdn.example.invalid/with-audio.mp4')])
    with patch.object(main, 'route_and_parse', parsed):
        result = drive(main.cobalt_compat(main.CobaltRequest(url='https://source.example.invalid/watch',downloadMode='mute'), SimpleNamespace(base_url='http://audit.local/')))
    args = parse_qs(urlparse(result['url']).query)
    source_bytes = source_video.read_bytes()
    upstream = SimpleNamespace(status_code=200,headers={'Content-Type':'video/mp4'},url=args['url'][0],iter_content=lambda **kwargs:iter([source_bytes]),close=lambda:None)
    # api_stream accepts no mute argument; extra HTTP query fields are not used.
    with patch.object(stream_proxy, 'is_safe_url', return_value=True), \
         patch.object(stream_proxy.requests, 'get', return_value=upstream), \
         patch.object(stream_proxy, 'StreamingResponse', capture):
        response = drive(main.api_stream(request, url=args['url'][0], filename=args['filename'][0], referer=''))
    video_out = work / 'muted.mp4'
    video_out.write_bytes(response.body)
    check('mute_output_audio_track_count', sum(s['codec_type']=='audio' for s in probe(video_out)['streams']), 0)

    seen = []
    async def fake_extract(url, platform_hint):
        seen.append(url)
        return ParsedResult(status='error',platform=platform_hint,platform_name='mock',error='offline')
    with patch.object(router, 'extract_ytdlp', fake_extract):
        drive(main.api_parse(main.ParseRequest(url='http://127.0.0.1/private')))
    check('parse_rejects_private_before_extractor', seen, [])

    redirect = SimpleNamespace(status_code=302,headers={'Location':'https://cdn.example.invalid/final.mp4'},url='https://cdn.example.invalid/start',iter_content=lambda **kwargs:iter([]),close=lambda:None)
    with patch.object(stream_proxy, 'is_safe_url', return_value=True), \
         patch.object(stream_proxy.requests, 'get', return_value=redirect), \
         patch.object(stream_proxy, 'StreamingResponse', capture):
        response = drive(main.api_stream(request,url=redirect.url,filename='video.mp4',referer=''))
    check('public_redirect_download_status', response.status_code, 200)

    pending = work / 'cache_responding.mp4'
    pending.write_bytes(b'fixture')
    os.utime(pending, (time.time()-701,time.time()-701))
    background = BackgroundTasks()
    with patch.object(main,'TEMP_DIR',work), patch.object(download_manager,'TEMP_DIR',work), patch.object(download_manager,'_inflight_tasks',{}):
        file_response = drive(main.api_get_prepared_file(pending.name,background,filename='video.mp4'))
        download_manager.purge_expired_temp_files()
    check('cleaner_preserves_pending_file_response', pending.exists(), True)

    # A previously scheduled deletion executes after a new task reuses the path.
    pending.write_bytes(b'new generation')
    with patch.object(download_manager,'_inflight_tasks',{'cache':SimpleNamespace(done=lambda:False)}), patch('time.sleep',return_value=None):
        old_task = background.tasks[0]
        old_task.func(*old_task.args, **old_task.kwargs)
    check('delayed_cleanup_preserves_active_replacement', pending.exists(), True)

output = Path(__file__).parent / 'docs' / 'reports' / 'AUDIT_MEDIA_RECHECK_RESULTS.json'
output.write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(results,ensure_ascii=False,indent=2))
print('Failed:',sum(not r['passed'] for r in results))
raise SystemExit(1 if any(not r['passed'] for r in results) else 0)
