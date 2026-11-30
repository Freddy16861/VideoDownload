"""Shared startup for local source, server deployments and portable desktop builds."""
import argparse
import json
import os
import shutil
import socket
import sys
import threading
import urllib.request
import webbrowser

from app.runtime import configure_tools, data_root, is_frozen, resource_root


def open_when_ready(url, stop):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for _ in range(100):
        if stop.wait(0.15):
            return
        try:
            with opener.open(url + "/", timeout=0.5) as response:
                if response.status == 200:
                    webbrowser.open(url + "/")
                    return
        except OSError:
            pass


def bind_listener(host, port, fallback=False):
    """Keep ownership of the selected port until Uvicorn takes over."""
    if os.name != 'nt' and os.getenv('LISTEN_PID') == str(os.getpid()):
        if os.getenv('LISTEN_FDS') != '1':
            raise RuntimeError('Expected exactly one systemd listening socket')
        listener = socket.socket(fileno=3)
        if (listener.family != socket.AF_INET or
                listener.getsockname() != (host, port) or
                not listener.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)):
            listener.close()
            raise RuntimeError('Systemd listener identity does not match this service')
        return listener
    ports = range(port, min(port + 30, 65536)) if fallback and port else [port]
    last_error = None
    for candidate in ports:
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if os.name != "nt":
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind((host, candidate))
            listener.listen(128)
            return listener
        except OSError as exc:
            listener.close()
            last_error = exc
    raise last_error


def _main(argv=None, default_mode="local"):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Freddeazy 视频下载工具")
    parser.add_argument("--mode", choices=("local", "server", "desktop"), default=default_mode)
    parser.add_argument("--host", help="服务器监听 IPv4 地址；本机和桌面固定为 127.0.0.1")
    parser.add_argument("--port", type=int, help="0 自动选空闲端口")
    parser.add_argument("--data-dir", help="Cookie 和临时下载目录的上级目录")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--diagnostics", action="store_true")
    args = parser.parse_args(argv)
    os.environ["FREDDEAZY_MODE"] = args.mode
    if args.mode == 'server' and os.getenv('FREDDEAZY_PUBLIC') == '1':
        from app.public_policy import limits
        limits()  # Reject invalid server limits before listening.
    if args.data_dir:
        os.environ["FREDDEAZY_DATA_DIR"] = args.data_dir
    host = args.host or (os.environ.get("HOST", "0.0.0.0") if args.mode == "server" else "127.0.0.1")
    if args.mode != "server" and host != "127.0.0.1":
        parser.error("本机和桌面模式只监听 127.0.0.1；远程使用请选择 server 模式")
    try:
        port = args.port if args.port is not None else (int(os.environ.get("PORT", "8000")) if args.mode == "server" else 0 if args.mode == "desktop" else 8000)
    except ValueError:
        parser.error("PORT 必须是整数")
    if not 0 <= port <= 65535:
        parser.error("端口必须在 0 到 65535 之间")
    from app.diagnostics import install_hooks
    install_hooks()
    from app.runtime_logging import configure_logging
    configure_logging(data_root() / 'logs')
    configure_tools()
    tools = {name: shutil.which(name) for name in ("ffmpeg", "ffprobe", "node")}
    if args.diagnostics:
        print(json.dumps({"mode": args.mode, "frozen": is_frozen(), "resources": str(resource_root()),
                          "data": str(data_root()), "host": host, "port": port, "tools": tools}, ensure_ascii=False))
        return 0
    if args.mode == "server" and not os.environ.get("ORBIT_API_KEY", "").strip():
        parser.error("服务器模式需设置 ORBIT_API_KEY，公开模式仅管理员使用该密钥")
    missing = [name for name, path in tools.items() if not path]
    if missing:
        raise RuntimeError("缺少运行组件：" + ", ".join(missing) + "。请安装组件或重新解压完整桌面包。")
    data_root().mkdir(parents=True, exist_ok=True)
    listener = bind_listener(host, port, fallback=args.mode == "local" and args.port is None)
    stop = threading.Event()
    try:
        actual_port = listener.getsockname()[1]
        url = f"http://{'127.0.0.1' if host == '0.0.0.0' else host}:{actual_port}"
        labels = {"local": "本机模式", "server": "服务器模式", "desktop": "桌面模式"}
        print("Freddeazy " + labels[args.mode], flush=True)
        print("打开地址：" + url, flush=True)
        print("监听地址：" + host + ":" + str(actual_port), flush=True)
        print("数据目录：" + str(data_root()), flush=True)
        if args.mode != "server" and not args.no_browser:
            threading.Thread(target=open_when_ready, args=(url, stop), daemon=True).start()
        import uvicorn
        from app.main import app
        config = uvicorn.Config(app, host=host, port=actual_port, loop="asyncio", http="h11",
                               log_level="info", proxy_headers=args.mode == "server",
                               access_log=not (args.mode == 'server' and os.getenv('FREDDEAZY_PUBLIC') == '1'),
                               forwarded_allow_ips=os.environ.get("FORWARDED_ALLOW_IPS", "127.0.0.1"))
        uvicorn.Server(config).run(sockets=[listener])
    finally:
        stop.set()
        listener.close()
    return 0


def main(argv=None, default_mode="local"):
    try:
        return _main(argv, default_mode)
    except Exception as exc:
        from app.diagnostics import record_error, startup_prompt
        import logging
        logging.getLogger(__name__).exception('Startup failed')
        startup_prompt(record_error(exc, phase='startup'))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
