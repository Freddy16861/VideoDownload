"""Local report retrieval; folder opening only from an exact loopback origin."""
import json
import os
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from app.diagnostics import record_error, report_path, reveal_report, reports_dir

router = APIRouter()


@router.post('/api/diagnostics/frontend')
async def frontend_error(request: Request):
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > 8192:
            raise HTTPException(413, '错误报告过大')
    try:
        data = json.loads(body)
        if not isinstance(data, dict):
            raise ValueError()
    except (ValueError, TypeError):
        raise HTTPException(422, '无效报告')
    # At most 10 browser reports per minute/process; no unbounded disk writes.
    import time
    now = time.monotonic()
    _recent[:] = [t for t in _recent if now - t < 60]
    if len(_recent) >= 10:
        raise HTTPException(429, '请稍后再试')
    _recent.append(now)
    report_id = record_error(RuntimeError(str(data.get('message', '网页异常'))[:3000] + '\n' + str(data.get('stack', ''))[:3000]), phase='frontend')
    if not report_id:
        raise HTTPException(507, '无法保存错误报告，请检查数据目录权限')
    return {'report_id': report_id}


_recent = []


@router.get('/api/diagnostics/recent')
async def recent_reports():
    from app.diagnostics import SESSION_START, _session_reports, _lock
    with _lock:
        owned = set(_session_reports)
    try:
        files = sorted((p for p in reports_dir().glob('error-*.json')
                        if not p.is_symlink() and p.stem[6:] in owned and p.stat().st_mtime >= SESSION_START), key=lambda p: p.stat().st_mtime)
        identifiers = [p.stem[6:] for p in files[-10:] if report_path(p.stem[6:])]
    except OSError:
        identifiers = []
    from fastapi.responses import JSONResponse
    return JSONResponse({'report_ids': identifiers}, headers={'Cache-Control':'no-store'})


@router.get('/api/diagnostics/{identifier}')
async def download_report(identifier: str):
    path = report_path(identifier)
    if path is None:
        raise HTTPException(404, '报告已清理或不存在')
    return FileResponse(path, filename=path.name, media_type='application/json', headers={'Cache-Control': 'no-store'})


@router.post('/api/diagnostics/{identifier}/open-folder')
async def open_folder(identifier: str, request: Request):
    from urllib.parse import urlsplit
    origin = request.headers.get('origin', '')
    parsed = urlsplit(str(request.base_url))
    if (os.environ.get('FREDDEAZY_MODE') == 'server' or
        request.client is None or request.client.host not in ('127.0.0.1', '::1', 'testclient') or
        parsed.hostname not in ('127.0.0.1', '::1', 'localhost', 'testserver') or
        origin.rstrip('/') != str(request.base_url).rstrip('/')):
        raise HTTPException(403, '只能从本机软件界面打开报告文件夹')
    try:
        reveal_report(identifier)
    except FileNotFoundError:
        raise HTTPException(404, '报告已清理或不存在')
    except OSError:
        raise HTTPException(503, '无法打开文件夹，请下载报告文件')
    return {'status': 'ok'}
