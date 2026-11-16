"""Who may see or change a device, and how a device is shown in the API.

Rules:
- a user sees and manages only the devices they own (claimed or created)
- simulated devices that nobody owns are visible read-only to every signed-in user only when
  SHARE_UNOWNED_SIMULATED_DEVICES=true (development)
- a device the user may not see answers 404, so device ids of other users cannot be probed
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal

from fastapi import HTTPException, status
from pydantic import BaseModel
from sqlalchemy import Select, and_, or_, select
from sqlalchemy.orm import Session

from .config import get_settings
from .models import Device, DevicePlotAssignment, Plot, User

Connectivity = Literal["online", "offline", "never_connected"]
ASSIGNABLE_KINDS = ("field_node", "camera", "simulated")


class PlotRef(BaseModel):
    plot_id: int
    name: str
    assigned_at: datetime


class DeviceOut(BaseModel):
    device_id: str
    display_name: str | None
    kind: str
    lifecycle_state: str
    connectivity: Connectivity
    # Kept for app versions that only know online/offline (never_connected counts as offline).
    status: Literal["online", "offline"]
    last_seen_at: datetime | None
    last_source: str | None
    fw_version: str | None
    owned: bool
    plot: PlotRef | None


def visible_devices(user: User) -> Select:
    condition = Device.owner_user_id == user.id
    if get_settings().share_unowned_simulated_devices:
        condition = or_(condition, and_(Device.owner_user_id.is_(None), Device.kind == "simulated"))
    return select(Device).where(condition)


def get_visible_device(session: Session, user: User, device_id: str) -> Device:
    device = session.scalar(visible_devices(user).where(Device.device_id == device_id))
    if device is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"device '{device_id}' not found")
    return device


def get_owned_device(session: Session, user: User, device_id: str, *, lock: bool = False) -> Device:
    """A device the user owns (404 if not visible, 403 if only shared for reading)."""
    device = get_visible_device(session, user, device_id)
    if device.owner_user_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "this device is shared read-only")
    if lock:
        session.refresh(device, with_for_update=True)
    return device


def get_owned_plot(session: Session, user: User, plot_id: int) -> Plot:
    plot = session.get(Plot, plot_id)
    if plot is None or plot.owner_user_id != user.id or plot.archived_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"plot {plot_id} not found")
    return plot


def connectivity(device: Device, now: datetime) -> Connectivity:
    """Online/offline from what the server last heard, independent of lifecycle and plot."""
    if device.last_seen_at is None and device.reported_at is None:
        return "never_connected"
    if device.reported_state == "offline" and device.reported_at is not None:
        if device.last_seen_at is None or device.reported_at >= device.last_seen_at:
            return "offline"  # the broker published the device's LWT after its last message
    last = max(t for t in (device.last_seen_at, device.reported_at) if t is not None)
    limit = timedelta(seconds=get_settings().device_offline_after_seconds)
    return "online" if now - last <= limit else "offline"


def open_assignments(session: Session, device_ids: list[str]) -> dict[str, PlotRef]:
    if not device_ids:
        return {}
    rows = session.execute(
        select(DevicePlotAssignment.device_id, Plot.id, Plot.name, DevicePlotAssignment.assigned_at)
        .join(Plot, Plot.id == DevicePlotAssignment.plot_id)
        .where(DevicePlotAssignment.unassigned_at.is_(None), DevicePlotAssignment.device_id.in_(device_ids))
    )
    return {d: PlotRef(plot_id=p, name=n, assigned_at=a) for d, p, n, a in rows}


def device_out(device: Device, user: User, now: datetime, plots: dict[str, PlotRef]) -> DeviceOut:
    conn = connectivity(device, now)
    return DeviceOut(
        device_id=device.device_id,
        display_name=device.display_name,
        kind=device.kind,
        lifecycle_state=device.lifecycle_state,
        connectivity=conn,
        status="online" if conn == "online" else "offline",
        last_seen_at=device.last_seen_at,
        last_source=device.last_source,
        fw_version=device.fw_version,
        owned=device.owner_user_id == user.id,
        plot=plots.get(device.device_id),
    )
