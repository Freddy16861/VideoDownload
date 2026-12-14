import sys,json,subprocess,socket,time,urllib.request,urllib.parse
from pathlib import Path
sys.stdout.reconfigure(encoding='utf-8')
ROOT=Path(__file__).resolve().parents[1]
with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
base=f'http://127.0.0.1:{port}'
folder=ROOT/'validation_http';folder.mkdir(exist_ok=True)
log=(folder/'domestic-server.log').open('wb')
proc=subprocess.Popen([sys.executable,'-m','uvicorn','app.main:app','--host','127.0.0.1','--port',str(port)],cwd=ROOT,stdout=log,stderr=log)
record={'platform':'kuaishou','scope':'one public image album, not video','url':'https://v.m.chenzhongtech.com/fw/photo/3xbr5pi8hxi4e6s','passed':False}
try:
 for _ in range(40):
  try:urllib.request.urlopen(base+'/api/health',timeout=3).close();break
  except Exception:time.sleep(.2)
 request=urllib.request.Request(base+'/api/parse',data=json.dumps({'url':record['url']}).encode(),headers={'Content-Type':'application/json'})
 result=json.load(urllib.request.urlopen(request,timeout=40))
 assert result['status']=='ok',result.get('error')
 assert len(result['gallery'])==4
 files=[]
 for i,item in enumerate(result['gallery']):
  query=urllib.parse.urlencode({'url':item['url'],'filename':item['filename'],'referer':'https://www.kuaishou.com/'})
  with urllib.request.urlopen(base+'/api/stream?'+query,timeout=30) as response:blob=response.read();assert response.status==200
  path=folder/f'kuaishou-album-{i}.jpg';path.write_bytes(blob)
  probe=json.loads(subprocess.run(['ffprobe','-v','error','-show_streams','-of','json',str(path)],capture_output=True,text=True,check=True).stdout)
  media=probe['streams'][0];assert media['width']>0 and media['height']>0
  files.append({'bytes':len(blob),'width':media['width'],'height':media['height']})
 record.update(passed=True,images=files)
except Exception as e:record['error']=str(e)[:400]
finally:
 proc.terminate();proc.wait(timeout=15);log.close()
 (ROOT/'docs'/'reports'/'ACCEPTANCE_DOMESTIC.json').write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(record,ensure_ascii=False,indent=2))
if not record['passed']:sys.exit(1)
