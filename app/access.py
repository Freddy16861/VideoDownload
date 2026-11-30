"""Browser sessions for the server mode; API clients can keep using X-API-Key."""
import hashlib
import hmac
import os
import secrets
import time

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from app.config import STATIC_DIR
from app.services.errors import api_error

router = APIRouter()
COOKIE = "freddeazy_session"
SESSION_SECONDS = 12 * 60 * 60
_boot_secret = secrets.token_bytes(32)


def server_mode():
    return os.environ.get("FREDDEAZY_MODE") == "server"


def api_key():
    return os.environ.get("ORBIT_API_KEY", "")


def _signature(payload, key):
    signing_key = hmac.digest(_boot_secret, key.encode("utf-8"), "sha256")
    return hmac.new(signing_key, payload.encode("ascii"), hashlib.sha256).hexdigest()


def authenticated(request):
    key = api_key()
    if not key:
        return False
    if secrets.compare_digest(request.headers.get("x-api-key", "").encode("utf-8"), key.encode("utf-8")):
        return True
    try:
        payload, signature = request.cookies.get(COOKIE, "").rsplit(".", 1)
        expires, nonce = payload.split(":", 1)
        if not nonce or not 0 < int(expires) - time.time() <= SESSION_SECONDS:
            return False
        return secrets.compare_digest(signature.encode("ascii"), _signature(payload, key).encode("ascii"))
    except (ValueError, UnicodeError):
        return False


async def access_control(request, call_next):
    from app.public_policy import enabled
    if enabled():
        return await call_next(request)
    path = request.url.path
    if path.startswith(("/api/", "/auth/")) or request.method == "POST":
        origin = request.headers.get("origin")
        if origin and origin.rstrip("/") != str(request.base_url).rstrip("/"):
            return JSONResponse({"detail": api_error("cross_site")}, status_code=403)
    if path.startswith("/auth/"):
        return await call_next(request)
    if server_mode() and not api_key().strip():
        return JSONResponse({"detail": api_error("no_server_key")}, status_code=503)
    protected = path.startswith("/api/") or request.method == "POST"
    if server_mode() and path in ("/", "/overview") and not authenticated(request):
        return RedirectResponse("/login", status_code=303)
    if protected:
        if api_key():
            if not authenticated(request):
                return JSONResponse({"detail": api_error("auth_required")}, status_code=401)
        else:
            peer = request.client.host if request.client else ""
            if peer not in ("127.0.0.1", "::1", "testclient"):
                return JSONResponse({"detail": api_error("local_only")}, status_code=403)
    return await call_next(request)


class LoginRequest(BaseModel):
    key: str = Field(min_length=1, max_length=4096)


@router.get("/login", include_in_schema=False)
async def login_page():
    return FileResponse(STATIC_DIR / "login.html", headers={"Cache-Control": "no-store"})


@router.post("/auth/session", include_in_schema=False)
async def login(payload: LoginRequest, request: Request):
    key = api_key()
    if not key or not secrets.compare_digest(payload.key.encode("utf-8"), key.encode("utf-8")):
        return JSONResponse({"detail": api_error("bad_key")}, status_code=401)
    token = str(int(time.time()) + SESSION_SECONDS) + ":" + secrets.token_hex(16)
    response = JSONResponse({"status": "ok"}, headers={"Cache-Control": "no-store"})
    response.set_cookie(COOKIE, token + "." + _signature(token, key), max_age=SESSION_SECONDS,
                        httponly=True, samesite="strict", path="/",
                        secure=request.url.scheme == "https" or os.environ.get("FREDDEAZY_SECURE_COOKIE") == "1")
    return response


@router.delete("/auth/session", include_in_schema=False)
async def logout():
    response = JSONResponse({"status": "ok"}, headers={"Cache-Control": "no-store"})
    response.delete_cookie(COOKIE, path="/")
    return response
