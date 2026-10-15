"""Offline audit probes: mocks prevent external requests, downloads and upgrades."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import patch
from starlette.requests import Request
from app.main import cobalt_compat, CobaltRequest
from app.extractors import router, douyin_engine, xhs_engine
from app.extractors.base import ParsedResult, StreamFormat
from app.services import stream_proxy, updater

results = []
def record(name, observed):
    results.append({'check': name, 'observed': observed})
    print(name, json.dumps(observed, ensure_ascii=False), flush=True)

async def run():
    record('domain_spoof', router.detect_platform('https://example.invalid/?next=douyin.com')[0])
    async def generic(url, platform_hint):
        return ParsedResult(platform=platform_hint, platform_name='mock', title='yt-dlp')
    with patch.object(router, 'extract_ytdlp', generic):
        res = await router.route_and_parse('https://www.kuaishou.com/short-video/123')
        record('kuaishou_engine', res.title)

    with patch.object(douyin_engine, 'resolve_redirect', lambda u: u), \
         patch.object(douyin_engine.requests, 'get', side_effect=RuntimeError('offline')), \
         patch.object(douyin_engine, '_extract_sync', return_value=ParsedResult(status='error', platform='douyin', platform_name='mock')):
        res = douyin_engine._extract_douyin_sync('https://www.douyin.com/video/123456789')
        record('douyin_after_all_extractors_fail', {'status': res.status, 'url': res.default_download_url})

    response = SimpleNamespace(text='<script>window.__INITIAL_STATE__={"note":{"noteDetailMap":{}}};</script>')
    with patch.object(xhs_engine.requests, 'get', return_value=response):
        res = xhs_engine._extract_xhs_sync('https://www.xiaohongshu.com/explore/mock')
        record('xhs_empty_media', {'status': res.status, 'formats': len(res.formats), 'gallery': len(res.gallery)})

    # Invoke endpoint functions directly; do not run application startup.
    request = SimpleNamespace(base_url='http://audit.local/')
    async def parsed(url):
        return ParsedResult(platform='youtube', platform_name='mock', formats=[
            StreamFormat(id='1080', label='1080', quality='1080', direct_url='https://example.invalid/video-only.mp4'),
            StreamFormat(id='audio', label='audio', quality='audio', is_audio_only=True, direct_url='https://example.invalid/audio.m4a')])
    with patch('app.main.route_and_parse', parsed):
        audio = await cobalt_compat(CobaltRequest(url='https://example.invalid/watch', downloadMode='audio'), request)
        low = await cobalt_compat(CobaltRequest(url='https://example.invalid/watch', videoQuality='360'), request)
        record('cobalt_audio_and_quality_ignored', {'same_url': audio['url'] == low['url'], 'url': audio['url']})
    async def failed(url):
        return ParsedResult(status='error', platform='mock', platform_name='mock', error='failure')
    with patch('app.main.route_and_parse', failed):
        record('cobalt_error_schema', await cobalt_compat(CobaltRequest(url='mock'), request))

    upstream = SimpleNamespace(status_code=200, headers={}, iter_content=lambda **kw: iter([b'mock']), close=lambda:None)
    with patch.object(stream_proxy.requests, 'get', return_value=upstream) as get:
        request = Request({'type':'http', 'headers':[]})
        response = await stream_proxy.stream_media(request, 'http://127.0.0.1:9999/private', 'mock.mp4')
        record('stream_private_address_not_rejected', get.call_args.args[0] if get.call_args else None)

    with patch.object(updater.subprocess, 'run', return_value=SimpleNamespace(returncode=1, stderr='mock failure')), \
         patch.object(updater.importlib, 'reload', side_effect=lambda module:module), \
         patch.object(updater, 'get_current_ytdlp_version', return_value='mock-version'):
        record('upgrade_nonzero_exit', updater.perform_upgrade_sync()['success'])

# All mocked awaits complete immediately. Drive once without opening sockets
# for an event loop, which may be restricted in the audit environment.
probe = run()
try:
    probe.send(None)
except StopIteration:
    pass
else:
    raise RuntimeError('Probe unexpectedly needs an event loop')
print(json.dumps(results, indent=2, ensure_ascii=False))
