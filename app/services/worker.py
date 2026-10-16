"""An owned, deadline-limited download process. stdout is a result protocol."""
import json
import sys
from app.services.download_manager import _sync_download
from app.services.errors import classify

def main():
    if hasattr(sys.stdout,'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8',errors='replace')
        sys.stderr.reconfigure(encoding='utf-8',errors='replace')
    try:
        payload = json.loads(sys.stdin.buffer.read(65536))
        path = _sync_download(**payload)
        print(json.dumps({'path':path}), flush=True)
    except Exception as exc:
        print(json.dumps({'error': classify(exc).public()}), flush=True)
        raise SystemExit(1)


if __name__ == '__main__':
    main()
