import sys,json,concurrent.futures
from pathlib import Path
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.services.safe_http import safe_get
from app.config import DEFAULT_UA
items=json.loads(Path('validation_pages/public-domestic-samples.json').read_text(encoding='utf-8'))
items=[x for x in items if x['platform'] in ('快手','小红书')]
def one(entry):
 i,x=entry;o={'platform':x['platform'],'url':x['url']}
 try:
  r=safe_get(x['url'],headers={'User-Agent':DEFAULT_UA},timeout=10)
  o.update(status=r.status_code,final_url=r.url,bytes=len(r.content))
  Path(f'validation_pages/sample-{i}.html').write_text(r.text,encoding='utf-8')
 except Exception as e:o['error']=str(e)[:250]
 return o
with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:out=list(ex.map(one,enumerate(items)))
Path('validation_pages/sample-responses.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(out,ensure_ascii=False,indent=2))
