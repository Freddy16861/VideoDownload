import urllib.parse
import asyncio
import os
from pathlib import Path
from fastapi import FastAPI, Query, Request, BackgroundTasks, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from typing import Optional

from app.config import STATIC_DIR
from app.diagnostics import record_failure
from app.diagnostic_api import router as diagnostic_router
from app.services.errors import classify, DownloadFailure, api_error
from app.access import access_control, router as access_router
from app.project import router as project_router
from app.extractors.base import ParsedResult
from app.extractors.router import detect_platform, route_and_parse
from app.services.stream_proxy import stream_media, is_safe_url
from app.services.download_manager import (
    prepare_download,
    cleanup_file,
    acquire_file_lease,
    release_file_lease,
    sanitize_filename,
    TEMP_DIR,
    start_temp_cleaner,
    stop_temp_cleaner,
    ManagedFileResponse,
    stop_downloads,
)
from app.services.updater import (
    get_engine_status,
    perform_upgrade_sync,
    start_background_updater,
)

from app.runtime import data_root
from app.runtime_logging import configure_logging
import logging

configure_logging(data_root() / 'logs')
runtime_logger = logging.getLogger(__name__)

app = FastAPI(title="Freddeazy API", version="1.0.0")
app.include_router(access_router)
app.include_router(project_router)
app.include_router(diagnostic_router)
app.middleware('http')(access_control)

@app.exception_handler(HTTPException)
async def report_http_error(request, exc):
    from fastapi.responses import JSONResponse
    content = {'detail': exc.detail}
    # Expected request rejections (including the disabled live-upgrade endpoint)
    # are not unexpected faults. Download failures carry their own report IDs.
    if not request.url.path.startswith('/api/diagnostics/') and exc.status_code >= 500:
        from app.diagnostics import record_error
        existing = exc.detail.get('report_id') if isinstance(exc.detail, dict) else None
        identifier = existing or record_error(exc, phase='api')
        if identifier:
            content['report_id'] = identifier
    return JSONResponse(content, status_code=exc.status_code, headers=exc.headers)


@app.middleware('http')
async def report_unexpected_errors(request, call_next):
    try:
        return await call_next(request)
    except Exception as exc:
        from fastapi.responses import JSONResponse
        failure = record_failure(exc)
        return JSONResponse({'detail': failure.public()}, status_code=500)


@app.on_event("startup")
async def on_startup():
    configure_logging(data_root() / 'logs')
    runtime_logger.info('Download service started')
    # Keep the running engine reproducible. Updates are explicit, not silent.
    start_temp_cleaner()
    loop = asyncio.get_running_loop()
    def handle_async_error(loop, context):
        from app.diagnostics import record_error
        record_error(context.get('exception') or RuntimeError(context.get('message', 'async error')), phase='async')
        loop.default_exception_handler(context)
    loop.set_exception_handler(handle_async_error)

@app.on_event("shutdown")
async def on_shutdown():
    runtime_logger.info('Download service stopping')
    stop_temp_cleaner()
    await asyncio.to_thread(stop_downloads)

# Enable CORS for all origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=[],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
from app import public_policy
app.add_middleware(public_policy.PublicMiddleware)

class ParseRequest(BaseModel):
    url: str = Field(min_length=1,max_length=4096)

class PrepareRequest(BaseModel):
    url: str = Field(min_length=1,max_length=4096)
    quality: Optional[str] = Field(default='1080',pattern=r'^(?:max|audio|[0-9]{2,4})$')
    is_audio: Optional[bool] = False
    title: Optional[str] = Field(default='video',max_length=200)
    platform: Optional[str] = "generic"
    mute: bool = False

class CobaltRequest(BaseModel):
    url: str = Field(min_length=1,max_length=4096)
    videoQuality: str = Field(default='1080',pattern=r'^(?:max|[0-9]{2,4})$')
    downloadMode: str = Field(default='auto',pattern=r'^(?:auto|audio|mute)$')

@app.post("/api/detect")
async def api_detect(payload: ParseRequest):
    key, name = detect_platform(payload.url)
    return {"platform": key, "name": name}

@app.post("/api/parse")
async def api_parse(payload: ParseRequest):
    result = await route_and_parse(payload.url)
    if result.status != 'ok':
        failure=record_failure(RuntimeError(result.error or ''), 'extracting')
        result.error=str(failure)
        result.error_info=failure.public()
    elif public_policy.enabled():
        for item in result.gallery:
            public_policy.grant('gallery', item.url)
    return result

@app.post('/api/jobs', status_code=202)
async def api_create_job(payload: PrepareRequest):
    from app.services.jobs import create_job
    from app.extractors.router import extract_first_url, strip_bilibili_locale
    url=strip_bilibili_locale(extract_first_url(payload.url) or payload.url.strip())
    if not await asyncio.to_thread(is_safe_url,url):
        raise HTTPException(status_code=403,detail=api_error('blocked_address'))
    try:
        return await create_job(url,payload.title or 'video',payload.quality or '1080',payload.is_audio or False,payload.mute)
    except DownloadFailure as exc:
        raise HTTPException(status_code=exc.http_status, detail=exc.public())
    except RuntimeError as exc:
        raise HTTPException(status_code=429,detail=record_failure(exc).public())

@app.get('/api/jobs/{job_id}')
async def api_job_status(job_id:str):
    from app.services.jobs import snapshot
    try:return snapshot(job_id)
    except KeyError:raise HTTPException(status_code=404,detail=api_error('job_missing'))

@app.delete('/api/jobs/{job_id}')
async def api_cancel_job(job_id:str):
    from app.services.jobs import cancel_job
    try:return await cancel_job(job_id)
    except KeyError:raise HTTPException(status_code=404,detail=api_error('job_missing'))

@app.get("/api/stream")
async def api_stream(
    request: Request,
    url: str = Query(...),
    filename: str = Query("video.mp4"),
    referer: str = Query(""),
    mute: bool = Query(False)
):
    return await stream_media(request, target_url=url, filename=filename, referer=referer, mute=mute)

@app.post("/api/prepare")
async def api_prepare(payload: PrepareRequest):
    if not await asyncio.to_thread(is_safe_url, payload.url):
        raise HTTPException(status_code=403, detail=api_error("blocked_address"))
    try:
        file_path = await prepare_download(
            url=payload.url,
            title=payload.title or "video",
            quality=payload.quality or "1080",
            is_audio=payload.is_audio or False,
            platform=detect_platform(payload.url)[0],
            muted=payload.mute
        )
        token = Path(file_path).name
        ext = "mp3" if payload.is_audio else "mp4"
        clean_title = sanitize_filename(payload.title or "video")
        filename = f"{clean_title}.{ext}"

        file_size_bytes = Path(file_path).stat().st_size
        if file_size_bytes < 1024 * 1024:
            size_str = f"{file_size_bytes / 1024:.1f} KB"
        else:
            size_str = f"{file_size_bytes / (1024 * 1024):.1f} MB"

        return {
            "status": "ok",
            "file_token": token,
            "filename": filename,
            "filesize": file_size_bytes,
            "filesize_formatted": size_str,
            "download_url": f"/api/file/{token}?filename={urllib.parse.quote(filename)}"
        }
    except Exception as e:
        failure=record_failure(e)
        raise HTTPException(status_code=failure.http_status, detail=failure.public())

@app.get("/api/file/{token}")
async def api_get_prepared_file(
    token: str,
    background_tasks: BackgroundTasks,
    filename: Optional[str] = None
):
    safe_token = Path(token).name
    if safe_token != token or Path(token).suffix.lower() not in ('.mp4', '.mp3'):
        raise HTTPException(status_code=404, detail=api_error('bad_media_id'))
    file_path = TEMP_DIR / safe_token
    if file_path.resolve().parent != TEMP_DIR.resolve():
        raise HTTPException(status_code=404, detail=api_error('bad_media_path'))
    if not file_path.exists() or file_path.stat().st_size == 0:
        raise HTTPException(status_code=404, detail=DownloadFailure('file_expired','transfer').public())

    ext = file_path.suffix.lstrip(".").lower()
    media_type = "audio/mpeg" if ext == "mp3" else "video/mp4"
    out_filename = filename or file_path.name
    return ManagedFileResponse(
        path=str(file_path),
        filename=out_filename,
        media_type=media_type
    )

@app.get("/api/download")
async def api_download(
    url: str = Query(...),
    quality: str = Query("1080"),
    is_audio: bool = Query(False),
    title: str = Query("video"),
    platform: str = Query("generic"),
    mute: bool = Query(False)
):
    if not await asyncio.to_thread(is_safe_url, url):
        raise HTTPException(status_code=403, detail=api_error("blocked_address"))
    try:
        file_path = await prepare_download(
            url=url,
            title=title,
            quality=quality,
            is_audio=is_audio,
            platform=detect_platform(url)[0],
            muted=mute is True
        )
        ext = "mp3" if is_audio else "mp4"
        media_type = "audio/mpeg" if is_audio else "video/mp4"
        clean_title = sanitize_filename(title)
        filename = f"{clean_title}.{ext}"

        return ManagedFileResponse(
            path=file_path,
            filename=filename,
            media_type=media_type
        )
    except Exception as e:
        failure=record_failure(e)
        raise HTTPException(status_code=failure.http_status, detail=failure.public())

# Cobalt v10 / v11 compatible endpoints (POST / and POST /api/json)
@app.post("/")
@app.post("/api/json")
async def cobalt_compat(payload: CobaltRequest, request: Request):
    result = await route_and_parse(payload.url)
    if result.status != "ok":
        return {
            "status": "error",
            "error": {
                "code": "error.api.fetch_failed",
                "context": {
                    "service": result.platform or "generic"
                }
            }
        }

    base_host = str(request.base_url).rstrip("/")
    clean_title = sanitize_filename(result.title or "media")

    # 1. Gallery slideshow response
    if result.gallery and payload.downloadMode != "audio":
        picker_items = []
        for item in result.gallery:
            encoded_url = urllib.parse.quote(item.url)
            encoded_fn = urllib.parse.quote(item.filename or "image.jpg")
            picker_items.append({
                "type": item.type or "photo",
                "url": f"{base_host}/api/stream?url={encoded_url}&filename={encoded_fn}",
                "thumb": item.thumb or item.url
            })
        resp = {"status": "picker", "picker": picker_items}
        # If gallery has background audio
        audio_fmt = next((f for f in result.formats if f.is_audio_only), None)
        if audio_fmt:
            resp["audio"] = f"{base_host}/api/stream?url={urllib.parse.quote(audio_fmt.direct_url)}&filename={urllib.parse.quote(clean_title + '.mp3')}"
            resp["audioFilename"] = f"{clean_title}.mp3"
        return resp

    # 2. Audio-only mode
    if payload.downloadMode == "audio":
        audio_fmt = next((f for f in result.formats if f.is_audio_only), None)
        if not audio_fmt:
            return {
                "status": "error",
                "error": {
                    "code": "error.api.audio_not_found",
                    "context": {"service": result.platform or "generic"}
                }
            }

        target_stream = audio_fmt.download_url or audio_fmt.direct_url
        if not target_stream or target_stream == payload.url or target_stream.startswith("/api/download"):
            target_stream = audio_fmt.download_url or f"/api/download?url={urllib.parse.quote(payload.url)}&quality=audio&is_audio=true"

        audio_fn = f"{clean_title}.mp3"
        if target_stream.startswith("/api/download"):
            tunnel_url = f"{base_host}{target_stream}"
        else:
            tunnel_url = f"{base_host}/api/stream?url={urllib.parse.quote(target_stream)}&filename={urllib.parse.quote(audio_fn)}"

        return {
            "status": "tunnel",
            "url": tunnel_url,
            "filename": audio_fn
        }

    # 3. Video mode with videoQuality selection and DASH detection
    video_fmts = [f for f in result.formats if not f.is_audio_only]
    target_fmt = None
    req_q = 9999
    if payload.videoQuality and payload.videoQuality.isdigit():
        req_q = int(payload.videoQuality)
    elif payload.videoQuality == "max":
        req_q = 9999
    elif payload.videoQuality:
        # e.g. "1080", "720"
        try:
            req_q = int(payload.videoQuality)
        except ValueError:
            req_q = 1080

    def resolution(fmt):
        if fmt.quality and str(fmt.quality).isdigit():return int(fmt.quality)
        if fmt.width and fmt.height:return min(fmt.width,fmt.height)
        return None
    eligible=[f for f in video_fmts if payload.videoQuality=='max' or
              (resolution(f) is not None and resolution(f)<=req_q)]
    if not eligible:
        return {"status":"error","error":{
            "code":"error.api.quality_unavailable" if video_fmts else "error.api.stream_not_found",
            "context":{"service":result.platform or "generic","requested_quality":payload.videoQuality}}}
    target_fmt=max(eligible,key=lambda f:(resolution(f) or 0,f.bitrate or 0))

    is_muted = payload.downloadMode == "mute"
    video_fn = f"{clean_title}_muted.mp4" if is_muted else f"{clean_title}.mp4"

    # For DASH / separate tracks, route through merge download path
    is_dash = False
    if getattr(target_fmt, "download_url", None) and "/api/download" in target_fmt.download_url:
        is_dash = True
    if target_fmt.direct_url == payload.url:
        is_dash = True

    if is_dash:
        merge_path = target_fmt.download_url if getattr(target_fmt, "download_url", None) else f"/api/download?url={urllib.parse.quote(payload.url)}&quality={target_fmt.quality or '1080'}&title={urllib.parse.quote(clean_title)}"
        if is_muted:
            merge_path += '&mute=true'
        return {
            "status": "tunnel",
            "url": f"{base_host}{merge_path}",
            "filename": video_fn
        }

    target_stream = target_fmt.direct_url if target_fmt else result.default_download_url
    if not target_stream or target_stream == payload.url:
        merge_path = f"/api/download?url={urllib.parse.quote(payload.url)}&quality=1080&title={urllib.parse.quote(clean_title)}"
        if is_muted:
            merge_path += '&mute=true'
        return {
            "status": "tunnel",
            "url": f"{base_host}{merge_path}",
            "filename": video_fn
        }

    mute_param = "&mute=true" if is_muted else ""
    return {
        "status": "tunnel",
        "url": f"{base_host}/api/stream?url={urllib.parse.quote(target_stream)}&filename={urllib.parse.quote(video_fn)}{mute_param}",
        "filename": video_fn
    }

@app.get("/api/system/version")
async def api_system_version():
    return await asyncio.to_thread(get_engine_status)

@app.get('/api/health')
async def api_health():
    import shutil
    import yt_dlp
    from app.version import build_info
    dependencies = {name:bool(shutil.which(name)) for name in ('ffmpeg','ffprobe','node')}
    from app.services import download_manager as dm
    with dm._state_lock:
        active={'workers':sum(p.poll() is None for p in dm._workers),
                'readers':sum(dm._active_file_leases.values()),
                'reserved_bytes':sum(dm._storage_reservations.values())}
    return {'status':'ok' if all(dependencies.values()) else 'degraded',
            'build':build_info(), 'dependencies':dependencies, 'engine_version':yt_dlp.version.__version__,
            'automatic_upgrade':False, 'mode':'public' if public_policy.enabled() else 'authenticated' if os.getenv('ORBIT_API_KEY') else 'local', 'active':active,
            'runtime_mode':os.getenv('FREDDEAZY_MODE', 'local'),
            'platform_availability':'requires separate live validation'}


@app.get('/api/public-policy')
async def api_public_policy():
    return {'public':public_policy.enabled(), **(public_policy.limits() if public_policy.enabled() else {})}


@app.get('/diagnostics.js', include_in_schema=False)
async def diagnostic_script():
    if public_policy.enabled():
        from fastapi.responses import Response
        return Response('// Public visitors do not access administrator diagnostics.\n', media_type='application/javascript', headers={'Cache-Control':'no-store'})
    return FileResponse(STATIC_DIR/'diagnostics.js', headers={'Cache-Control':'no-store'})


@app.get('/api/internal/deployment')
async def api_deployment():
    # Authenticated private mode is already gated by access_control; public
    # mode gates this endpoint in PublicMiddleware before it reaches here.
    from app.services import download_manager as dm
    state=public_policy.busy()
    with dm._state_lock:
        state['workers']=sum(p.poll() is None for p in dm._workers)
        state['readers']+=sum(dm._active_file_leases.values())
    from app.version import build_info
    return {'build':build_info(), 'busy':any(state.values()), 'active':state}

@app.post("/api/system/update")
async def api_system_update():
    # Pip mutates the executing environment. Deployment upgrades require restart.
    raise HTTPException(status_code=409, detail=api_error("engine_upgrade"))

# Mount frontend static directory
STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
