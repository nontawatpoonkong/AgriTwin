"""Short-lived playback tokens for the media server (MediaMTX) and its HTTP auth hook.

The app never receives camera credentials or RTSP URLs. It asks the API for a playback session; the
API checks ownership and returns the media server URLs plus a token valid for one camera path for a
few minutes. MediaMTX (authMethod: http) asks POST /api/v1/media/auth before letting a reader in,
and the API answers 200 only for a valid token for that path and a read action.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
from urllib.parse import parse_qs

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict

from .config import get_settings

router = APIRouter(prefix="/api/v1/media", tags=["media"])
READ_ACTIONS = {"read", "playback"}


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def issue_token(secret: str, media_path: str, user_id: int, ttl_seconds: int, now: float | None = None) -> tuple[str, int]:
    expires = int((now if now is not None else time.time()) + ttl_seconds)
    payload = f"{media_path}|{user_id}|{expires}".encode()
    signature = hmac.new(secret.encode(), payload, hashlib.sha256).digest()
    return f"{_b64(payload)}.{_b64(signature)}", expires


def verify_token(secret: str, token: str, media_path: str, now: float | None = None) -> bool:
    try:
        payload_b64, signature_b64 = token.split(".", 1)
        payload = _unb64(payload_b64)
        signature = _unb64(signature_b64)
        path, _user_id, expires = payload.decode().rsplit("|", 2)
    except (ValueError, UnicodeDecodeError):
        return False
    expected = hmac.new(secret.encode(), payload, hashlib.sha256).digest()
    if not hmac.compare_digest(signature, expected):
        return False
    return path == media_path and int(expires) >= (now if now is not None else time.time())


class MediaAuthIn(BaseModel):
    """Body MediaMTX posts with authMethod: http (fields differ slightly between versions)."""

    model_config = ConfigDict(extra="ignore")

    user: str | None = None
    password: str | None = None
    token: str | None = None
    ip: str | None = None
    action: str | None = None
    path: str | None = None
    protocol: str | None = None
    id: str | None = None
    query: str | None = None


def _token_from(body: MediaAuthIn) -> str | None:
    if body.token:
        return body.token
    if body.query:
        values = parse_qs(body.query).get("token")
        if values:
            return values[0]
    return body.password or None


@router.post("/auth", status_code=status.HTTP_204_NO_CONTENT)
def media_auth(body: MediaAuthIn) -> None:
    """Called by the media server, not by people: allow reading a camera path with a valid token."""
    secret = get_settings().media_token_secret
    token = _token_from(body)
    if not secret or body.action not in READ_ACTIONS or not body.path or not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not allowed")
    if not verify_token(secret, token, body.path):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not allowed")
