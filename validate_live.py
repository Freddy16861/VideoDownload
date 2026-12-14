"""Public platform acceptance: no startup updater or browser-cookie extraction."""
import asyncio
import json
import time
import sys
from pathlib import Path
from app.extractors.router import route_and_parse
from app.services.download_manager import prepare_download, _probe
if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8',errors='replace')

CASES = {
    'youtube':'https://www.youtube.com/watch?v=jNQXAC9IVRw',
    'bilibili':'https://www.bilibili.com/video/BV117411r7R1',
    'instagram':'https://www.instagram.com/p/Dc1MHf5R5Tq/',
    'twitter':'https://twitter.com/captainamerica/status/719944021058060289',
    'douyin':'https://www.douyin.com/video/7660097831113428275',
    'xiaohongshu':'http://xhslink.com/o/6oKW7wkJf09',
    'kuaishou':'https://www.kuaishou.com/short-video/3xmfsym3xtk53ek',
}
async def run():
    records = []
    for key,url in CASES.items():
        start=time.monotonic()
        entry={'platform':key,'url':url}
        try:
            result=await asyncio.wait_for(route_and_parse(url),timeout=90)
            entry.update(status=result.status,title=result.title,video_options=sum(not f.is_audio_only for f in result.formats),gallery=len(result.gallery))
            if result.status!='ok':
                entry['error']=result.error
            elif key in ('youtube','bilibili','instagram'):
                quality=next((f.quality for f in reversed(result.formats) if not f.is_audio_only and f.quality), '1080')
                path=await asyncio.wait_for(prepare_download(url,result.title,quality=quality,platform=key),timeout=180)
                _probe(path)
                entry.update(download_verified=True,bytes=Path(path).stat().st_size,file=Path(path).name)
            else:
                entry['download_verified']=False
        except Exception as exc:
            entry.update(status='error',error=str(exc)[:500])
        entry['elapsed_seconds']=round(time.monotonic()-start,2)
        records.append(entry)
        Path('docs/reports/LIVE_VALIDATION.json').write_text(json.dumps(records,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(entry,ensure_ascii=False),flush=True)
asyncio.run(run())
