"""Revision identity for support; no repository paths or remotes are exposed."""
import json
import subprocess
import sys
from functools import lru_cache
from app.runtime import resource_root

@lru_cache(maxsize=1)
def build_info():
    root=resource_root()
    try:
        metadata=json.loads((root/'build-info.json').read_text(encoding='utf-8'))
        if metadata.get('revision'):return metadata
    except (OSError,ValueError):
        pass
    if getattr(sys,'frozen',False):
        try:return json.loads((root/'build-info.json').read_text(encoding='utf-8'))
        except (OSError,ValueError):return {'revision':'unknown','dirty':None}
    try:
        def git(*args):return subprocess.check_output(['git','--no-optional-locks','-C',str(root),*args],stderr=subprocess.DEVNULL,text=True,timeout=3).strip()
        return {'revision':git('rev-parse','HEAD'),'dirty':bool(git('status','--porcelain','--untracked-files=normal'))}
    except (OSError,subprocess.SubprocessError):
        return {'revision':'unknown','dirty':None}
