"""Device management: claim (Add Device), rename, credentials, disable, plot assignment.

No farm or plot is needed to add a device; a device without a plot is a normal state.
"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .access import ASSIGNABLE_KINDS, DeviceOut, device_out, get_owned_device, get_owned_plot, open_assignments
from .auth import current_user
from .config import get_settings
from .contract import DEVICE_ID_PATTERN, device_topic
from .db import get_session
from .models import Device, DevicePlotAssignment, Plot, User
from .registry import MQTT_KINDS, RegistryError, assign_to_plot, claim_device, disable_device, issue_mqtt_credentials, unassign

router = APIRouter(prefix="/api/v1/devices", tags=["devices"])


class ClaimIn(BaseModel):
    device_id: str = Field(pattern=DEVICE_ID_PATTERN)
    claim_code: str = Field(min_length=4, max_length=32)
    display_name: str | None = Field(default=None, max_length=128)


class ProvisioningOut(BaseModel):
    """What the app hands to the field node during local provisioning (with the Wi-Fi settings).

    The password is returned once and never stored by the server; the app must not keep it.
    """

    device_id: str
    mqtt_host: str | None
    mqtt_port: int
    mqtt_tls: bool
    mqtt_client_id: str
    mqtt_username: str
    mqtt_password: str
    topic_prefix: str
    credential_version: int


class ClaimOut(BaseModel):
    device: DeviceOut
    provisioning: ProvisioningOut | None


class DevicePatchIn(BaseModel):
    display_name: str | None = Field(default=None, max_length=128)


class PlotAssignIn(BaseModel):
    plot_id: int


class AssignmentOut(BaseModel):
    plot_id: int
    plot_name: str
    assigned_at: datetime
    unassigned_at: datetime | None


def _http(exc: RegistryError) -> HTTPException:
    return HTTPException(exc.status_code, exc.message)


def _provisioning(device: Device, password: str) -> ProvisioningOut:
    settings = get_settings()
    return ProvisioningOut(
        device_id=device.device_id,
        mqtt_host=settings.device_mqtt_host,
        mqtt_port=settings.device_mqtt_port,
        mqtt_tls=settings.device_mqtt_tls,
        mqtt_client_id=device.device_id,
        mqtt_username=device.device_id,
        mqtt_password=password,
        topic_prefix=device_topic(settings.mqtt_env, device.device_id, "telemetry").rsplit("/", 1)[0],
        credential_version=device.credential_version,
    )


def _out(session: Session, device: Device, user: User) -> DeviceOut:
    return device_out(device, user, datetime.now(timezone.utc), open_assignments(session, [device.device_id]))


@router.post("/claim", response_model=ClaimOut)
def claim(body: ClaimIn, user: User = Depends(current_user), session: Session = Depends(get_session)):
    """Add Device: prove possession with the label's claim code. No farm or plot is required."""
    try:
        result = claim_device(session, user, body.device_id, body.claim_code, body.display_name)
    except RegistryError as exc:
        raise _http(exc) from None
    session.commit()
    provisioning = _provisioning(result.device, result.mqtt_password) if result.mqtt_password else None
    return ClaimOut(device=_out(session, result.device, user), provisioning=provisioning)


@router.patch("/{device_id}", response_model=DeviceOut)
def rename(
    device_id: str, body: DevicePatchIn, user: User = Depends(current_user), session: Session = Depends(get_session)
):
    device = get_owned_device(session, user, device_id)
    device.display_name = body.display_name.strip() if body.display_name and body.display_name.strip() else None
    session.commit()
    return _out(session, device, user)


@router.post("/{device_id}/credentials", response_model=ProvisioningOut)
def rotate_credentials(device_id: str, user: User = Depends(current_user), session: Session = Depends(get_session)):
    """Re-provisioning: a new MQTT password (the old one stops working at the next broker sync)."""
    device = get_owned_device(session, user, device_id, lock=True)
    if device.kind not in MQTT_KINDS:
        raise HTTPException(status.HTTP_409_CONFLICT, "this kind of device has no MQTT credentials")
    if device.lifecycle_state == "disabled":
        raise HTTPException(status.HTTP_409_CONFLICT, "device is disabled; claim it again to re-enable it")
    password = issue_mqtt_credentials(device, datetime.now(timezone.utc))
    session.commit()
    return _provisioning(device, password)


@router.post("/{device_id}/disable", response_model=DeviceOut)
def disable(device_id: str, user: User = Depends(current_user), session: Session = Depends(get_session)):
    """Revoke the device's credentials. Its data and plot history are kept."""
    device = get_owned_device(session, user, device_id, lock=True)
    disable_device(device, datetime.now(timezone.utc))
    session.commit()
    return _out(session, device, user)


@router.put("/{device_id}/plot", response_model=DeviceOut)
def assign_plot(
    device_id: str, body: PlotAssignIn, user: User = Depends(current_user), session: Session = Depends(get_session)
):
    """Assign or move the device to one of the user's plots; earlier readings keep their plot."""
    device = get_owned_device(session, user, device_id)
    if device.kind not in ASSIGNABLE_KINDS:
        raise HTTPException(status.HTTP_409_CONFLICT, f"a {device.kind} device is not assigned to plots")
    plot = get_owned_plot(session, user, body.plot_id)
    assign_to_plot(session, device, plot, user, datetime.now(timezone.utc))
    session.commit()
    return _out(session, device, user)


@router.delete("/{device_id}/plot", response_model=DeviceOut)
def unassign_plot(device_id: str, user: User = Depends(current_user), session: Session = Depends(get_session)):
    device = get_owned_device(session, user, device_id)
    unassign(session, device, datetime.now(timezone.utc))
    session.commit()
    return _out(session, device, user)


@router.get("/{device_id}/assignments", response_model=list[AssignmentOut])
def assignment_history(device_id: str, user: User = Depends(current_user), session: Session = Depends(get_session)):
    """Every plot interval of the device, newest first."""
    device = get_owned_device(session, user, device_id)
    rows = session.execute(
        select(DevicePlotAssignment, Plot.name)
        .join(Plot, Plot.id == DevicePlotAssignment.plot_id)
        .where(DevicePlotAssignment.device_id == device.device_id)
        .order_by(DevicePlotAssignment.assigned_at.desc(), DevicePlotAssignment.id.desc())
    )
    return [
        AssignmentOut(plot_id=a.plot_id, plot_name=name, assigned_at=a.assigned_at, unassigned_at=a.unassigned_at)
        for a, name in rows
    ]
