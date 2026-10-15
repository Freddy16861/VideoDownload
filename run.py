import sys
import os
import socket
import subprocess
import webbrowser
import threading
import time

# Force safe stdout on Windows
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

import uvicorn

def is_port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) == 0

def get_available_port(default_port: int = 8000) -> int:
    if not is_port_in_use(default_port):
        return default_port

    print(f"[*] 端口 {default_port} 已被占用，正在自动寻找可用端口...")
    for port in range(default_port + 1, default_port + 30):
        if not is_port_in_use(port):
            print(f"[*] 自动切换至空闲端口: {port}")
            return port
    return default_port

def open_browser(port: int):
    time.sleep(1.2)
    url = f"http://127.0.0.1:{port}"
    try:
        if sys.platform == "win32":
            os.system(f'start "" "{url}"')
        else:
            webbrowser.open(url)
    except Exception:
        pass

def main():
    port = get_available_port(8000)

    print("=" * 60)
    print(" [Freddeazy] Video Downloader Starting...")
    print(" [Verified samples] YouTube | Bilibili | X | Instagram | Douyin | Kuaishou | Xiaohongshu")
    print(" [Xiaohongshu] One public video verified; albums and LivePhoto pending")
    print(f" [Web URL]   http://127.0.0.1:{port}")
    print("=" * 60)

    # Launch browser in background thread
    threading.Thread(target=open_browser, args=(port,), daemon=True).start()

    # Start FastAPI server
    uvicorn.run("app.main:app", host="127.0.0.1", port=port, reload=False, log_level="info")

if __name__ == "__main__":
    main()
