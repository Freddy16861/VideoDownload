"""Paths and subprocess entry points shared by source and frozen builds."""
import os
import sys
from pathlib import Path


def is_frozen():
    return bool(getattr(sys, "frozen", False))


def resource_root():
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))


def data_root():
    override = os.environ.get("FREDDEAZY_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    if is_frozen() or os.environ.get("FREDDEAZY_MODE") == "desktop":
        local = os.environ.get("LOCALAPPDATA")
        base = Path(local) if local else Path.home() / "AppData" / "Local"
        return base / "Freddeazy"
    return resource_root()


def configure_tools():
    bundled = resource_root() / "bin"
    if bundled.is_dir():
        os.environ["PATH"] = str(bundled) + os.pathsep + os.environ.get("PATH", "")


def worker_command():
    if is_frozen():
        return [sys.executable, "--worker"]
    return [sys.executable, "-m", "app.services.worker"]
