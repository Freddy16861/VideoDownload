"""Backward-compatible local entry point; all modes use app.launcher."""
from app.launcher import main


if __name__ == "__main__":
    raise SystemExit(main())
