import asyncio
import importlib
import json
import logging
import subprocess
import sys
import threading
import time
import urllib.request
from typing import Dict, Any

logger = logging.getLogger("freddeazy.updater")

_cached_info = {
    "current_version": "",
    "latest_version": "",
    "last_checked": 0,
    "updating": False,
    "last_update_status": "idle"
}

def get_current_ytdlp_version() -> str:
    try:
        import yt_dlp
        return getattr(yt_dlp.version, "__version__", "unknown")
    except Exception:
        return "not installed"

def check_pypi_latest_version() -> str:
    try:
        url = "https://pypi.org/pypi/yt-dlp/json"
        req = urllib.request.Request(url, headers={"User-Agent": "Freddeazy-Updater/1.0"})
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("info", {}).get("version", "")
    except Exception as e:
        logger.warning(f"Failed to check PyPI for yt-dlp update: {e}")
        return ""

def _normalize_version(v: str):
    parts = []
    for part in (v or "").replace("-", ".").split("."):
        try:
            parts.append(int(part))
        except ValueError:
            parts.append(part)
    return tuple(parts)

def get_engine_status() -> Dict[str, Any]:
    current = get_current_ytdlp_version()
    _cached_info["current_version"] = current
    
    # Refresh PyPI check every 6 hours
    now = time.time()
    if now - _cached_info["last_checked"] > 3600 * 6 or not _cached_info["latest_version"]:
        latest = check_pypi_latest_version()
        if latest:
            _cached_info["latest_version"] = latest
            _cached_info["last_checked"] = now

    norm_current = _normalize_version(_cached_info["current_version"])
    norm_latest = _normalize_version(_cached_info["latest_version"])
    has_update = bool(_cached_info["latest_version"] and norm_latest > norm_current)

    return {
        "engine": "yt-dlp",
        "current_version": _cached_info["current_version"],
        "latest_version": _cached_info["latest_version"] or _cached_info["current_version"],
        "has_update": has_update,
        "auto_update_enabled": False,
        "updating": _cached_info["updating"],
        "last_status": _cached_info["last_update_status"]
    }

def perform_upgrade_sync() -> Dict[str, Any]:
    if getattr(sys, "frozen", False):
        return {"success": False, "message": "桌面版请下载新版完整软件包后更新"}
    if _cached_info["updating"]:
        return {"success": False, "message": "更新正在进行中，请稍候"}
    
    _cached_info["updating"] = True
    old_version = _cached_info["current_version"]
    try:
        print("[Auto-Updater] 正在检查并升级 yt-dlp 核心引擎...")
        cmd = [sys.executable, "-m", "pip", "install", "--upgrade", "--no-cache-dir", "yt-dlp"]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)

        if result.returncode != 0:
            err_msg = (result.stderr or result.stdout or "Pip install exited with non-zero code").strip()
            _cached_info["last_update_status"] = f"error: {err_msg}"
            print(f"[Auto-Updater] 升级失败: {err_msg}")
            return {
                "success": False,
                "old_version": old_version,
                "new_version": old_version,
                "message": f"升级失败: {err_msg}"
            }

        # Try reloading the module in memory
        try:
            import yt_dlp
            importlib.reload(yt_dlp)
            importlib.reload(yt_dlp.version)
        except Exception:
            pass

        new_version = get_current_ytdlp_version()
        _cached_info["current_version"] = new_version
        _cached_info["last_update_status"] = "success"
        print(f"[Auto-Updater] yt-dlp 引擎已成功更新至: {new_version}")
        return {
            "success": True,
            "old_version": old_version,
            "new_version": new_version,
            "message": f"引擎已更新至最新版 {new_version}"
        }
    except Exception as e:
        _cached_info["last_update_status"] = f"error: {e}"
        print(f"[Auto-Updater] 升级失败: {e}")
        return {"success": False, "message": f"升级失败: {e}"}
    finally:
        _cached_info["updating"] = False

def _background_updater_loop():
    """Background worker that runs silent auto-updates on startup and every 24 hours."""
    # Wait 8 seconds after server boots before checking
    time.sleep(8)
    while True:
        try:
            status = get_engine_status()
            if status["has_update"]:
                print(f"[Auto-Updater] 检测到新版核心引擎 ({status['latest_version']})，正在后台自动更新...")
                perform_upgrade_sync()
            else:
                print(f"[Auto-Updater] 核心解析引擎处于最新版本 ({status['current_version']})")
        except Exception as e:
            logger.warning(f"Background updater error: {e}")
        
        # Check once every 24 hours (86400 seconds)
        time.sleep(86400)

def start_background_updater():
    t = threading.Thread(target=_background_updater_loop, daemon=True)
    t.start()
