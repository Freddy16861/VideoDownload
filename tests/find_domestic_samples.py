import json,urllib.request
from pathlib import Path
u='https://raw.githubusercontent.com/ucmao/media-parser/main/tests/live_parser_samples.json'
d=json.load(urllib.request.urlopen(u,timeout=15))
items=[x for x in d['cases'] if x.get('platform') in ('快手','抖音','小红书')]
Path('validation_pages/public-domestic-samples.json').write_text(json.dumps(items,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps([{'platform':x.get('platform'),'url':x.get('url'),'note':x.get('note')} for x in items],ensure_ascii=False)[:6500])
