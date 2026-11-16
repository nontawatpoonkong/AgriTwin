"""Cameras (RTSP/ONVIF, e.g. Tapo C510W) on a plot network reached through the VPN.

The backend is the authorization layer: the app talks only to this API. Camera credentials stay on
the server (app/camera_secrets.py); live video goes through the media server with short-lived tokens
(app/media.py); PTZ goes Flutter -> this API -> ONVIF -> camera. Nothing here is tested with a real
camera yet (docs/VPN_CAMERA_STREAMING.md).
"""

from __future__ import annotations

import ipaddress
import re
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .access import DeviceOut, device_out, get_owned_device, open_assignments
from .auth import current_user
from .camera_secrets import CameraCredentials, CameraSecretStore
from .config import get_settings
from .contract import DEVICE_ID_PATTERN
from .db import get_session
from .media import issue_token
from .models import CameraConfig, Device, User
from .onvif import OnvifClient, OnvifError, Transport, http_transport
from .registry import RegistryError, validate_new_device_id

router = APIRouter(prefix="/api/v1/cameras", tags=["cameras"])

# Tests replace this to talk to a fake camera.
onvif_transport: Transport = http_transport

_ERROR_STATUS = {"unreachable": 504, "auth_failed": 502, "not_supported": 409, "bad_response": 502}


def secret_store() -> CameraSecretStore:
    return CameraSecretStore(get_settings().camera_secrets_file)


class CameraIn(BaseModel):
    device_id: str = Field(pattern=DEVICE_ID_PATTERN)
    display_name: str | None = Field(default=None, max_length=128)
    host: str = Field(description="Private IPv4 address of the camera on the plot network")
    rtsp_port: int = Field(default=554, ge=1, le=65535)
    onvif_port: int = Field(default=2020, ge=1, le=65535)
    main_stream_path: str = Field(default="/stream1", pattern=r"^/[A-Za-z0-9_./-]{1,126}$")
    sub_stream_path: str = Field(default="/stream2", pattern=r"^/[A-Za-z0-9_./-]{1,126}$")
    vendor: str | None = Field(default="tapo", max_length=32)
    model: str | None = Field(default="C510W", max_length=64)


class CredentialsIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=64)


class CameraOut(BaseModel):
    device: DeviceOut
    host: str
    rtsp_port: int
    onvif_port: int
    main_stream_path: str
    sub_stream_path: str
    vendor: str | None
    model: str | None
    media_path: str
    has_credentials: bool
    ptz_supported: bool | None
    last_probe_at: datetime | None
    last_probe_result: str | None


class CameraStatusOut(BaseModel):
    device_id: str
    reachable: bool
    auth: Literal["ok", "failed", "no_credentials", "unknown"]
    ptz_supported: bool | None
    checked_at: datetime
    error_code: str | None = None


class PtzIn(BaseModel):
    action: Literal["move", "stop"]
    pan: float = Field(default=0.0, ge=-1.0, le=1.0)
    tilt: float = Field(default=0.0, ge=-1.0, le=1.0)
    timeout_ms: int = Field(default=500, ge=100, le=5000)


class StreamOut(BaseModel):
    media_path: str
    quality: Literal["main", "sub"]
    webrtc_url: str | None
    hls_url: str | None
    token: str
    expires_at: datetime


def _private_ipv4(host: str) -> str:
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        raise HTTPException(422, "host must be an IPv4 address on the plot network (no host names)") from None
    if address.version != 4 or not address.is_private or address.is_loopback or address.is_link_local:
        raise HTTPException(422, "host must be a private IPv4 address (cameras are never exposed publicly)")
    return str(address)


def _camera(session: Session, user: User, device_id: str) -> tuple[Device, CameraConfig]:
    device = get_owned_device(session, user, device_id)
    config = session.get(CameraConfig, device.device_id)
    if device.kind != "camera" or config is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"camera '{device_id}' not found")
    return device, config


def _out(session: Session, user: User, device: Device, config: CameraConfig) -> CameraOut:
    now = datetime.now(timezone.utc)
    return CameraOut(
        device=device_out(device, user, now, open_assignments(session, [device.device_id])),
        host=config.host,
        rtsp_port=config.rtsp_port,
        onvif_port=config.onvif_port,
        main_stream_path=config.main_stream_path,
        sub_stream_path=config.sub_stream_path,
        vendor=config.vendor,
        model=config.model,
        media_path=config.media_path,
        has_credentials=secret_store().has(device.device_id),
        ptz_supported=config.ptz_supported,
        last_probe_at=config.last_probe_at,
        last_probe_result=config.last_probe_result,
    )


def _client(config: CameraConfig, credentials: CameraCredentials | None) -> OnvifClient:
    return OnvifClient(
        config.host,
        config.onvif_port,
        credentials.username if credentials else None,
        credentials.password if credentials else None,
        timeout=get_settings().camera_timeout_seconds,
        transport=onvif_transport,
    )


def _onvif_http_error(exc: OnvifError) -> HTTPException:
    return HTTPException(_ERROR_STATUS.get(exc.code, 502), f"{exc.code}: {exc.message}")


@router.post("", response_model=CameraOut, status_code=status.HTTP_201_CREATED)
def register_camera(body: CameraIn, user: User = Depends(current_user), session: Session = Depends(get_session)):
    """Register a camera the user owns. A plot is optional (assign it like any device)."""
    host = _private_ipv4(body.host)
    try:
        validate_new_device_id(session, body.device_id)
    except RegistryError as exc:
        raise HTTPException(exc.status_code, exc.message) from None
    device = Device(
        device_id=body.device_id,
        display_name=body.display_name,
        kind="camera",
        owner_user_id=user.id,
        lifecycle_state="registered",
        claimed_at=datetime.now(timezone.utc),
    )
    config = CameraConfig(
        device_id=body.device_id,
        host=host,
        rtsp_port=body.rtsp_port,
        onvif_port=body.onvif_port,
        main_stream_path=body.main_stream_path,
        sub_stream_path=body.sub_stream_path,
        vendor=body.vendor,
        model=body.model,
        media_path=re.sub(r"[^a-z0-9-]", "-", f"cam-{body.device_id}"),
    )
    session.add(device)
    session.flush()
    session.add(config)
    session.commit()
    return _out(session, user, device, config)


@router.get("", response_model=list[CameraOut])
def list_cameras(user: User = Depends(current_user), session: Session = Depends(get_session)):
    rows = session.execute(
        select(Device, CameraConfig)
        .join(CameraConfig, CameraConfig.device_id == Device.device_id)
        .where(Device.owner_user_id == user.id, Device.kind == "camera")
        .order_by(Device.device_id)
    )
    return [_out(session, user, d, c) for d, c in rows]


@router.get("/{device_id}", response_model=CameraOut)
def get_camera(device_id: str, user: User = Depends(current_user), session: Session = Depends(get_session)):
    device, config = _camera(session, user, device_id)
    return _out(session, user, device, config)


@router.put("/{device_id}/credentials", status_code=status.HTTP_204_NO_CONTENT)
def set_credentials(
    device_id: str, body: CredentialsIn, user: User = Depends(current_user), session: Session = Depends(get_session)
) -> None:
    """Store the camera account on the server. It is never returned by any endpoint."""
    device, _ = _camera(session, user, device_id)
    secret_store().set(device.device_id, CameraCredentials(body.username, body.password))


@router.get("/{device_id}/status", response_model=CameraStatusOut)
def camera_status(device_id: str, user: User = Depends(current_user), session: Session = Depends(get_session)):
    """Ask the camera now (ONVIF over the VPN). An unreachable camera is a normal answer, not an error."""
    device, config = _camera(session, user, device_id)
    credentials = secret_store().get(device.device_id)
    now = datetime.now(timezone.utc)
    client = _client(config, credentials)
    reachable, auth, ptz, error_code = False, "unknown", config.ptz_supported, None
    try:
        client.ping()
        reachable = True
        device.last_seen_at = now
        device.first_seen_at = device.first_seen_at or now
        if credentials is None:
            auth = "no_credentials"
        else:
            ptz = client.ptz_supported()
            auth = "ok"
    except OnvifError as exc:
        error_code = exc.code
        if exc.code == "auth_failed":
            auth = "failed"
    config.last_probe_at = now
    config.last_probe_result = "ok" if error_code is None else error_code
    config.ptz_supported = ptz
    session.commit()
    return CameraStatusOut(
        device_id=device.device_id,
        reachable=reachable,
        auth=auth,
        ptz_supported=ptz,
        checked_at=now,
        error_code=error_code,
    )


@router.post("/{device_id}/ptz", status_code=status.HTTP_202_ACCEPTED)
def ptz(
    device_id: str, body: PtzIn, user: User = Depends(current_user), session: Session = Depends(get_session)
) -> dict:
    """Move or stop. Only the camera's owner may do this; the camera may not support PTZ via ONVIF."""
    device, config = _camera(session, user, device_id)
    credentials = secret_store().get(device.device_id)
    if credentials is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "camera credentials are not set")
    client = _client(config, credentials)
    try:
        if body.action == "stop":
            client.stop()
        else:
            client.continuous_move(body.pan, body.tilt, body.timeout_ms)
    except OnvifError as exc:
        raise _onvif_http_error(exc) from None
    return {"device_id": device.device_id, "action": body.action}


@router.post("/{device_id}/stream", response_model=StreamOut)
def stream_session(
    device_id: str,
    quality: Literal["main", "sub"] = "sub",
    user: User = Depends(current_user),
    session: Session = Depends(get_session),
):
    """URLs and a short-lived token for live video through the media server (no camera secrets).

    The media server pulls the camera's RTSP stream only while someone watches (on demand).
    """
    device, config = _camera(session, user, device_id)
    settings = get_settings()
    if not settings.media_token_secret or not (settings.media_webrtc_base_url or settings.media_hls_base_url):
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "live video is not configured on this server")
    path = config.media_path if quality == "main" else f"{config.media_path}-sub"
    token, expires = issue_token(settings.media_token_secret, path, user.id, settings.media_token_ttl_seconds)
    webrtc = f"{settings.media_webrtc_base_url.rstrip('/')}/{path}/whep" if settings.media_webrtc_base_url else None
    hls = f"{settings.media_hls_base_url.rstrip('/')}/{path}/index.m3u8" if settings.media_hls_base_url else None
    return StreamOut(
        media_path=path,
        quality=quality,
        webrtc_url=webrtc,
        hls_url=hls,
        token=token,
        expires_at=datetime.fromtimestamp(expires, tz=timezone.utc),
    )
