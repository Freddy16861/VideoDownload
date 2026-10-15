import sys,json,tempfile,subprocess,asyncio
from pathlib import Path
from types import SimpleNamespace
sys.stdout.reconfigure(encoding='utf-8')
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'.backend-tools/python'),str(ROOT/'Douyin_TikTok_Download_API/src')]
from app.services.safe_http import safe_get
from dtk.signing.native.signer import NativeSigner
from dtk.signing.base import RequestSpec,StaticFingerprint,SigningSession
from dtk.core.types import Platform
from dtk.platforms.douyin.params import content_detail_params,profile_for
with tempfile.TemporaryDirectory(prefix='orbit-guest-') as td:
 path=Path(td)/'guest.json'
 proc=subprocess.run(['node','tests/browser_probe.cjs','https://www.douyin.com/',str(path)],capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=55)
 if proc.returncode or not path.exists():print('guest bootstrap failed:',proc.stderr[-500:]);sys.exit(1)
 d=json.loads(path.read_text());fp=StaticFingerprint(**d['fingerprint']);cookies={c['name']:c['value'] for c in d['cookies']}
 print('anonymous cookie names:',list(cookies))
 source=SimpleNamespace(user_agent=fp.user_agent,platform=fp.browser_platform,screen=f'{fp.screen_width}x{fp.screen_height}',language='en-US',timezone='UTC')
 profile=profile_for(source)
 endpoint='https://www.douyin.com/aweme/v1/web/aweme/detail/'
 spec=RequestSpec.get(endpoint,content_detail_params(aweme_id='7604129988555574538',profile=profile))
 signed=asyncio.run(NativeSigner(Platform.DOUYIN).sign(spec,fp,SigningSession(cookies=cookies)))
 headers={'User-Agent':fp.user_agent,'Referer':'https://www.douyin.com/','Cookie':'; '.join(k+'='+v for k,v in cookies.items()),**signed.headers}
 r=safe_get(signed.signed_url(endpoint),headers=headers,timeout=15)
 print('signed response',r.status_code,len(r.content))
 if r.headers.get('Content-Type','').startswith('application/json'):
  payload=r.json();item=payload.get('aweme_detail') or {};print('detail',payload.get('status_code'),item.get('aweme_id'),bool(item.get('video')),bool(item.get('images')))
  if item:Path('validation_pages/dy-native-item.json').write_text(json.dumps(item,ensure_ascii=False),encoding='utf-8')
 else:print('response message:',r.text[:140])
