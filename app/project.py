"""Project overview links refer to real running services and built artifacts."""
import os
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from app.config import STATIC_DIR
from app.services.errors import api_error
from app.runtime import is_frozen, resource_root

router = APIRouter()


def configured_server():
    value = os.getenv("FREDDEAZY_SERVER_URL", "").strip()
    try:
        parsed = urlsplit(value)
        if parsed.scheme in ("http", "https") and parsed.hostname and not parsed.username and not parsed.password:
            return value
    except ValueError:
        pass
    return None


def desktop_archive(request):
    peer = request.client.host if request.client else ""
    if is_frozen() or os.getenv("FREDDEAZY_MODE", "local") != "local" or peer not in ("127.0.0.1", "::1", "testclient"):
        return None
    path = resource_root() / "dist" / "Freddeazy-Windows-x64.zip"
    return path if path.is_file() else None


@router.get("/overview", include_in_schema=False)
async def overview():
    return FileResponse(STATIC_DIR / "overview.html", headers={"Cache-Control": "no-store"})


@router.get("/api/project")
async def project_info(request: Request):
    mode = os.getenv("FREDDEAZY_MODE", "local")
    return {"mode": mode, "local_url": "/" if mode == "local" else None,
            "server_url": "/" if mode == "server" else configured_server(),
            "desktop_url": "/" if mode == "desktop" else None,
            "desktop_download": "/api/project/desktop-package" if desktop_archive(request) else None}


@router.get("/api/project/desktop-package", include_in_schema=False)
async def download_desktop(request: Request):
    archive = desktop_archive(request)
    if archive is None:
        raise HTTPException(status_code=404, detail=api_error("package_missing"))
    return FileResponse(archive, filename=archive.name, media_type="application/zip")
