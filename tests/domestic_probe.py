import sys,json,time,concurrent.futures
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.services.safe_http import safe_get,public_addresses
from app.config import DEFAULT_UA
urls=[
'https://www.kuaishou.com/short-video/3xmfsym3xtk53ek',
'https://www.kuaishou.com/',
'https://v.kuaishou.com/',
'https://www.chenzhongtech.com/',
'http://xhslink.com/o/2oxCz0RTXcA',
'http://xhslink.com/o/8t08X6dROt5',
'http://xhslink.com/o/5EY4JTCKXTr',
'https://www.iesdouyin.com/share/video/7604129988555574538/',
'https://www.douyin.com/video/7604129988555574538',
]
folder=Path(__file__).resolve().parents[1]/'validation_pages';folder.mkdir(exist_ok=True)
def probe(entry):
 i,url=entry;t=time.monotonic();out={'url':url}
 try:
  host,port,ips=public_addresses(url);out['addresses']=ips
  r=safe_get(url,headers={'User-Agent':DEFAULT_UA},timeout=12)
  out.update(status=r.status_code,final_url=r.url,bytes=len(r.content),content_type=r.headers.get('Content-Type'),cookies=list(r.cookies.keys()))
  (folder/f'domestic-probe-{i}.html').write_text(r.text,encoding='utf-8')
 except Exception as e:out['error']=str(e)[:350]
 out['elapsed']=round(time.monotonic()-t,2);return out
with concurrent.futures.ThreadPoolExecutor(max_workers=5) as ex:
 results=list(ex.map(probe,enumerate(urls)))
Path('docs/reports/DOMESTIC_DIAGNOSIS.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(results,ensure_ascii=False,indent=2))
