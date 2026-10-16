"""One report for offline regression and opt-in real HTTP media checks.

No credentials or signed media URLs are copied into reports. Each server owns
an independent data directory, port and process. Live samples may disappear.
"""
import argparse
from contextlib import contextmanager
import hashlib
import http.cookiejar
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from app.services.errors import classify, DownloadFailure
from app.version import build_info

@contextmanager
def server(output,runtime='local',executable=None):
    folder=output/runtime;folder.mkdir(parents=True,exist_ok=True)
    env=os.environ.copy()
    for name in ('ORBIT_API_KEY','FREDDEAZY_MODE','FREDDEAZY_DATA_DIR','PYTHONHOME','PYTHONPATH'):
        env.pop(name,None)
    env['FREDDEAZY_DATA_DIR']=str(folder/'data')
    env['FREDDEAZY_STRICT_MEDIA']='1'
    key=secrets.token_urlsafe(32)
    if runtime=='server':env['ORBIT_API_KEY']=key
    command=[str(executable)] if executable else [sys.executable,str(ROOT/'run.py')]
    if not executable:command+=['--mode',runtime]
    command+=['--no-browser','--port','0']
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    log_path=folder/'server.log'
    with log_path.open('wb') as log:
        proc=subprocess.Popen(command,cwd=ROOT,env=env,stdout=log,stderr=log)
        try:
            base=None
            for _ in range(200):
                if proc.poll() is not None:raise RuntimeError('Isolated server failed to start')
                match=re.search(r'http://127\.0\.0\.1:\d+',log_path.read_text(encoding='utf-8',errors='replace'))
                if match:base=match[0];break
                time.sleep(.1)
            if not base:raise RuntimeError('Isolated server startup timed out')
            def request(path,body=None,headers=None,method=None):
                data=json.dumps(body).encode() if body is not None else None
                return opener.open(urllib.request.Request(base+path,data=data,method=method,headers={'Content-Type':'application/json',**(headers or {})}),timeout=90)
            def api(path,body=None,method=None):
                with request(path,body,method=method) as response:return json.load(response)
            for _ in range(100):
                try:
                    if runtime=='server':api('/auth/session',{'key':key})
                    health=api('/api/health');break
                except (OSError,ValueError):time.sleep(.1)
            else:raise RuntimeError('Isolated server did not become healthy')
            yield api,request,health,folder
        finally:
            proc.terminate()
            try:proc.wait(timeout=15)
            except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=5)

def check_sample(sample,mode,api,request,folder,timeout):
    record={'sample':sample['id'],'platform':sample['platform'],'mode':mode,'status':'failed'}
    job=None;started=time.monotonic()
    try:
        parsed=api('/api/parse',{'url':sample['url']})
        if parsed['status']!='ok':raise DownloadFailure.from_public(parsed.get('error_info') or {})
        if parsed.get('platform')!=sample['platform']:raise DownloadFailure('integrity','extracting')
        job=api('/api/jobs',{'url':parsed.get('original_url') or sample['url'],'title':'acceptance',
              'quality':'audio' if mode=='audio' else '720','is_audio':mode=='audio','mute':mode=='mute'})
        deadline=time.monotonic()+timeout;phases=set()
        while time.monotonic()<deadline:
            job=api('/api/jobs/'+job['id']);phases.add(job.get('progress',{}).get('phase',job['status']))
            if job['status'] in ('ready','error','cancelled'):break
            time.sleep(.5)
        if job['status']=='error':raise DownloadFailure.from_public(job.get('error_info') or {})
        if job['status']!='ready':raise DownloadFailure('timeout')
        expected=job['bytes'];count=min(expected,256)
        with request(job['download_url'],headers={'Range':f'bytes=0-{count-1}'}) as response:
            first=response.read()
            if response.status!=206 or len(first)!=count:raise DownloadFailure('integrity','transfer')
        path=folder/(sample['id']+'-'+mode+('.mp3' if mode=='audio' else '.mp4'))
        digest=hashlib.sha256();size=0
        with request(job['download_url']) as response,path.open('wb') as target:
            while chunk:=response.read(65536):target.write(chunk);digest.update(chunk);size+=len(chunk)
        with path.open('rb') as saved:prefix=saved.read(count)
        if size!=expected or prefix!=first:raise DownloadFailure('integrity','transfer')
        from app.services.download_manager import _probe
        probe=_probe(path,audio=mode=='audio',muted=mode=='mute',expected_audio=sample.get('expect_audio',False),
                     expected_duration=parsed.get('duration'),max_resolution=None if mode=='audio' else 720,strict=True,timeout=120)
        record.update(status='passed',bytes=size,sha256=digest.hexdigest(),duration=probe.get('format',{}).get('duration'),
                      tracks=[x.get('codec_type') for x in probe.get('streams',[])],phases=sorted(phases))
    except Exception as exc:
        failure=classify(exc)
        conditional={'network','rate_limited','login_required','access_denied','source_expired','unavailable','timeout'}
        record.update(status='blocked' if failure.code in conditional else 'failed',error=failure.public())
    finally:
        if job and job.get('status')=='running':
            try:api('/api/jobs/'+job['id'],method='DELETE')
            except Exception:pass
        record['seconds']=round(time.monotonic()-started,2)
    return record

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live',action='store_true')
    parser.add_argument('--skip-offline',action='store_true')
    parser.add_argument('--platform',action='append',default=[])
    parser.add_argument('--modes',default='video')
    parser.add_argument('--runtime',choices=['local','server','desktop'],default='local')
    parser.add_argument('--executable',type=Path)
    parser.add_argument('--timeout',type=int,default=180)
    parser.add_argument('--output',type=Path,default=ROOT/'validation_modes'/'reliability')
    args=parser.parse_args();args.output=args.output.resolve();args.output.mkdir(parents=True,exist_ok=True)
    samples=json.loads((ROOT/'tests/media_samples.json').read_text(encoding='utf-8'))
    available={s['platform'] for s in samples}
    if set(args.platform)-available:parser.error('Unknown platform')
    if set(args.modes.split(','))-{'video','audio','mute'}:parser.error('Unknown mode')
    report={'build':build_info(),'runtime':args.runtime,'results':[]}
    if args.executable:
        if args.runtime!='desktop':parser.error('--executable requires --runtime desktop')
        with args.executable.open('rb') as executable_file:
            report['executable_sha256']=hashlib.file_digest(executable_file,'sha256').hexdigest()
    def save():
        report['summary']={name:sum(x['status']==name for x in report['results']) for name in ('passed','failed','blocked','skipped')}
        (args.output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    if not args.skip_offline:
        for label,command in [('python',[sys.executable,'-m','unittest','discover','-s','tests','-p','test_*.py','-q']),
                              ('javascript',['node','--test','tests/test_download_ui.cjs','tests/test_website.cjs'])]:
            with (args.output/(label+'.log')).open('wb') as log:
                result=subprocess.run(command,cwd=ROOT,stdout=log,stderr=log,timeout=180)
            report['results'].append({'check':label,'status':'passed' if result.returncode==0 else 'failed'})
            save()
    selected=[s for s in samples if not args.platform or s['platform'] in args.platform]
    if args.live:
        try:
            with server(args.output,args.runtime,args.executable) as (api,request,health,folder):
                report['running_build']=health.get('build');report['engine']=health.get('engine_version')
                for sample in selected:
                    for mode in args.modes.split(','):
                        if mode not in sample.get('modes',[]):
                            report['results'].append({'sample':sample['id'],'mode':mode,'status':'skipped','reason':'This sample does not support this mode'})
                            save();continue
                        print(sample['platform']+' '+mode+': checking',flush=True)
                        item=check_sample(sample,mode,api,request,folder,args.timeout)
                        report['results'].append(item);save()
                        print(sample['platform']+' '+mode+': '+item['status'],flush=True)
        except Exception as exc:
            report['results'].append({'check':'server_lifecycle','status':'failed','error':classify(exc).public()})
            save()
    else:
        report['results'] += [{'sample':s['id'],'status':'skipped','reason':'Live checks were not requested'} for s in selected]
    save();print(json.dumps(report['summary']))
    return 1 if report['summary']['failed'] else 2 if report['summary']['blocked'] else 0

if __name__=='__main__':raise SystemExit(main())
