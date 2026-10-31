"""Bounded, redacted local runtime logs (one service process per data folder)."""
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import re
import sys
import threading

_lock = threading.RLock()
_handler = None


def redact(value):
    text = str(value)
    text = re.sub(r'https?://[^\s<>\"\']+', '[URL removed]', text, flags=re.I)
    text = re.sub(r'\?[^\s\"\']+', '?[query removed]', text)
    text = re.sub(r'(?im)^.*(?:authorization|cookie|password|passwd|token|secret|api[_-]?key|credential|signature|bearer|--username).*$','[credential line removed]', text)
    text = re.sub(re.escape(str(Path.home())), '[home]', text, flags=re.I)
    return text[:16000]


class SafeFormatter(logging.Formatter):
    def format(self, record):
        # Scrub the final text, including exception chains, without mutating
        # the record seen by other handlers. Never capture frame locals.
        return redact(super().format(record))


def configure_logging(folder):
    """Idempotent setup. A logging permission error must not stop the service."""
    global _handler
    with _lock:
        if _handler is None:
            try:
                folder = Path(folder)
                folder.mkdir(parents=True, exist_ok=True)
                _handler = RotatingFileHandler(folder / 'runtime.log', maxBytes=5 * 1024 * 1024,
                                               backupCount=3, encoding='utf-8', delay=True)
                _handler.setLevel(logging.INFO)
                _handler.setFormatter(SafeFormatter('%(asctime)s %(levelname)s %(name)s %(message)s'))
            except OSError:
                print('Runtime log unavailable; check data directory permissions.', file=sys.stderr)
                return None
        root = logging.getLogger()
        if _handler not in root.handlers:
            root.addHandler(_handler)
        if root.level > logging.INFO:
            root.setLevel(logging.INFO)
        # Uvicorn may configure its handlers after the application was imported.
        # Call again at service startup to restore these file attachments.
        for name in ('uvicorn', 'uvicorn.error', 'uvicorn.access'):
            logger = logging.getLogger(name)
            if _handler not in logger.handlers:
                logger.addHandler(_handler)
            logger.setLevel(logging.INFO)
            logger.propagate = False
        return _handler
