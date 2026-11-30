import asyncio
import os
import subprocess
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path
from fastapi import Response
from fastapi.responses import StreamingResponse, JSONResponse
from starlette.background import BackgroundTask
from app.config import DEFAULT_UA
from app.services.safe_http import safe_get, is_safe_url, UnsafeURL
from app.services.download_manager import TEMP_DIR, storage_budget, _probe
from app.services.errors import DownloadFailure
from app.diagnostics import record_failure
from app import public_policy

MAX_BYTES = int(os.getenv('MAX_DOWNLOAD_BYTES', str(1_000_000_000 if public_policy.enabled() else 512 * 1024 * 1024)))
TRANSFER_TIMEOUT = 600
_slots = threading.BoundedSemaphore(3)

class OwnedStreamingResponse(StreamingResponse):
    def __init__(self,*args,closer,**kwargs):
        self._closer=closer
        super().__init__(*args,**kwargs)

    async def __call__(self,scope,receive,send):
        try:
            return await super().__call__(scope,receive,send)
        except Exception as exc:
            record_failure(exc, 'transfer')
            raise
        finally:
            await asyncio.to_thread(self._closer)

def _stream_with_ffmpeg(upstream_resp, cmd, cancel=None):
    """Seekable bounded input, checked exit, no unread stderr pipe."""
    with tempfile.TemporaryDirectory(prefix='orbit-transcode-', dir=TEMP_DIR) as folder, storage_budget(Path(folder).name, 2 * MAX_BYTES):
        source = Path(folder) / 'input.media'
        output = Path(folder) / ('output.mp3' if 'mp3' in cmd else 'output.mp4')
        started, size = time.monotonic(), 0
        try:
            with source.open('wb') as handle:
                for chunk in upstream_resp.iter_content(chunk_size=65536):
                    size += len(chunk)
                    if (cancel and cancel.is_set()) or size > MAX_BYTES or time.monotonic() - started > TRANSFER_TIMEOUT:
                        raise RuntimeError('文件过大或下载超时')
                    handle.write(chunk)
        finally:
            upstream_resp.close()
        if not size:
            raise RuntimeError('媒体源返回空内容')
        length=int(upstream_resp.headers.get('Content-Length','0') or 0)
        if length and size!=length:
            raise RuntimeError('上游传输中断，文件不完整')
        command = list(cmd)
        command[command.index('pipe:0')] = str(source)
        command[command.index('-i'):command.index('-i')] = ['-protocol_whitelist', 'file,pipe,crypto,data']
        command[command.index('pipe:1')] = str(output)
        with (Path(folder) / 'ffmpeg.log').open('w+b') as log:
            proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=log)
            deadline = time.monotonic() + 180
            try:
                while proc.poll() is None:
                    if (cancel and cancel.is_set()) or time.monotonic() > deadline or (output.exists() and output.stat().st_size > MAX_BYTES) or log.tell() > 16 * 1024 * 1024:
                        raise RuntimeError('转码已取消、超时或超过资源限制')
                    try:
                        proc.wait(timeout=0.2)
                    except subprocess.TimeoutExpired:
                        pass
            finally:
                if proc.poll() is None:
                    proc.kill()
                proc.wait(timeout=5)
            if proc.returncode:
                log.seek(max(0, log.tell() - 4096))
                raise DownloadFailure('processing','processing')
        if not output.exists() or not 0 < output.stat().st_size <= MAX_BYTES:
            raise RuntimeError('转码未生成有效文件或超过大小限制')
        _probe(output,audio=output.suffix=='.mp3',muted=output.suffix=='.mp4')
        with output.open('rb') as handle:
            while chunk := handle.read(65536):
                if cancel and cancel.is_set():
                    raise RuntimeError('输出已取消')
                yield chunk

def failure_response(failure,status=None):
    failure = record_failure(failure, 'transfer')
    return JSONResponse({'detail':failure.public(),'error':str(failure)},status_code=status or failure.http_status)

async def stream_media(request, target_url, filename, referer='', mute=False):
    mute = mute is True
    if not _slots.acquire(blocking=False):
        return failure_response(DownloadFailure('busy','transfer'))
    upstream, iterator = None, None
    pending = None
    cancel = threading.Event()
    released = False
    release_lock=threading.Lock()
    def close():
        nonlocal released
        with release_lock:
            if released:
                return
            cancel.set()
            released = True
        if iterator is not None:
            try:
                iterator.close()
            except Exception:
                pass
        try:
            if upstream is not None:
                upstream.close()
        finally:
            _slots.release()
    try:
        headers = {'User-Agent': DEFAULT_UA, 'Accept': '*/*'}
        if referer:
            headers['Referer'] = referer
        transform = filename.lower().endswith('.mp3') or mute or '_muted.' in filename.lower()
        if not transform and request.headers.get('Range'):
            headers['Range'] = request.headers['Range']
        pending = asyncio.create_task(asyncio.to_thread(safe_get, target_url, headers=headers, stream=True))
        upstream = await asyncio.shield(pending)
        pending = None
        if upstream.status_code not in (200, 206):
            code = upstream.status_code if upstream.status_code in (403, 404, 410, 416, 429) else 502
            close()
            category={403:'access_denied',404:'unavailable',410:'source_expired',416:'invalid_input',429:'rate_limited'}.get(code,'network')
            return failure_response(DownloadFailure(category,'transfer'),code)
        length = int(upstream.headers.get('Content-Length', '0') or 0)
        if length > MAX_BYTES:
            close()
            return failure_response(DownloadFailure('size_limit','transfer'))
        output_headers = {'Content-Disposition': f"attachment; filename=media; filename*=UTF-8''{urllib.parse.quote(filename)}"}
        if transform:
            audio = filename.lower().endswith('.mp3')
            cmd = ['ffmpeg', '-v', 'error', '-y', '-i', 'pipe:0']
            cmd += ['-vn', '-c:a', 'libmp3lame', '-b:a', '192k', '-f', 'mp3', 'pipe:1'] if audio else ['-map', '0:v:0', '-c:v', 'copy', '-an', '-f', 'mp4', '-movflags', '+faststart', 'pipe:1']
            iterator = _stream_with_ffmpeg(upstream, cmd, cancel)
            pending = asyncio.create_task(asyncio.to_thread(next, iterator, None))
            first = await asyncio.shield(pending)
            pending = None
            if first is None:
                raise RuntimeError('媒体处理返回空文件')
            def body():
                try:
                    yield first
                    yield from iterator
                finally:
                    close()
            media_type, status = ('audio/mpeg' if audio else 'video/mp4'), 200
        else:
            for key in ('Content-Length', 'Content-Range', 'Accept-Ranges'):
                if key in upstream.headers:
                    output_headers[key] = upstream.headers[key]
            def chunks():
                count, started = 0, time.monotonic()
                for chunk in upstream.iter_content(chunk_size=65536):
                    from app.services.download_manager import ensure_free_space
                    ensure_free_space(len(chunk))
                    count += len(chunk)
                    if cancel.is_set() or count > MAX_BYTES or time.monotonic() - started > TRANSFER_TIMEOUT:
                        raise RuntimeError('传输取消或超过资源限制')
                    if chunk:
                        yield chunk
                if not count:
                    raise RuntimeError('媒体源返回空内容')
                if length and count != length:
                    raise RuntimeError('上游传输中断，文件不完整')
            iterator=chunks()
            pending=asyncio.create_task(asyncio.to_thread(next,iterator,None))
            first=await asyncio.shield(pending)
            pending=None
            content_type=upstream.headers.get('Content-Type','application/octet-stream').lower()
            if content_type.startswith(('text/','application/json')) or first.lstrip().startswith((b'<!DOCTYPE',b'<html')):
                raise RuntimeError('媒体源返回网页或错误数据，不能作为文件下载')
            if content_type.startswith('image/') and Path(filename).suffix.lower() in ('.mp4','.webm','.mov'):
                raise RuntimeError('媒体源是图片，不能作为视频下载')
            if content_type.startswith('application/pdf'):
                raise RuntimeError('该地址不是支持的音视频或图集媒体')
            def body():
                try:
                    yield first
                    yield from iterator
                finally:
                    close()
            media_type = upstream.headers.get('Content-Type', 'application/octet-stream')
            status = upstream.status_code
        return OwnedStreamingResponse(body(), status_code=status, headers=output_headers, media_type=media_type, background=BackgroundTask(close),closer=close)
    except asyncio.CancelledError:
        cancel.set()
        if pending is not None:
            def finish(task):
                nonlocal upstream
                try:
                    value = task.result()
                    if iterator is None:
                        upstream = value
                except BaseException:
                    pass
                close()
            pending.add_done_callback(finish)
        else:
            close()
        raise
    except UnsafeURL:
        close()
        return failure_response(DownloadFailure('unsafe_url','transfer'))
    except Exception as exc:
        close()
        return failure_response(record_failure(exc,'transfer'),502)
