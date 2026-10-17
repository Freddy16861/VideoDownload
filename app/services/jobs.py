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

_jobs = {}
MAX_JOBS = 64

def snapshot(job_id):
    job=_jobs[job_id]
    if job['status']=='ready' and job.get('path') and not Path(job['path']).is_file():
        failure=record_failure(DownloadFailure('file_expired','transfer'), context={'task_id':job_id})
        job.update(status='error',error=str(failure),error_info=failure.public())
        job.pop('download_url',None)
    output={k:v for k,v in job.items() if k not in ('task','key','created','path')}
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
    identifier=uuid.uuid4().hex
    key=dm._get_cache_key(url,quality,is_audio,muted,platform)
    job={'id':identifier,'platform':platform,'status':'running','created':time.time(),'key':key}
    _jobs[identifier]=job
    async def run():
        try:
            path=await dm.prepare_download(url,title,quality,is_audio,platform,muted,cancel_when_unused=True)
            job.update(status='ready',path=path,filename=dm.sanitize_filename(title)+Path(path).suffix,
                       bytes=Path(path).stat().st_size,download_url='/api/file/'+Path(path).name+'?filename='+quote(dm.sanitize_filename(title)+Path(path).suffix))
        except asyncio.CancelledError:
            job['status']='cancelled'
        except Exception as exc:
            failure=record_failure(exc, context={'task_id':identifier,'platform':platform,'quality':quality})
            job.update(status='error',error=str(failure),error_info=failure.public())
    job['task']=asyncio.create_task(run())
    return snapshot(identifier)

async def cancel_job(job_id):
    job=_jobs[job_id]
    if job['status']=='running':
        job['task'].cancel()
        await asyncio.gather(job['task'],return_exceptions=True)
        job['status']='cancelled'
    return snapshot(job_id)
