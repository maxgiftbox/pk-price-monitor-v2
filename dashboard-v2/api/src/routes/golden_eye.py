"""Golden Eye endpoints. Password-protected, separately from Pricing."""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import logging
import os
import time
from collections import deque

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/golden-eye")

COOKIE_NAME = "el_golden_eye_session"
SESSION_SECONDS = int(os.getenv("GOLDEN_EYE_SESSION_SECONDS", "28800"))
MAX_WRONG_PASSWORDS = 20
WRONG_PASSWORD_WINDOW_SECONDS = 15 * 60
wrong_passwords: deque[float] = deque()


def _password() -> str:
    return os.getenv("GOLDEN_EYE_ACCESS_PASSWORD", "")


def _signature(expires_at: str) -> str:
    # The prefix keeps a Pricing token from opening Golden Eye, even with the same password.
    return hmac.new(_password().encode(), f"golden-eye:{expires_at}".encode(), hashlib.sha256).hexdigest()


def _token(expires_at: int) -> str:
    return base64.urlsafe_b64encode(f"{expires_at}.{_signature(str(expires_at))}".encode()).decode()


def has_access(request: Request) -> bool:
    if not _password():
        return False
    authorization = request.headers.get("authorization", "")
    bearer = authorization[7:] if authorization.lower().startswith("bearer ") else ""
    try:
        raw = base64.urlsafe_b64decode((bearer or request.cookies.get(COOKIE_NAME, "")).encode()).decode()
        expires_at, signature = raw.split(".", 1)
        return int(expires_at) > time.time() and hmac.compare_digest(
            signature.encode(), _signature(expires_at).encode()
        )
    except (binascii.Error, ValueError):  # UnicodeError is a ValueError
        return False


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status, {"Cache-Control": "no-store"})


class GoldenEyeLogin(BaseModel):
    password: str = Field(max_length=200)


@router.get("/auth")
def auth_status(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return {"authenticated": has_access(request)}


@router.post("/auth")
def auth_login(credentials: GoldenEyeLogin, request: Request, response: Response):
    expected = _password()
    if not expected:
        return _error(503, "GOLDEN_EYE_NOT_CONFIGURED", "Golden Eye access is not configured.")
    now = time.time()
    while wrong_passwords and wrong_passwords[0] <= now - WRONG_PASSWORD_WINDOW_SECONDS:
        wrong_passwords.popleft()
    if len(wrong_passwords) >= MAX_WRONG_PASSWORDS:
        return _error(429, "TOO_MANY_ATTEMPTS", "Too many wrong passwords.")
    if not hmac.compare_digest(credentials.password.encode(), expected.encode()):
        wrong_passwords.append(now)
        return _error(401, "INVALID_PASSWORD", "Incorrect password.")
    token = _token(int(now) + SESSION_SECONDS)
    secure = request.url.scheme == "https"
    response.set_cookie(
        COOKIE_NAME, token, max_age=SESSION_SECONDS, httponly=True, secure=secure,
        samesite="none" if secure else "lax", path="/api/golden-eye",
    )
    response.headers["Cache-Control"] = "no-store"
    return {"authenticated": True, "token": token}


@router.get("/dashboard")
def dashboard(request: Request, response: Response):
    if not has_access(request):
        return _error(401, "GOLDEN_EYE_AUTH_REQUIRED", "Golden Eye requires a password.")
    try:
        snapshot = request.app.state.golden_eye_repository.get()
    except Exception:
        logger.exception("Could not load the Golden Eye sheet")
        return _error(503, "DATA_SOURCE_UNAVAILABLE", "Golden Eye data is temporarily unavailable.")
    response.headers["Cache-Control"] = "no-store"
    payload = {key: value for key, value in snapshot.data.items() if key != "covers"}
    return {**payload, "meta": {"loadedAt": snapshot.generated_at.isoformat(), "stale": snapshot.stale}}


@router.get("/covers/{video_id}")
def cover(video_id: str, request: Request):
    if not has_access(request):
        return _error(401, "GOLDEN_EYE_AUTH_REQUIRED", "Golden Eye requires a password.")
    try:
        image = request.app.state.golden_eye_repository.get().data["covers"].get(video_id)
    except Exception:
        logger.exception("Could not load the Golden Eye sheet")
        return _error(503, "DATA_SOURCE_UNAVAILABLE", "Golden Eye data is temporarily unavailable.")
    if image is None:
        return _error(404, "NO_COVER", "This video has no cover picture.")
    return Response(image, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})
