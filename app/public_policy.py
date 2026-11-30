"""Public server policy. Local/desktop and private server behaviour stay separate."""
import asyncio
import contextvars
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import threading
import time
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path

from fastapi import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.runtime import data_root

COOKIE = 'freddeazy_visitor'
visitor = contextvars.ContextVar('freddeazy_visitor', default=None)
_lock = threading.RLock()
_pending = {}
_readers = set()
_parsing = set()
_requests = set()
_semaphore = None
_loop = None


def enabled():
    return os.getenv('FREDDEAZY_MODE') == 'server' and os.getenv('FREDDEAZY_PUBLIC', '0') == '1'


def integer(name, default, minimum=1):
    value = int(os.getenv(name, str(default)))
    if value < minimum:
        raise ValueError(f'{name} must be >= {minimum}')
    return value


def limits():
    return {
        'max_file_bytes': integer('MAX_DOWNLOAD_BYTES', 1_000_000_000),
        'max_temp_bytes': integer('MAX_TEMP_BYTES', 10_000_000_000),
        'min_free_bytes': integer('FREDDEAZY_MIN_FREE_BYTES', 20_000_000_000, 0),
        'cleanup_interval_seconds': integer('FREDDEAZY_CLEANUP_INTERVAL', 3600),
        'retention_seconds': integer('FREDDEAZY_RETENTION_SECONDS', 1800),
        'daily_downloads': integer('FREDDEAZY_DAILY_DOWNLOADS', 10),
        'concurrent_jobs': integer('FREDDEAZY_CONCURRENT_JOBS', 2),
        'queue_limit': integer('FREDDEAZY_QUEUE_LIMIT', 10, 0),
    }


def secret():
    # launcher requires an administrator key even though visitors do not log in.
    key = os.getenv('ORBIT_API_KEY', '')
    if not key:
        raise RuntimeError('Public server requires an administrator key')
    return key.encode()


def digest(value):
    return hmac.new(secret(), value.encode(), hashlib.sha256).hexdigest()


@contextmanager
def database():
    path = data_root() / 'public-policy.sqlite3'
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    try:
        db.execute('CREATE TABLE IF NOT EXISTS counters (bucket TEXT, subject TEXT, count INTEGER, PRIMARY KEY(bucket,subject))')
        db.execute('CREATE TABLE IF NOT EXISTS grants (owner TEXT, kind TEXT, token TEXT, expires REAL, PRIMARY KEY(owner,kind,token))')
        with db:
            yield db
    finally:
        db.close()


def fail(code, message, status=429):
    raise HTTPException(status, detail=dict(code=code, message=message, action='', phase='waiting', retryable=status in (429, 503, 507)))


def count(bucket, subjects, maximum):
    with _lock, database() as db:
        db.execute('BEGIN IMMEDIATE')
        for subject in subjects:
            row = db.execute('SELECT count FROM counters WHERE bucket=? AND subject=?', (bucket, subject)).fetchone()
            if row and row[0] >= maximum:
                fail('public_quota', '使用次数已达上限，请稍后再试')
        for subject in subjects:
            db.execute('INSERT INTO counters VALUES (?,?,1) ON CONFLICT(bucket,subject) DO UPDATE SET count=count+1', (bucket, subject))


def grant(kind, token):
    identity = visitor.get()
    if not enabled() or not identity:
        return
    with _lock, database() as db:
        db.execute('INSERT OR REPLACE INTO grants VALUES (?,?,?,?)', (identity[0], kind, digest(token), time.time()+86400))


def owns(kind, token):
    identity = visitor.get()
    if not identity:
        return False
    with _lock, database() as db:
        row = db.execute('SELECT expires FROM grants WHERE owner=? AND kind=? AND token=?', (identity[0], kind, digest(token))).fetchone()
        return bool(row and row[0] > time.time())


def require_owner(owner):
    if enabled() and (not visitor.get() or visitor.get()[0] != owner):
        fail('job_missing', '任务不存在或已过期', 404)


def admit():
    identity = visitor.get()
    if not identity:
        fail('auth_required', '请先打开下载页面', 403)
    cfg = limits()
    from app.services.download_manager import ensure_free_space
    try:
        ensure_free_space()
    except RuntimeError:
        fail('storage', '临时存储空间不足，请稍后重试', 507)
    with _lock:
        if identity[0] in _pending or any(value[1] == identity[1] for value in _pending.values()):
            fail('busy', '你已有一个任务，请等待完成后再试')
        if len(_pending) >= cfg['concurrent_jobs'] + cfg['queue_limit']:
            fail('busy', '下载队列已满，请稍后再试')
        count('day:'+time.strftime('%Y-%m-%d', time.gmtime()), ['visitor:'+identity[0], 'network:'+identity[1]], cfg['daily_downloads'])
        _pending[identity[0]] = identity
    return identity[0]


def release(owner):
    with _lock:
        _pending.pop(owner, None)


@asynccontextmanager
async def processing_slot():
    global _semaphore, _loop
    loop = asyncio.get_running_loop()
    if _loop is not loop:
        _loop, _semaphore = loop, asyncio.Semaphore(limits()['concurrent_jobs'])
    async with _semaphore:
        yield


def busy():
    with _lock:
        return {'pending': len(_pending), 'readers': len(_readers), 'parsing':len(_parsing), 'requests':len(_requests)}


def housekeeping():
    with _lock, database() as db:
        db.execute('DELETE FROM grants WHERE expires < ?', (time.time(),))
        # Keep two UTC days and the last two minutes; database size stays bounded.
        db.execute("DELETE FROM counters WHERE bucket LIKE 'day:%' AND bucket < ?", ('day:'+time.strftime('%Y-%m-%d', time.gmtime(time.time()-86400)),))
        db.execute("DELETE FROM counters WHERE bucket LIKE 'minute:%' AND bucket < ?", (f'minute:{int(time.time()//60)-2:012d}',))


class PublicMiddleware:
    """Own transfers until their ASGI response finishes, including disconnects."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http' or not enabled():
            return await self.app(scope, receive, send)
        request = Request(scope)
        path, method = request.url.path, request.method
        identity = None
        owner = None
        reader = False
        parsing = None
        admission = None
        context = None
        try:
            # Only the actual trusted proxy configured in Uvicorn may supply peer IPs.
            peer = request.client.host if request.client else ''
            from app.access import authenticated
            admin = authenticated(request)
            token = request.cookies.get(COOKIE, '')
            parts = token.split('.')
            if len(parts) == 3 and re.fullmatch('[a-f0-9]{32}', parts[0]):
                payload = '.'.join(parts[:2])
                if parts[1].isdigit() and 0 < int(parts[1])-time.time() <= 86400 and hmac.compare_digest(parts[2], digest(payload)):
                    identity = (parts[0], digest('ip:'+peer))
            new_cookie = identity is None and method == 'GET' and path in ('/', '/api/health')
            if new_cookie:
                payload = secrets.token_hex(16)+'.'+str(int(time.time())+86400)
                token = payload+'.'+digest(payload)
                identity = (payload.split('.')[0], digest('ip:'+peer))
            context = visitor.set(identity)
            new_work = ((method == 'POST' and path in ('/api/jobs','/api/parse'))
                        or path == '/api/stream' or path.startswith('/api/file/'))
            if new_work:
                # Register before reading the maintenance marker. The updater
                # writes the marker before asking busy(), so no accepted request
                # can slip between an idle check and stopping the service.
                admission=secrets.token_hex(16)
                with _lock:
                    _requests.add(admission)
                if (data_root()/'.maintenance').exists():
                    fail('busy', '服务正在更新，请稍后再试', 503)
            if path.startswith(('/api/diagnostics/', '/api/system/', '/api/internal/')) or path in ('/overview', '/api/project', '/docs', '/redoc', '/openapi.json'):
                if not admin:
                    fail('auth_required', '此接口仅限管理员', 403)
            elif path.startswith('/api/'):
                allowed = (path in ('/api/health', '/api/public-policy', '/api/detect', '/api/parse', '/api/jobs', '/api/stream')
                           or re.fullmatch(r'/api/jobs/[a-f0-9]{32}', path)
                           or path.startswith('/api/file/'))
                if not allowed:
                    fail('invalid_input', '公开服务请通过网页任务队列下载', 403)
                if path != '/api/health' and not identity:
                    fail('auth_required', '请先打开下载页面并启用 Cookie', 403)
            elif method not in ('GET', 'HEAD') and not path.startswith('/auth/'):
                fail('invalid_input', '公开服务请通过网页任务队列下载', 403)
            mutating = method == 'POST' or path == '/api/stream'
            if mutating and path not in ('/api/diagnostics/frontend',):
                origin = request.headers.get('origin')
                if origin and origin.rstrip('/') != str(request.base_url).rstrip('/'):
                    fail('cross_site', '不允许跨站请求', 403)
                if request.headers.get('sec-fetch-site') == 'cross-site':
                    fail('cross_site', '不允许跨站请求', 403)
                maintenance = data_root() / '.maintenance'
                if maintenance.exists() and not path.startswith('/auth/'):
                    fail('busy', '服务正在更新，请稍后再试', 503)
                maximum = 5 if path == '/auth/session' else integer('FREDDEAZY_PARSE_PER_MINUTE', 20) if path == '/api/parse' else 60
                count(f'minute:{int(time.time()//60):012d}', [digest(path+':'+peer)], maximum)
                length = request.headers.get('content-length')
                if length and (not length.isdigit() or int(length) > 16384):
                    fail('invalid_input', '请求过大', 413)
            if path == '/api/parse' and method == 'POST':
                with _lock:
                    if len(_parsing) >= 2 or identity[1] in _parsing:
                        fail('busy', '解析服务繁忙，请稍后再试')
                    _parsing.add(identity[1]); parsing=identity[1]
            if path.startswith('/api/file/'):
                if not owns('file', path.rsplit('/', 1)[-1]):
                    fail('bad_media_id', '文件不存在或已过期', 404)
                with _lock:
                    if identity[0] in _readers or len(_readers) >= limits()['concurrent_jobs']:
                        fail('busy', '文件传输繁忙，请稍后再试')
                    _readers.add(identity[0]); reader = True
            if path == '/api/stream':
                if not owns('gallery', request.query_params.get('url', '')):
                    fail('bad_media_id', '请先解析该图集', 404)
                if request.headers.get('range') or request.query_params.get('mute') or request.query_params.get('filename','').lower().endswith('.mp3'):
                    fail('invalid_input', '图集请完整保存原文件', 422)
                owner = admit()

            async def send_response(message):
                if message['type'] == 'http.response.start':
                    headers = list(message.get('headers', []))
                    if new_cookie:
                        secure = '; Secure' if request.url.scheme == 'https' or os.getenv('FREDDEAZY_SECURE_COOKIE') == '1' else ''
                        headers.append((b'set-cookie', f'{COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age=86400{secure}'.encode()))
                    if path.startswith('/api/') or path == '/':
                        headers.append((b'cache-control', b'private, no-store'))
                    message = {**message, 'headers': headers}
                await send(message)

            received = 0
            async def bounded_receive():
                nonlocal received
                message = await receive()
                if message['type'] == 'http.request':
                    received += len(message.get('body', b''))
                    if received > 16384:
                        fail('invalid_input', '请求过大', 413)
                return message

            if owner:
                async with processing_slot():
                    await self.app(scope, bounded_receive, send_response)
            else:
                await self.app(scope, bounded_receive, send_response)
        except HTTPException as exc:
            response = JSONResponse({'detail': exc.detail}, status_code=exc.status_code, headers={'Cache-Control': 'no-store'})
            await response(scope, receive, send)
        finally:
            if owner:
                release(owner)
            if reader:
                with _lock:
                    _readers.discard(identity[0])
            if parsing:
                with _lock:
                    _parsing.discard(parsing)
            if admission:
                with _lock:
                    _requests.discard(admission)
            if context is not None:
                visitor.reset(context)
