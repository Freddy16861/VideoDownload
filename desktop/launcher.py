"""Portable entry point; download workers reuse this executable."""
import multiprocessing
import sys

from app.runtime import configure_tools


def main():
    multiprocessing.freeze_support()
    configure_tools()
    if "--worker" in sys.argv[1:]:
        from app.services.worker import main as worker_main
        return worker_main()
    from app.launcher import main as launch
    return launch(default_mode="desktop")


if __name__ == "__main__":
    raise SystemExit(main())
