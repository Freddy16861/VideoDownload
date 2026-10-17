"""A worker requests storage before media transfer; the owning parent admits it."""
import json
import os
import time
import uuid
from pathlib import Path
from app.services.errors import DownloadFailure


def requirement(caps, maximum, audio=False, muted=False):
    values=[min(maximum,max(1,int(value))) for value in caps]
    total=sum(values)
    if audio:return total+maximum
    if muted or len(values)>1:return total+min(maximum,total+min(maximum,1024*1024))
    return total


def atomic_json(path,value):
    temporary=path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value),encoding='utf-8')
    # A polling reader or antivirus may briefly deny replacement on Windows.
    # Keep this bounded so the owner can still enforce the total task deadline.
    for attempt in range(50):
        try:
            os.replace(temporary,path)
            return
        except PermissionError:
            if attempt==49:raise
            time.sleep(.02)


class WorkerLease:
    def __init__(self,folder,prefix,budget,report,maximum,audio=False,muted=False,enabled=False):
        self.folder,self.prefix,self.budget,self.report=Path(folder),prefix,budget,report
        self.maximum,self.audio,self.muted,self.enabled=maximum,audio,muted,enabled
        self.caps={};self.current=None;self.remux=False

    def select(self,selected):
        self.remux=not self.audio and selected.get('ext')!='mp4'
        nodes=selected.get('requested_formats') or [selected]
        self.caps={str(node.get('format_id') or index):node.get('filesize') or self.maximum for index,node in enumerate(nodes)}
        self.claim('extracting')

    def progress(self,data):
        key=str((data.get('info_dict') or {}).get('format_id'))
        if key not in self.caps and len(self.caps)==1:key=next(iter(self.caps))
        if key in self.caps:
            total=data.get('total_bytes')
            done=data.get('downloaded_bytes') or 0
            self.caps[key]=max(done,total or self.caps[key])
            self.claim('downloading')

    def claim(self,resume):
        if not self.enabled or not self.caps:return
        amount=requirement(self.caps.values(),self.maximum,self.audio,self.muted or self.remux)
        if amount==self.current:return
        request_id=uuid.uuid4().hex
        request=self.folder/(self.prefix+'.storage-request.json')
        grant=self.folder/(self.prefix+'.storage-grant.json')
        atomic_json(request,{'id':request_id,'bytes':amount})
        self.report('waiting_resources')
        while True:
            self.budget.check()
            try:
                if json.loads(grant.read_text(encoding='utf-8')).get('id')==request_id:break
            except (OSError,ValueError):pass
            time.sleep(.1)
        self.current=amount
        self.report(resume)
