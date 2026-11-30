import asyncio
import hashlib
import json
import math
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from starlette.responses import FileResponse
from app.config import BASE_DIR, DATA_DIR, COOKIE_FILES, DEFAULT_UA
from app.runtime import worker_command
from app.services.safe_http import SecureYoutubeDL
from app.services.errors import classify, DownloadFailure
from app.services.recovery import RecoveryBudget, selection_key, verify_identity
from app.services.storage_admission import WorkerLease, atomic_json
from app import public_policy

TEMP_DIR = DATA_DIR / 'temp_downloads'
TEMP_DIR.mkdir(exist_ok=True)
MAX_BYTES = int(os.getenv('MAX_DOWNLOAD_BYTES', str(1_000_000_000 if public_policy.enabled() else 512 * 1024 * 1024)))
MAX_DISK_BYTES = int(os.getenv('MAX_TEMP_BYTES', str(10_000_000_000 if public_policy.enabled() else 2 * 1024 * 1024 * 1024)))
MAX_SECONDS = 600
_inflight_tasks = {}
_inflight_waiters = {}
_inflight_lock = asyncio.Lock()
_state_lock = threading.RLock()
_active_file_leases = {}
_last_access = {}
_active_prefixes = set()
_cache = {}
_slots = threading.BoundedSemaphore(public_policy.limits()['concurrent_jobs'] if public_policy.enabled() else 2)
_cleaner_stop = threading.Event()
_cleaner = None
_workers = set()
_storage_reservations = {}
_worker_paths = {}
_cancelled_keys = set()

def ensure_free_space(amount=0):
    if not public_policy.enabled():
        return
    minimum = public_policy.limits()['min_free_bytes']
    if shutil.disk_usage(TEMP_DIR).free - amount < minimum:
        raise DownloadFailure('storage')


def reserve_storage(prefix, amount):
    with _state_lock:
        ensure_free_space(max(0, amount - _storage_reservations.get(prefix, 0)))
        occupied = 0
        for p in TEMP_DIR.rglob('*'):
            if p.is_file() and not any(p.relative_to(TEMP_DIR).parts[0].startswith(k) for k in _storage_reservations):
                try:occupied += p.stat().st_size
                except FileNotFoundError:pass
        if occupied + sum(value for key,value in _storage_reservations.items() if key!=prefix) + amount > MAX_DISK_BYTES:
            raise RuntimeError('临时存储预算不足，请稍后重试')
        _storage_reservations[prefix] = amount

def release_storage(prefix):
    with _state_lock:
        _storage_reservations.pop(prefix, None)

@contextmanager
def storage_budget(prefix, amount):
    reserve_storage(prefix, amount)
    try:
        yield
    finally:
        release_storage(prefix)

def _terminate_worker(proc):
    if proc.poll() is not None:
        return
    if os.name == 'nt':
        # This PID was created and recorded by this service, never discovered
        # from a port or another application's process list.
        subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
    else:
        import signal
        os.killpg(proc.pid, signal.SIGKILL)
    proc.wait(timeout=10)

def stop_downloads():
    with _state_lock:
        workers = list(_workers)
    for proc in workers:
        try:
            _terminate_worker(proc)
        except (OSError, subprocess.SubprocessError):
            pass

def cancel_download(key):
    with _state_lock:
        _cancelled_keys.add(key)
        workers = [p for p in _workers if getattr(p,'orbit_key',None) == key]
    for proc in workers:
        _terminate_worker(proc)

def download_progress(key):
    with _state_lock:
        prefix = _worker_paths.get(key)
    if prefix:
        try:
            return json.loads((TEMP_DIR/(prefix+'.progress.json')).read_text(encoding='utf-8'))
        except (OSError,ValueError):
            pass
    return {'phase':'waiting','downloaded_bytes':0}

def _worker_used_bytes(prefix):
    size=0
    for path in TEMP_DIR.glob(prefix+'*'):
        try:
            if path.is_file():size+=path.stat().st_size
        except OSError:pass
    return size


def _reserve_with_margin(prefix,amount):
    padding=min(MAX_BYTES,64*1024,MAX_DISK_BYTES//100)
    try:reserve_storage(prefix,amount+padding)
    except RuntimeError:reserve_storage(prefix,amount)


def _service_storage_request(prefix,last_request):
    try:
        request=json.loads((TEMP_DIR/(prefix+'.storage-request.json')).read_text(encoding='utf-8'))
    except (OSError,ValueError):return last_request
    identifier=request.get('id');amount=request.get('bytes')
    if not isinstance(identifier,str) or not re.fullmatch('[a-f0-9]{32}',identifier):
        raise DownloadFailure('storage')
    if not isinstance(amount,int) or not 0<amount<=MAX_DISK_BYTES:
        raise DownloadFailure('storage')
    if identifier==last_request:return last_request
    try:
        _reserve_with_margin(prefix,max(amount,_worker_used_bytes(prefix)))
    except RuntimeError:
        # The worker is blocked inside its storage request, so retain only its
        # bytes already written. Two underestimated transfers must not each
        # hold a large unused allowance while waiting for the other to finish.
        used=_worker_used_bytes(prefix)
        with _state_lock:reserved=_storage_reservations.get(prefix,0)
        if reserved>used:_reserve_with_margin(prefix,used)
        return last_request
    atomic_json(TEMP_DIR/(prefix+'.storage-grant.json'),{'id':identifier})
    return identifier


def _run_worker(url, output_path, quality, is_audio, platform, muted):
    log_path = TEMP_DIR / (Path(output_path).stem + '.worker.log')
    proc = None
    success = False
    deadline=time.monotonic()+MAX_SECONDS
    prefix=Path(output_path).stem
    worker_key = Path(output_path).stem.split('_')[0]
    try:
        with _state_lock:
            if worker_key in _cancelled_keys:
                raise RuntimeError('下载已取消')
        with _state_lock:
            _storage_reservations[prefix]=0
        with log_path.open('wb') as log:
            proc = subprocess.Popen(worker_command(),
                cwd=str(BASE_DIR), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                start_new_session=os.name != 'nt',
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == 'nt' else 0)
            with _state_lock:
                proc.orbit_key = Path(output_path).stem.split('_')[0]
                _workers.add(proc)
                _active_prefixes.add(Path(output_path).stem)
                _worker_paths[proc.orbit_key] = Path(output_path).stem
                cancelled = worker_key in _cancelled_keys
            if cancelled:
                _terminate_worker(proc)
                raise RuntimeError('下载已取消')
            payload = json.dumps(dict(url=url, output_path=output_path, quality=quality,
                                      is_audio=is_audio, platform=platform, muted=muted, storage_control=True)).encode()
            message=payload;last_request=None
            while True:
                remaining=deadline-time.monotonic()
                if remaining<=0:
                    _terminate_worker(proc)
                    raise RuntimeError('下载或转码超过时间限制')
                try:
                    stdout,_=proc.communicate(message,timeout=min(.2,remaining))
                    break
                except subprocess.TimeoutExpired:
                    message=None
                    ensure_free_space()
                    last_request=_service_storage_request(prefix,last_request)
                    used=_worker_used_bytes(prefix)
                    with _state_lock:reserved=_storage_reservations.get(prefix,0)
                    if reserved and used>reserved:
                        try:_reserve_with_margin(prefix,used)
                        except RuntimeError:raise DownloadFailure('storage')
            if proc.returncode:
                with log_path.open('rb') as error_log:
                    error_log.seek(0,2)
                    error_log.seek(max(0,error_log.tell()-4096))
                    detail=error_log.read().decode('utf-8',errors='replace')[-1200:]
                try:
                    failure = json.loads(stdout).get('error')
                except (ValueError, TypeError):
                    failure = None
                if isinstance(failure, dict):
                    raise DownloadFailure.from_public(failure)
                raise classify(RuntimeError(detail.strip() or '下载任务失败'))
            used=_worker_used_bytes(prefix)
            with _state_lock:reserved=_storage_reservations.get(prefix,0)
            if reserved and used>reserved:_reserve_with_margin(prefix,used)
            result = Path(json.loads(stdout)['path']).resolve()
            if result.parent != TEMP_DIR.resolve() or not result.is_file():
                raise RuntimeError('下载任务未生成有效结果')
            success = True
            return str(result)
    finally:
        if proc is not None:
            if proc.poll() is None:
                _terminate_worker(proc)
            with _state_lock:
                _workers.discard(proc)
                _active_prefixes.discard(Path(output_path).stem)
                _worker_paths.pop(getattr(proc,'orbit_key',''),None)
        release_storage(Path(output_path).stem)
        # UI polling or antivirus can briefly retain these files on Windows.
        # Sidecar cleanup must not replace the download result or its real error.
        for sidecar in (log_path,
                        TEMP_DIR/(Path(output_path).stem+'.progress.json'),
                        TEMP_DIR/(Path(output_path).stem+'.progress.tmp'),
                        *(TEMP_DIR/(prefix+suffix) for suffix in ('.storage-request.json','.storage-request.tmp','.storage-grant.json','.storage-grant.tmp'))):
            try:
                sidecar.unlink(missing_ok=True)
            except OSError:
                pass  # The normal expired-file cleaner can retry later.
        if not success:
            for partial in TEMP_DIR.glob(Path(output_path).stem+'*'):
                if partial.is_file():
                    try:partial.unlink(missing_ok=True)
                    except OSError:pass

def acquire_file_lease(path_or_name, lease_duration=None):
    name = Path(path_or_name).name
    with _state_lock:
        _active_file_leases[name] = _active_file_leases.get(name, 0) + 1

def release_file_lease(path_or_name):
    name = Path(path_or_name).name
    with _state_lock:
        count = _active_file_leases.get(name, 0)
        if count <= 1:
            _active_file_leases.pop(name, None)
        else:
            _active_file_leases[name] = count - 1

def is_file_active(path):
    with _state_lock:
        return bool(_active_file_leases.get(path.name, 0)) or any(prefix in path.name for prefix in _active_prefixes)

def generation(path):
    s = Path(path).stat()
    return (s.st_ino, s.st_mtime_ns, s.st_size)

def cleanup_file(path, expected_mtime=None, expected_generation=None):
    with _state_lock:
        p = Path(path)
        if not p.exists() or is_file_active(p):
            return False
        if expected_generation is not None and generation(p) != expected_generation:
            return False
        if expected_mtime is not None and p.stat().st_mtime != expected_mtime:
            return False
        p.unlink(missing_ok=True)
        return True

class ManagedFileResponse(FileResponse):
    """A counted reader lives until ASGI send finishes or disconnects."""
    def __init__(self, path, **kwargs):
        self._leased_path = Path(path)
        acquire_file_lease(self._leased_path)
        try:
            super().__init__(str(path), **kwargs)
        except BaseException:
            release_file_lease(self._leased_path)
            raise

    async def __call__(self, scope, receive, send):
        try:
            return await super().__call__(scope, receive, send)
        finally:
            # Preserve mtime/ETag for If-Range; track access independently.
            with _state_lock:
                _last_access[self._leased_path.name]=time.time()
            release_file_lease(self._leased_path)

def _owned_transcode_tree(folder):
    """Inspect only our orphan candidates; never follow a symlink or junction."""
    root=TEMP_DIR.resolve()
    if (not folder.name.startswith('orbit-transcode-') or folder.is_symlink()
            or folder.is_junction() or folder.resolve().parent != root):
        return None
    records=[]
    def visit(path):
        if path.is_symlink() or path.is_junction() or not path.resolve().is_relative_to(root):
            raise ValueError('linked cache entry')
        records.append((path,generation(path)))
        if path.is_dir():
            for child in path.iterdir():visit(child)
    try:
        visit(folder)
        size=sum(g[2] for path,g in records if path.is_file())
        modified=max(g[1]/1e9 for _,g in records)
        return size,modified,records
    except (OSError,ValueError):
        return None

def _remove_orphan_transcode(folder, records):
    # The caller holds _state_lock, also used when acquiring storage ownership.
    if folder.name in _storage_reservations or is_file_active(folder):return False
    if folder.resolve().parent != TEMP_DIR.resolve() or not folder.name.startswith('orbit-transcode-'):return False
    try:
        if any(generation(path)!=expected for path,expected in records):return False
        if _owned_transcode_tree(folder) is None:return False
        shutil.rmtree(folder)
        return True
    except OSError:
        return False


def purge_expired_temp_files(max_age_seconds=None, max_dir_size_mb=None):
    if max_age_seconds is None:
        max_age_seconds = public_policy.limits()['retention_seconds'] if public_policy.enabled() else 600
    limit = max_dir_size_mb * 1024 * 1024 if max_dir_size_mb is not None else MAX_DISK_BYTES
    with _state_lock:
        files = []
        directories = []
        for p in TEMP_DIR.iterdir():
            if p.is_dir():
                tree=_owned_transcode_tree(p)
                if tree:
                    size,modified,records=tree
                    if time.time()-modified>max_age_seconds and _remove_orphan_transcode(p,records):
                        continue
                    directories.append((p,modified,size,records))
                continue
            if not p.is_file() or p.is_symlink():
                continue
            try:
                s = p.stat()
                age_limit = 300 if p.suffix in ('.part', '.ytdl') else max_age_seconds
                if time.time() - max(s.st_mtime,_last_access.get(p.name,0)) > age_limit and not is_file_active(p):
                    cleanup_file(p, expected_generation=generation(p))
                else:
                    files.append((p, s.st_mtime, s.st_size))
            except OSError:
                pass
        for key,path in list(_cache.items()):
            if not Path(path).exists():
                _cache.pop(key,None)
        for name in list(_last_access):
            if not (TEMP_DIR/name).exists():
                _last_access.pop(name,None)
        total = sum(size for _, _, size in files)+sum(item[2] for item in directories)
        for folder,modified,size,records in sorted(directories,key=lambda item:item[1]):
            if total<=limit:break
            # Avoid the interval between directory creation and lease acquisition.
            if time.time()-modified>60 and _remove_orphan_transcode(folder,records):
                total-=size
        for p, _, size in sorted(files, key=lambda item: item[1]):
            if total <= limit:
                break
            try:
                if cleanup_file(p, expected_generation=generation(p)):
                    total -= size
            except OSError:
                pass

def start_temp_cleaner():
    global _cleaner
    if _cleaner and _cleaner.is_alive():
        return
    _cleaner_stop.clear()
    purge_expired_temp_files()
    def run():
        interval = public_policy.limits()['cleanup_interval_seconds'] if public_policy.enabled() else 30
        while not _cleaner_stop.wait(interval):
            try:
                purge_expired_temp_files()
                if public_policy.enabled():public_policy.housekeeping()
            except (OSError, sqlite3.Error):
                import logging
                logging.getLogger(__name__).warning('Temporary cache cleanup could not finish')
    _cleaner = threading.Thread(target=run, daemon=True, name='orbit-cleaner')
    _cleaner.start()

def stop_temp_cleaner():
    _cleaner_stop.set()

def sanitize_filename(name):
    return re.sub(r'[\x00-\x1f\\/*?:"<>|]', '', name).strip()[:80] or 'video'

def _get_cache_key(url, quality, is_audio, muted=False, platform='generic'):
    return hashlib.sha256(f'{url}|{quality}|{is_audio}|{muted}|{platform}'.encode()).hexdigest()[:24]

def _probe(path, audio=False, muted=False, expected_duration=None, max_resolution=None, expected_audio=False, strict=False, timeout=20):
    deadline=time.monotonic()+timeout
    result = subprocess.run(['ffprobe', '-v', 'error', '-protocol_whitelist', 'file,pipe,crypto,data', '-show_streams', '-show_format', '-of', 'json', str(path)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=min(20,timeout))
    if result.returncode:
        raise RuntimeError('媒体文件不完整或格式无效')
    details=json.loads(result.stdout)
    tracks = details.get('streams', [])
    if audio:
        if not any(t.get('codec_name') == 'mp3' for t in tracks):
            raise RuntimeError('未生成正确的 MP3 音频')
    elif not any(t.get('codec_type') == 'video' for t in tracks):
        raise RuntimeError('输出文件不含视频轨')
    if expected_audio and not audio and not muted and not any(t.get('codec_type')=='audio' for t in tracks):
        raise DownloadFailure('integrity','validating')
    if not audio:
        video=next((t for t in tracks if t.get('codec_type')=='video'),{})
        if not video.get('width') or not video.get('height'):
            raise DownloadFailure('integrity','validating')
    if muted and any(t.get('codec_type') == 'audio' for t in tracks):
        raise RuntimeError('静音处理未完成')
    if max_resolution:
        video=next((t for t in tracks if t.get('codec_type')=='video'),{})
        if min(video.get('width') or 0,video.get('height') or 0)>max_resolution:
            raise RuntimeError('实际视频超过所选画质上限，请选择源文件实际支持的画质')
    if expected_duration:
        duration=float(details.get('format',{}).get('duration') or 0)
        if not math.isfinite(duration) or duration < float(expected_duration)-max(2,float(expected_duration)*0.02):
            raise RuntimeError('媒体时长明显不足，下载可能不完整')
    if strict:
        check=subprocess.run(['ffmpeg','-v','error','-xerror','-err_detect','explode',
            '-protocol_whitelist','file,pipe,crypto,data','-i',str(path),
            '-map','0:v?','-map','0:a?','-f','null','-'],stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,timeout=max(0.01,deadline-time.monotonic()))
        if check.returncode:
            raise DownloadFailure('integrity','validating')
    return details


def select_video(ctx, height, muted=False):
    """Compare landscape and portrait together, rather than fallback order."""
    options=[]
    for index,f in enumerate(ctx.get('formats') or []):
        if not f.get('url') or f.get('vcodec')=='none' or f.get('ext') in ('mhtml','storyboard'):
            continue
        w,h=f.get('width') or 0,f.get('height') or 0
        resolution=min(w,h) if w and h else w or h
        if resolution>height or (not resolution and f.get('format_id')=='hd' and height<720):
            continue
        if not resolution and f.get('ext') not in ('mp4','webm','mkv','mov'):
            continue
        options.append((resolution,index,f))
    if not options:
        raise RuntimeError('源视频没有所选画质，请选择实际列出的画质')
    v=max(options,key=lambda item:(item[0],item[1]))[2]
    audio=next((f for f in reversed(ctx.get('formats') or []) if f.get('vcodec')=='none' and f.get('url')),None)
    if not muted and v.get('acodec')=='none' and audio:
        yield {**v,'format_id':str(v['format_id'])+'+'+str(audio['format_id']),
               'requested_formats':[v,audio],'ext':'mp4',
               'protocol':v.get('protocol','https')+'+'+audio.get('protocol','https'),
               'acodec':audio.get('acodec')}
    else:
        yield v

def _sync_download(url, output_path, quality='1080', is_audio=False, platform='generic', muted=False, cancel=None, storage_control=False):
    started = time.monotonic()
    last_progress = [0.0]
    phase = ['extracting']
    def report(phase, **details):
        temporary=TEMP_DIR/(Path(output_path).stem+'.progress.tmp')
        final=TEMP_DIR/(Path(output_path).stem+'.progress.json')
        try:
            temporary.write_text(json.dumps({'phase':phase,**details}),encoding='utf-8')
            os.replace(temporary,final)
        except PermissionError:
            # Windows can briefly hold the snapshot open during UI polling.
            # Progress is best effort; the next update must not abort media.
            pass
    def cleanup_attempt():
        prefix=Path(output_path).stem
        for candidate in TEMP_DIR.glob(prefix+'*'):
            if candidate.is_file() and not candidate.name.endswith(('.worker.log','.progress.json','.progress.tmp','.storage-request.json','.storage-request.tmp','.storage-grant.json','.storage-grant.tmp')):
                candidate.unlink(missing_ok=True)
    budget=RecoveryBudget(MAX_SECONDS,cancel,report,cleanup_attempt)
    lease=WorkerLease(TEMP_DIR,Path(output_path).stem,budget,report,MAX_BYTES,is_audio,muted,storage_control)
    def progress(data):
        budget.check()
        lease.progress(data)
        if cancel and cancel.is_set():
            raise RuntimeError('下载已取消')
        if time.monotonic() - started > MAX_SECONDS:
            raise RuntimeError('下载超过时间限制')
        if (data.get('downloaded_bytes') or 0) > MAX_BYTES or (data.get('total_bytes') or 0) > MAX_BYTES:
            raise RuntimeError('文件超过大小限制')
        files = [p for p in TEMP_DIR.rglob('*') if p.is_file()]
        disk_used=0
        for path in files:
            try:disk_used+=path.stat().st_size
            except FileNotFoundError:pass
        if disk_used > MAX_DISK_BYTES:
            raise RuntimeError('临时存储已满，请稍后重试')
        if time.monotonic()-last_progress[0]>0.25 or data.get('status')=='finished':
            total=data.get('total_bytes') or data.get('total_bytes_estimate')
            done=data.get('downloaded_bytes') or 0
            report('processing' if data.get('status')=='finished' else 'downloading',downloaded_bytes=done,total_bytes=total,
                   percentage=round(min(100,done/total*100),1) if total else None)
            last_progress[0]=time.monotonic()
    opts = dict(quiet=True, no_warnings=True, noprogress=True, outtmpl=output_path, noplaylist=True,
                retries=0, fragment_retries=0, extractor_retries=0, file_access_retries=0,
                socket_timeout=15, concurrent_fragment_downloads=1, continuedl=False,
                skip_unavailable_fragments=False,
                progress_hooks=[progress], max_filesize=MAX_BYTES, hls_prefer_native=True,
                proxy='', cachedir=False, js_runtimes={'node':{}}, compat_opts={'no-direct-merge'},
                http_headers={'User-Agent':DEFAULT_UA},
                format_sort=['res','vcodec:avc','acodec:aac','br'],
                postprocessor_args={'ffmpeg_i':['-protocol_whitelist','file,pipe,crypto,data']})
    opts['orbit_platform']=platform
    opts['orbit_recovery']=budget
    def postprocess(data):
        phase[0]='processing'
        report('processing')
        budget.check()
    opts['postprocessor_hooks']=[postprocess]
    if platform == 'bilibili':
        opts['http_headers']['Referer'] = 'https://www.bilibili.com/'
        # Some Bilibili CDN paths truncate large/open-ended responses. Use
        # bounded ranges so retries resume a small piece on official mirrors.
        opts['http_chunk_size'] = 512 * 1024
    cookie = COOKIE_FILES.get(platform)
    if cookie and cookie.exists():
        opts['cookiefile'] = str(cookie)
    h = 4320 if quality == 'max' else int(quality) if str(quality).isdigit() else 1080
    if not is_audio and quality != 'max' and not str(quality).isdigit():
        raise RuntimeError('不支持的画质，请选择实际列出的画质')
    if not is_audio and not 144 <= h <= 4320:
        raise RuntimeError('不支持的画质范围，请选择 144P 至 4320P')
    if is_audio:
        # TikTok's standalone music can be a different-length soundtrack.
        # Extract the actual video's audio before considering audio-only media.
        audio_format = 'best[vcodec!=none][acodec!=none]/bestaudio/best' if platform == 'tiktok' else 'bestaudio/best'
        opts.update(format=audio_format, postprocessors=[{'key':'FFmpegExtractAudio','preferredcodec':'mp3','preferredquality':'192'}])
    elif muted:
        opts.update(format=lambda ctx:select_video(ctx,h,True), merge_output_format='mp4')
    else:
        opts.update(format=lambda ctx:select_video(ctx,h), merge_output_format='mp4')
    prefix = Path(output_path).stem
    with _state_lock:
        _active_prefixes.add(prefix)
    try:
        original_info=None
        selected_key=None
        expects_audio=False
        base_selector=opts['format']
        def select(ctx):
            nonlocal selected_key, expects_audio
            selector=base_selector if callable(base_selector) else ydl.build_format_selector(base_selector)
            chosen=list(selector(ctx))
            if not chosen:
                raise DownloadFailure('quality_unavailable','extracting')
            current=selection_key(chosen[0])
            if selected_key is not None and current!=selected_key:
                raise DownloadFailure('quality_unavailable','extracting')
            selected_key=current
            lease.select(chosen[0])
            expects_audio=any(node.get('acodec') not in (None,'none','unknown')
                for node in (chosen[0].get('requested_formats') or [chosen[0]]))
            return iter(chosen)
        opts['format']=select
        for round_index in range(3):
            budget.check()
            phase[0]='extracting'
            report('extracting',attempt=round_index+1,max_attempts=3)
            try:
                with SecureYoutubeDL(opts) as ydl:
                    if platform in ('douyin','kuaishou','xiaohongshu'):
                        from app.extractors.domestic_media import media_info
                        info=media_info(url,platform)
                    else:
                        info=ydl.extract_info(url,download=False)
                    if not info or info.get('_type') in ('playlist','multi_video'):
                        raise RuntimeError('请下载单个媒体项目；图集请逐项保存')
                    verify_identity(original_info,info)
                    original_info=original_info or dict(info)
                    phase[0]='downloading'
                    report('downloading')
                    ydl.process_ie_result(info,download=True)
                break
            except Exception as exc:
                failure=classify(exc,phase[0])
                if round_index==2 or not budget.can_retry(failure):
                    raise failure from exc
                budget.wait(failure,round_index+1,
                            'refreshing' if failure.code=='source_expired' else 'retrying')
                cleanup_attempt()
        progress({})
        candidates = [p for p in TEMP_DIR.glob(prefix + '.*') if p.suffix.lower() in ('.mp4','.mp3','.m4a','.webm','.mkv') and p.stat().st_size]
        preferred = next((p for p in candidates if p.suffix == ('.mp3' if is_audio else '.mp4')), None)
        path = preferred or (candidates[0] if candidates else None)
        if path is None:
            raise RuntimeError('未生成完整媒体文件')
        if not is_audio and (path.suffix != '.mp4' or muted):
            final = TEMP_DIR / (prefix + '_final.mp4')
            cmd = ['ffmpeg','-v','error','-y','-protocol_whitelist','file,pipe,crypto,data','-i',str(path),'-map','0:v:0','-c:v','copy']
            cmd += ['-an'] if muted else ['-map','0:a?','-c:a','copy']
            cmd += ['-movflags','+faststart',str(final)]
            with (TEMP_DIR / (prefix + '.log')).open('wb') as log:
                ret = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=log, timeout=min(180,budget.remaining()))
            if ret.returncode:
                raise RuntimeError('视频封装失败')
            path = final
        phase[0]='validating'
        budget.check()
        report('validating')
        _probe(path, audio=is_audio, muted=muted, expected_duration=info.get('duration'),
               max_resolution=None if is_audio else h,expected_audio=expects_audio,
               strict=budget.attempts>1 or os.getenv('FREDDEAZY_STRICT_MEDIA')=='1',
               timeout=min(120,budget.remaining()))
        budget.check()
        if path.stat().st_size > MAX_BYTES:
            raise RuntimeError('合并文件超过大小限制')
        return str(path)
    except BaseException:
        for p in TEMP_DIR.glob(prefix + '.*'):
            if not p.name.endswith('.worker.log'):
                try:p.unlink(missing_ok=True)
                except OSError:pass
        for p in TEMP_DIR.glob(prefix + '_final.*'):
            p.unlink(missing_ok=True)
        from app.diagnostics import record_failure
        failure=record_failure(sys.exc_info()[1],phase[0],{'platform':platform,'quality':quality,'worker_id':prefix})
        raise failure
    finally:
        with _state_lock:
            _active_prefixes.discard(prefix)

async def prepare_download(url, title, quality='1080', is_audio=False, platform='generic', muted=False, *, cancel_when_unused=False):
    key = _get_cache_key(url, quality, is_audio, muted, platform)
    with _state_lock:
        cached = _cache.get(key)
        if cached and Path(cached).exists() and time.time() - max(Path(cached).stat().st_mtime,_last_access.get(Path(cached).name,0)) < 600:
            return cached
    async with _inflight_lock:
        if key in _inflight_tasks:
            task = _inflight_tasks[key]
        else:
            if not _slots.acquire(blocking=False):
                raise RuntimeError('下载任务繁忙，请稍后重试')
            # A generation has a unique path. Old readers/deletions cannot
            # affect a new download of the same URL.
            output = TEMP_DIR / f'{key}_{uuid.uuid4().hex}.%(ext)s'
            with _state_lock:
                _cancelled_keys.discard(key)
            cancel = threading.Event()
            async def job():
                try:
                    result = await asyncio.to_thread(_run_worker, url, str(output), quality, is_audio, platform, muted)
                    with _state_lock:
                        _cache[key] = result
                    return result
                finally:
                    _slots.release()
                    _inflight_tasks.pop(key, None)
                    with _state_lock:
                        _cancelled_keys.discard(key)
            task = asyncio.create_task(job())
            # Observe shared-task errors even if every caller disconnected.
            task.add_done_callback(lambda done:done.exception() if not done.cancelled() else None)
            _inflight_tasks[key] = task
        _inflight_waiters[task] = _inflight_waiters.get(task, 0) + 1
    cancelled = False
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        cancelled = True
        raise
    finally:
        async def detach():
            # Keep new callers out while the last cancelled consumer drains the
            # old worker. A retry must not attach to a terminating generation.
            async with _inflight_lock:
                remaining = _inflight_waiters.get(task, 1) - 1
                if remaining:
                    _inflight_waiters[task] = remaining
                else:
                    _inflight_waiters.pop(task, None)
                    if cancelled and cancel_when_unused and not task.done():
                        await asyncio.to_thread(cancel_download, key)
                        await asyncio.gather(task, return_exceptions=True)
        await asyncio.shield(detach())
