"""Run by a transient systemd user service; never edits the running release."""
import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request
from pathlib import Path

ROOT = Path.home() / 'freddeazy'
UNIT = 'freddeazy.service'


def run(*args, **kwargs):
    return subprocess.run([str(arg) for arg in args], check=True, **kwargs)


def atomic(path, value):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, indent=2)+'\n', encoding='utf-8')
    temporary.replace(path)


def link(name, target):
    temporary = ROOT/(name+'.new')
    temporary.unlink(missing_ok=True)
    temporary.symlink_to(target, target_is_directory=True)
    temporary.replace(ROOT/name)


def release_path(name):
    path = ROOT/name
    if not path.is_symlink():
        return None
    resolved = path.resolve(strict=True)
    if resolved.parent != (ROOT/'releases').resolve() or not re.fullmatch('[a-f0-9]{40}', resolved.name):
        raise RuntimeError('Release pointer is outside the project')
    return resolved


def config():
    value = json.loads((ROOT/'config.json').read_text(encoding='utf-8'))
    if not re.fullmatch(r'[A-Za-z0-9._/-]+', value['branch']) or value['branch'].startswith('-') or '..' in value['branch']:
        raise RuntimeError('Invalid deployment branch')
    if not value['url'].startswith('https://') or not re.fullmatch(r'https://[a-z0-9.-]+/?',value['url']):
        raise RuntimeError('Configure a real HTTPS site URL')
    return value


def service(*args, **kwargs):
    """Only the project's fixed unit may be controlled with sudo."""
    scope = config().get('serviceScope', 'user') if (ROOT/'config.json').exists() else 'user'
    if scope not in ('user', 'system'):
        raise RuntimeError('Invalid service scope')
    prefix = ('sudo', '-n', 'systemctl') if scope == 'system' else ('systemctl', '--user')
    return run(*prefix, *args, UNIT, **kwargs)


def environment():
    values = {}
    for line in (ROOT/'shared/server.env').read_text(encoding='utf-8').splitlines():
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        key, value = line.split('=', 1)
        words = shlex.split(value, comments=True)
        if len(words) != 1:
            raise RuntimeError('Invalid server.env entry')
        values[key.strip()] = words[0]
    return values


def request(url, key=None):
    req=urllib.request.Request(url, headers={'X-API-Key':key} if key else {})
    with urllib.request.urlopen(req, timeout=10) as response:
        return json.load(response)


def deployment():
    env=environment()
    return request('http://127.0.0.1:8625/api/internal/deployment', env['ORBIT_API_KEY'])


def health(expected, url):
    last_error=None
    for _ in range(30):
        try:
            for endpoint in ('http://127.0.0.1:8625/api/health', url.rstrip('/')+'/api/health'):
                data=request(endpoint)
                if data.get('status')!='ok' or data.get('build',{}).get('revision') != expected or data.get('mode')!='public':
                    raise RuntimeError('Unexpected health status, revision or access mode')
            return
        except Exception as exc:
            last_error=exc
            time.sleep(1)
    raise RuntimeError('Health check failed') from last_error


def verify_service():
    result=service('show','--property=ExecStart','--value',capture_output=True,text=True)
    if str(ROOT/'current/.venv/bin/python') not in result.stdout:
        raise RuntimeError('Service identity does not match this project')


def prepare(cfg):
    repo=ROOT/'repo'
    dirty=run('git','-C',repo,'status','--porcelain','--untracked-files=normal',capture_output=True,text=True).stdout
    if dirty.strip():
        raise RuntimeError('Deployment repository has local changes; refusing to overwrite')
    run('git','-C',repo,'fetch','--prune','origin',cfg['branch'])
    sha=run('git','-C',repo,'rev-parse','FETCH_HEAD^{commit}',capture_output=True,text=True).stdout.strip()
    if not re.fullmatch('[a-f0-9]{40}',sha):
        raise RuntimeError('Invalid remote revision')
    target=ROOT/'releases'/sha
    if (target/'.ready').is_file():
        return target
    # A failed preparation remains inspectable and does not affect current.
    if target.exists():
        raise RuntimeError('Incomplete release exists; inspect it before retrying: '+sha)
    target.mkdir()
    archive=ROOT/'release.tar'
    try:
        with archive.open('wb') as output:
            run('git','-C',repo,'archive','--format=tar',sha,stdout=output)
        with tarfile.open(archive) as package:
            package.extractall(target, filter='data')
    finally:
        archive.unlink(missing_ok=True)
    run(sys.executable,'-m','venv',target/'.venv')
    python=target/'.venv/bin/python'
    run(python,'-m','pip','install','--disable-pip-version-check','-r',target/'requirements.txt',timeout=900)
    env={**os.environ, **environment(), 'FREDDEAZY_DATA_DIR':str(ROOT/'shared/data'),
         'PLAYWRIGHT_BROWSERS_PATH':str(target/'.browsers')}
    run(python,'-m','playwright','install','chromium',env=env,timeout=600)
    run('node','-e','if(Number(process.versions.node.split(".")[0])<22)process.exit(1)')
    run(python,'-m','app.launcher','--mode','server','--diagnostics',cwd=target,env=env,timeout=30)
    run(python,'-c','from app.main import app; from playwright.sync_api import sync_playwright; p=sync_playwright().start(); b=p.chromium.launch(headless=True); b.close(); p.stop()',cwd=target,env=env,timeout=60)
    atomic(target/'build-info.json',{'revision':sha,'dirty':False})
    (target/'.ready').touch()
    return target


def recover():
    """ExecStopPost handles termination after switching; user data is untouched."""
    journal=ROOT/'transaction.json'
    if not journal.exists():
        return
    state=json.loads(journal.read_text(encoding='utf-8'))
    old=Path(state['old']) if state.get('old') else None
    if old:
        if old.parent != ROOT/'releases' or not re.fullmatch('[a-f0-9]{40}',old.name):
            raise RuntimeError('Invalid recovery target')
        link('current',old)
        service('restart')
        health(old.name,config()['url'])
    else:
        service('stop')
        (ROOT/'current').unlink(missing_ok=True)
    journal.unlink()
    (ROOT/'shared/data/.maintenance').unlink(missing_ok=True)


def activate(target, cfg):
    old=release_path('current')
    if old==target:
        health(target.name,cfg['url'])
        return
    verify_service()
    maintenance=ROOT/'shared/data/.maintenance'
    maintenance.touch()
    try:
        if old and deployment()['busy']:
            raise RuntimeError('Downloads, parsing or file transfers are active; try again later')
        atomic(ROOT/'transaction.json',{'old':str(old) if old else None,'new':str(target)})
        service('stop')
        link('current',target)
        service('start')
        health(target.name,cfg['url'])
        if old:link('previous',old)
        (ROOT/'transaction.json').unlink()
    except BaseException:
        recover()
        raise
    finally:
        # If recovery failed, leave maintenance enabled until administrator repair.
        if not (ROOT/'transaction.json').exists():maintenance.unlink(missing_ok=True)


def control(action):
    verify_service()
    current=release_path('current')
    if current is None:
        raise RuntimeError('No deployed release; perform the first update')
    if action=='start':
        service('start')
        health(current.name,config()['url'])
    else:
        active=service('show','--property=ActiveState','--value',capture_output=True,text=True).stdout.strip()
        if active=='inactive':return
        maintenance=ROOT/'shared/data/.maintenance'
        maintenance.touch()
        try:
            if deployment()['busy']:raise RuntimeError('Active downloads or transfers; stop refused')
            service('stop')
        finally:maintenance.unlink(missing_ok=True)


def prune_releases():
    """Retain current/previous plus the newest third release, within this root."""
    folder=(ROOT/'releases').resolve()
    keep={path for name in ('current','previous') if (path:=release_path(name)) is not None}
    candidates=sorted((p for p in folder.iterdir() if not p.is_symlink() and p.is_dir()
                       and re.fullmatch('[a-f0-9]{40}',p.name)),key=lambda p:p.stat().st_mtime,reverse=True)
    for candidate in candidates:
        if len(keep)<3:keep.add(candidate)
    for candidate in candidates:
        if candidate not in keep:
            # Resolved absolute containment is checked before recursive deletion.
            if candidate.resolve().parent != folder:raise RuntimeError('Unsafe release cleanup target')
            shutil.rmtree(candidate)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=('update','rollback','check','recover','start','stop'))
    parser.add_argument('run_id',nargs='?',default='manual')
    args=parser.parse_args()
    ROOT.mkdir(exist_ok=True)
    if args.action=='check':
        print(json.dumps({'current':str(release_path('current')),'previous':str(release_path('previous')),'deployment':deployment()}));return
    # Linux flock is deliberately acquired before opening any mutable deployment state.
    import fcntl
    with (ROOT/'update.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if args.action in ('start','stop'):
            control(args.action);return
        if args.action=='recover':
            recover();return
        if not re.fullmatch('[a-f0-9]{32}',args.run_id):
            raise RuntimeError('A unique run ID is required')
        (ROOT/'logs').mkdir(exist_ok=True)
        # Keep the latest 20 bounded update logs; never prune releases automatically.
        for path in sorted((ROOT/'logs').glob('*.log'),key=lambda p:p.stat().st_mtime,reverse=True)[19:]:path.unlink()
        with (ROOT/'logs'/(args.run_id+'.log')).open('w',encoding='utf-8',buffering=1) as log:
            os.dup2(log.fileno(),1);os.dup2(log.fileno(),2)
            atomic(ROOT/'status.json',{'runId':args.run_id,'state':'running'})
            try:
                recover()
                cfg=config()
                if shutil.disk_usage(ROOT).free < 20_000_000_000:
                    raise RuntimeError('Less than 20 GB free; release preparation refused')
                target=prepare(cfg) if args.action=='update' else release_path('previous')
                if target is None:raise RuntimeError('No previous release')
                if cfg.get('serviceScope') == 'system' and 'LISTEN_FDS' not in (target/'app/launcher.py').read_text():
                    raise RuntimeError('This release predates VPN socket activation; use the documented infrastructure rollback')
                # Future clicks use the updater shipped with this successful release.
                source=target/'deploy/oracle/updater.py'
                compile(source.read_text(encoding='utf-8'),str(source),'exec')
                staged=ROOT/'bin/updater.new'
                shutil.copyfile(source,staged)
                activate(target,cfg)
                staged.replace(ROOT/'bin/updater.py')
                try:prune_releases()
                except OSError:print('Release cleanup deferred; inspect disk usage',flush=True)
                atomic(ROOT/'status.json',{'runId':args.run_id,'state':'success','commit':target.name})
                print('Deployment ready: '+target.name,flush=True)
            except Exception as exc:
                atomic(ROOT/'status.json',{'runId':args.run_id,'state':'error','message':type(exc).__name__+': '+str(exc)})
                print('Deployment failed: '+str(exc),flush=True)
                raise


if __name__=='__main__':main()
