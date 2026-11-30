"""Task API for a later frontend: status, real byte progress and cancellation."""
import asyncio
import time
import uuid
from pathlib import Path
from urllib.parse import quote
from app.extractors.router import detect_platform
from app.services import download_manager as dm
from app.services.errors import classify, DownloadFailure
from app.diagnostics import record_failure
from app import public_policy

_jobs = {}
MAX_JOBS = 64

def snapshot(job_id):
    job=_jobs[job_id]
    public_policy.require_owner(job.get('owner'))
    if job['status']=='ready' and job.get('path') and not Path(job['path']).is_file():
        failure=record_failure(DownloadFailure('file_expired','transfer'), context={'task_id':job_id})
        job.update(status='error',error=str(failure),error_info=failure.public())
        job.pop('download_url',None)
    output={k:v for k,v in job.items() if k not in ('task','key','created','path','owner')}
    if job['status']=='running':
        output['progress']=dm.download_progress(job['key'])
    return output

async def create_job(url,title,quality,is_audio,muted=False):
    for key in list(_jobs):
        if _jobs[key]['status']!='running' and time.time()-_jobs[key]['created']>3600:
            _jobs.pop(key)
    if len(_jobs)>=MAX_JOBS:
        finished=[key for key in _jobs if _jobs[key]['status']!='running']
        if not finished:
            raise RuntimeError('任务记录已满，请稍后重试')
        _jobs.pop(min(finished,key=lambda key:_jobs[key]['created']))
    platform=detect_platform(url)[0]
    owner=public_policy.admit() if public_policy.enabled() else None
    identifier=uuid.uuid4().hex
    key=dm._get_cache_key(url,quality,is_audio,muted,platform)
    job={'id':identifier,'platform':platform,'status':'running','created':time.time(),'key':key,'owner':owner}
    _jobs[identifier]=job
    async def run():
        try:
            if owner:
                async with public_policy.processing_slot():
                    path=await dm.prepare_download(url,title,quality,is_audio,platform,muted,cancel_when_unused=True)
                if Path(path).stat().st_size > public_policy.limits()['max_file_bytes']:
                    raise DownloadFailure('size_limit')
                public_policy.grant('file', Path(path).name)
                with dm._state_lock:
                    dm._last_access[Path(path).name]=time.time()
            else:
                path=await dm.prepare_download(url,title,quality,is_audio,platform,muted,cancel_when_unused=True)
            job.update(status='ready',path=path,filename=dm.sanitize_filename(title)+Path(path).suffix,
                       bytes=Path(path).stat().st_size,download_url='/api/file/'+Path(path).name+'?filename='+quote(dm.sanitize_filename(title)+Path(path).suffix))
        except asyncio.CancelledError:
            job['status']='cancelled'
        except Exception as exc:
            failure=record_failure(exc, context={'task_id':identifier,'platform':platform,'quality':quality})
            job.update(status='error',error=str(failure),error_info=failure.public())
        finally:
            if owner:public_policy.release(owner)
    job['task']=asyncio.create_task(run())
    if owner:
        job['task'].add_done_callback(lambda _:public_policy.release(owner))
    return snapshot(identifier)

async def cancel_job(job_id):
    job=_jobs[job_id]
    public_policy.require_owner(job.get('owner'))
    if job['status']=='running':
        job['task'].cancel()
        await asyncio.gather(job['task'],return_exceptions=True)
        job['status']='cancelled'
    return snapshot(job_id)
