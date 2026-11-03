# Build with the isolated environment created by scripts/build_windows.ps1.
import importlib.metadata
import json
import os
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_submodules, copy_metadata

root = Path(SPECPATH).parent
vendor = root / "desktop" / "vendor"
datas = [(str(root / "app" / "static"), "app/static"),
         (str(root / "licenses"), "licenses"),
         (str(root / "THIRD_PARTY_NOTICES.md"), ".")]
datas.append((str(root / 'build' / 'build-info.json'), '.'))
binaries = []
hiddenimports = collect_submodules("app") + collect_submodules("uvicorn")
for package in ("yt_dlp", "yt_dlp_ejs", "curl_cffi", "certifi", "playwright"):
    package_datas, package_binaries, package_hidden = collect_all(package)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_hidden
for executable in ("ffmpeg.exe", "ffprobe.exe", "node.exe"):
    datas.append((str(vendor / executable), "bin"))
# Preserve dependency metadata and their included license files in the bundle.
for dist in importlib.metadata.distributions():
    name = dist.metadata.get("Name", "")
    if name.lower() in {"yt-dlp", "yt-dlp-ejs", "curl-cffi", "fastapi", "starlette", "pydantic", "pydantic-core", "uvicorn", "certifi", "anyio", "h11", "click", "typing-extensions", "annotated-types", "typing-inspection", "cffi", "pycparser", "websockets", "brotli", "requests", "urllib3", "idna", "charset-normalizer", "playwright", "greenlet", "pyee"}:
        datas += copy_metadata(name)
a = Analysis([str(root / "desktop" / "launcher.py")], pathex=[str(root)],
             binaries=binaries, datas=datas, hiddenimports=hiddenimports,
             excludes=["tkinter", "IPython", "matplotlib", "pandas", "numpy", "scipy", "torch", "pytest"],
             noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Freddeazy",
          debug=False, bootloader_ignore_signals=False, strip=False, upx=False, console=True)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="Freddeazy")
