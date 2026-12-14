"""Real local HTTP server -> job -> worker -> file -> ffprobe acceptance."""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8',errors='replace')
with socket.socket() as s:
    s.bind(('127.0.0.1',0));port=s.getsockname()[1]
base=f'http://127.0.0.1:{port}'
artifacts=ROOT/'validation_http';artifacts.mkdir(exist_ok=True)
records=[];job_ids=[]
def request(path,body=None,method=None,headers=None):
    data=json.dumps(body).encode() if body is not None else None
    hdr={'Content-Type':'application/json'} if data else {}
    hdr.update(headers or {})
    req=urllib.request.Request(base+path,data=data,headers=hdr,method=method)
    return urllib.request.urlopen(req,timeout=30)
def api(path,body=None,method=None):
    with request(path,body,method) as response:return json.loads(response.read())

log=(artifacts/'server.log').open('wb')
proc=subprocess.Popen([sys.executable,'-m','uvicorn','app.main:app','--host','127.0.0.1','--port',str(port)],cwd=str(ROOT),stdout=log,stderr=log)
try:
    for _ in range(60):
        try:
            health=api('/api/health');break
        except Exception:time.sleep(0.2)
    else:raise RuntimeError('test server did not start')
    records.append({'check':'health','passed':health['status']=='ok'})
    with request('/') as response:
        records.append({'check':'frontend_served','passed':response.status==200 and b'Fred' in response.read()})
    urls={
        'youtube':'https://www.youtube.com/watch?v=jNQXAC9IVRw',
        'instagram':'https://www.instagram.com/p/Dc1MHf5R5Tq/',
        'twitter':'https://twitter.com/captainamerica/status/719944021058060289',
        'bilibili':'https://www.bilibili.com/video/BV117411r7R1',
    }
    for platform,url in urls.items():
        parsed=api('/api/parse',{'url':url})
        if parsed['status']!='ok':raise RuntimeError(platform+': '+parsed.get('error','parse failed'))
        quality=next((f['quality'] for f in parsed['formats'] if not f['is_audio_only'] and f.get('quality')),'1080')
        if platform=='bilibili':quality='360'
        job=api('/api/jobs',{'url':url,'title':parsed['title'][:200],'quality':quality})
        job_ids.append(job['id'])
        phases=set()
        for _ in range(600):
            job=api('/api/jobs/'+job['id'])
            phases.add(job.get('progress',{}).get('phase',job['status']))
            if job['status'] in ('ready','error','cancelled'):break
            time.sleep(0.5)
        if job['status']!='ready':raise RuntimeError(platform+': '+str(job))
        with request(job['download_url'],headers={'Range':'bytes=0-4095'}) as response:
            partial=response.read();assert response.status==206 and len(partial)==4096
        path=artifacts/(platform+'.mp4')
        with request(job['download_url']) as response:path.write_bytes(response.read())
        assert path.stat().st_size==job['bytes']
        probe=json.loads(subprocess.run(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(path)],capture_output=True,text=True,check=True).stdout)
        assert any(s['codec_type']=='video' for s in probe['streams'])
        records.append({'check':platform+'_full_http_download','passed':True,'bytes':job['bytes'],'phases':sorted(phases),
                        'tracks':[{k:s.get(k) for k in ('codec_type','codec_name','width','height')} for s in probe['streams']]})
        print(json.dumps(records[-1],ensure_ascii=False),flush=True)
    # Cancel a slow real transfer and verify its owned worker terminates.
    job=api('/api/jobs',{'url':'https://www.bilibili.com/video/BV117411r7R1','title':'cancel-test','quality':'1080'})
    job_ids.append(job['id']);time.sleep(0.4)
    cancelled=api('/api/jobs/'+job['id'],method='DELETE')
    assert cancelled['status']=='cancelled'
    for _ in range(50):
        if api('/api/health')['active']['workers']==0:break
        time.sleep(0.1)
    assert api('/api/health')['active']['workers']==0
    records.append({'check':'real_job_cancel','passed':True})
finally:
    for job_id in job_ids:
        try:api('/api/jobs/'+job_id,method='DELETE')
        except Exception:pass
    proc.terminate();proc.wait(timeout=15);log.close()
    (ROOT/'docs'/'reports'/'ACCEPTANCE_HTTP.json').write_text(json.dumps(records,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(records,ensure_ascii=False,indent=2))
