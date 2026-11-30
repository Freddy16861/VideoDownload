"""Bounded local error reports; never uploads or collects request bodies/locals."""
import json
import os
import platform
import re
import subprocess
import sys
import threading
import time
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path
from app.runtime import data_root

MAX_REPORTS = 100
MAX_AGE_DAYS = 30
_lock = threading.RLock()
SESSION_START = time.time()
_session_reports = set()


def reports_dir():
    return data_root() / 'error_reports'


def scrub(value):
    text = str(value)[:16000]
    text = re.sub(r'https?://[^\s<>\"\']+', '[URL removed]', text, flags=re.I)
    text = re.sub(r'(?im)(?:cookie|authorization|proxy-authorization|x-api-key|password|token|secret|signature|credential)[\s\"\']*[:=].*', '[credential removed]', text)
    # Exception messages may contain whole command lines; omit credential-bearing lines.
    text = re.sub(r'(?im)^.*(?:--cookies|--password|--username|bearer ).*$', '[credential removed]', text)
    for root in (str(Path.home()), str(data_root()), os.environ.get('USERPROFILE', '')):
        if root:
            text = re.sub(re.escape(root), '[local path]', text, flags=re.I)
    return text


def _prune(folder):
    files = []
    for path in folder.glob('error-*.json'):
        try:
            if not path.is_symlink(): files.append((path.stat().st_mtime, path))
        except OSError:
            continue
    files.sort(key=lambda item: item[0], reverse=True)
    now = datetime.now(timezone.utc).timestamp()
    for i, (mtime, path) in enumerate(files):
        if i >= MAX_REPORTS - 1 or now - mtime > MAX_AGE_DAYS * 86400:
            try:
                path.unlink()
                _session_reports.discard(path.stem[6:])
            except OSError:
                pass


def record_error(error, *, phase='unknown', context=None):
    """Return an existing/new id; reporting failure must not replace the real error."""
    existing = getattr(error, 'report_id', None)
    if existing and report_path(existing):
        with _lock:
            _session_reports.add(existing)
        return existing
    try:
        from app.version import build_info
        identifier = uuid.uuid4().hex
        frames = []
        chain, seen = error, set()
        while isinstance(chain, BaseException) and id(chain) not in seen and len(frames) < 8:
            seen.add(id(chain))
            frames.append({'type': type(chain).__name__, 'message': scrub(chain),
                           'frames': [{'file': Path(f.filename).name, 'function': f.name, 'line': f.lineno}
                                      for f in traceback.extract_tb(chain.__traceback__)[-30:]]})
            chain = chain.__cause__ or chain.__context__
        safe_context = {k: scrub(v)[:300] for k, v in (context or {}).items()
                        if k in {'task_id', 'platform', 'mode', 'quality', 'code', 'worker_id'}}
        report = {'report_id': identifier, 'time_utc': datetime.now(timezone.utc).isoformat(),
                  'build': build_info(), 'system': {'os': platform.system(), 'release': platform.release(),
                  'machine': platform.machine(), 'python': platform.python_version()},
                  'runtime_mode': os.environ.get('FREDDEAZY_MODE', 'local'),
                  'phase': scrub(phase)[:80], 'context': safe_context, 'exceptions': frames,
                  'note': 'Local diagnostic report. No cookies, request bodies, media or local variables collected.'}
        import logging
        logging.getLogger(__name__).warning('Failure report=%s phase=%s type=%s', identifier, scrub(phase), type(error).__name__)
        folder = reports_dir()
        with _lock:
            folder.mkdir(parents=True, exist_ok=True)
            _prune(folder)
            temporary = folder / ('error-' + identifier + '.tmp')
            with temporary.open('x', encoding='utf-8') as handle:
                json.dump(report, handle, ensure_ascii=False, indent=2)
            temporary.replace(folder / ('error-' + identifier + '.json'))
            _session_reports.add(identifier)
        try:
            error.report_id = identifier
        except (AttributeError, TypeError):
            pass
        return identifier
    except Exception:
        try:
            temporary.unlink(missing_ok=True)
        except (OSError, UnboundLocalError):
            pass
        return None


def record_failure(error, phase='downloading', context=None):
    from app.services.errors import classify
    failure = classify(error, phase)
    if failure.code != 'cancelled':
        failure.report_id = record_error(error, phase=failure.phase, context={'code': failure.code, **(context or {})})
    return failure


def report_path(identifier):
    if not re.fullmatch(r'[0-9a-f]{32}', str(identifier)):
        return None
    path = reports_dir() / ('error-' + identifier + '.json')
    try:
        if path.is_symlink() or path.parent.is_symlink() or path.resolve().parent != reports_dir().resolve():
            return None
        return path if path.is_file() else None
    except OSError:
        return None


def reveal_report(identifier):
    path = report_path(identifier)
    if path is None:
        raise FileNotFoundError('错误报告不存在或已清理')
    if os.environ.get('FREDDEAZY_MODE') == 'server':
        raise PermissionError('服务器模式请下载报告文件')
    if sys.platform == 'win32':
        subprocess.Popen(['explorer.exe', '/select,' + str(path)], creationflags=subprocess.CREATE_NO_WINDOW)
    elif sys.platform == 'darwin':
        subprocess.Popen(['open', '-R', str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        subprocess.Popen(['xdg-open', str(path.parent)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def startup_prompt(identifier):
    if not identifier:
        print('无法写入错误报告，请检查数据目录权限。', file=sys.stderr)
        return
    path = report_path(identifier)
    print('错误报告：' + str(path), file=sys.stderr, flush=True)
    if sys.platform == 'win32' and os.environ.get('FREDDEAZY_MODE') != 'server' and os.environ.get('FREDDEAZY_NO_ERROR_DIALOG') != '1':
        try:
            import ctypes
            if ctypes.windll.user32.MessageBoxW(None, '启动失败，错误报告已保存。是否打开报告所在文件夹？\n' + str(path), 'Freddeazy 错误报告', 0x24) == 6:
                reveal_report(identifier)
        except Exception:
            pass


def install_hooks():
    previous = sys.excepthook
    def uncaught(kind, value, tb):
        record_error(value, phase='uncaught')
        previous(kind, value, tb)
    sys.excepthook = uncaught
    old_thread = threading.excepthook
    def thread_error(args):
        record_error(args.exc_value, phase='thread')
        old_thread(args)
    threading.excepthook = thread_error
