"""Run regressions with data/logs separate from an open local application."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    with tempfile.TemporaryDirectory(prefix='freddeazy-tests-') as folder:
        env={**os.environ,'FREDDEAZY_DATA_DIR':folder,'FREDDEAZY_NO_ERROR_DIALOG':'1',
             'FREDDEAZY_MODE':'local','ORBIT_API_KEY':'','FREDDEAZY_PUBLIC':'0'}
        args=sys.argv[1:] or ['discover','-s','tests','-p','test_*.py','-q']
        return subprocess.run([sys.executable,'-m','unittest',*args],
                              cwd=Path(__file__).resolve().parents[1],env=env).returncode


if __name__=='__main__':raise SystemExit(main())
