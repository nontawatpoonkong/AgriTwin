"""REST API v1 used by the Flutter app: health and telemetry reads. Contract: docs/DATA_CONTRACT.md.

Every endpoint except /health needs a signed-in user (Authorization: Bearer <token>) and only shows
devices that user may see (app/access.py).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from .access import DeviceOut, device_out, get_visible_device, open_assignments, visible_devices
from .auth import current_user
from .config import get_settings
from .contract import SENSOR_CATALOG
from .db import db_ok, get_session
from .models import Device, SensorReading, User

router = APIRouter(prefix="/api/v1")

HISTORY_DEFAULT_LIMIT = 1000
HISTORY_MAX_LIMIT = 5000


# ---------- response models ----------
class HealthOut(BaseModel):
    status: Literal["ok", "degraded"]
    database: Literal["up", "down"]
    mqtt: Literal["connected", "disconnected", "disabled"]
    ingest_counts: dict[str, int]
    server_time: datetime


class ReadingOut(BaseModel):
    sensor_type: str
    value: float
    unit: str
    quality: Literal["ok", "suspect"]
    source: str
    measured_at: datetime


class LatestReadingOut(ReadingOut):
    """Latest value of one sensor type."""


class ReadingHistoryOut(BaseModel):
    device_id: str
    sensor_type: str | None
    from_: datetime | None = Field(serialization_alias="from")
    to: datetime | None
    limit: int
    count: int
    truncated: bool
    readings: list[ReadingOut]


class DeviceLatestOut(DeviceOut):
    readings: list[LatestReadingOut]


class DashboardLatestOut(BaseModel):
    server_time: datetime
    offline_after_seconds: int
    devices: list[DeviceLatestOut]


# ---------- helpers ----------
def latest_readings(session: Session, device_ids: list[str]) -> dict[str, list[LatestReadingOut]]:
    """Latest value per (device, sensor_type) by measurement time, so late/out-of-order messages
    from a device's offline buffer never overwrite newer values."""
    if not device_ids:
        return {}
    stmt = (
        select(SensorReading)
        .ext(distinct_on(SensorReading.device_id, SensorReading.sensor_type))
        .where(SensorReading.device_id.in_(device_ids))
        .order_by(
            SensorReading.device_id,
            SensorReading.sensor_type,
            SensorReading.measured_at.desc(),
            SensorReading.id.desc(),
        )
    )
    out: dict[str, list[LatestReadingOut]] = {}
    for r in session.scalars(stmt):
        out.setdefault(r.device_id, []).append(LatestReadingOut.model_validate(r, from_attributes=True))
    return out


def check_time_range(from_: datetime | None, to: datetime | None) -> None:
    for name, value in (("from", from_), ("to", to)):
        if value is not None and value.utcoffset() is None:
            raise HTTPException(status_code=422, detail=f"'{name}' must include a timezone, e.g. 2026-11-09T13:00:00Z")
    if from_ is not None and to is not None and from_ >= to:
        raise HTTPException(status_code=422, detail="'from' must be earlier than 'to'")


def check_sensor_type(sensor_type: str | None) -> None:
    if sensor_type is not None and sensor_type not in SENSOR_CATALOG:
        raise HTTPException(
            status_code=422, detail=f"unknown sensor_type '{sensor_type}'; allowed: {sorted(SENSOR_CATALOG)}"
        )


def devices_with_latest(session: Session, user: User, devices: list[Device]) -> list[dict]:
    now = datetime.now(timezone.utc)
    ids = [d.device_id for d in devices]
    plots = open_assignments(session, ids)
    latest = latest_readings(session, ids)
    return [
        {**device_out(d, user, now, plots).model_dump(), "readings": latest.get(d.device_id, [])} for d in devices
    ]


# ---------- endpoints ----------
@router.get("/health", response_model=HealthOut)
def health(request: Request) -> HealthOut:
    worker = getattr(request.app.state, "mqtt_worker", None)
    if worker is None:
        mqtt_state, counts = "disabled", {}
    else:
        mqtt_state = "connected" if worker.connected.is_set() else "disconnected"
        counts = dict(worker.counts)
    database = "up" if db_ok() else "down"
    ok = database == "up" and mqtt_state != "disconnected"
    return HealthOut(
        status="ok" if ok else "degraded",
        database=database,
        mqtt=mqtt_state,
        ingest_counts=counts,
        server_time=datetime.now(timezone.utc),
    )


@router.get("/devices", response_model=list[DeviceOut])
def list_devices(user: User = Depends(current_user), session: Session = Depends(get_session)):
    now = datetime.now(timezone.utc)
    devices = list(session.scalars(visible_devices(user).order_by(Device.device_id)))
    plots = open_assignments(session, [d.device_id for d in devices])
    return [device_out(d, user, now, plots) for d in devices]


@router.get("/devices/{device_id}/latest", response_model=DeviceLatestOut)
def device_latest(device_id: str, user: User = Depends(current_user), session: Session = Depends(get_session)):
    device = get_visible_device(session, user, device_id)
    return devices_with_latest(session, user, [device])[0]


@router.get("/devices/{device_id}/readings", response_model=ReadingHistoryOut)
def device_readings(
    device_id: str,
    sensor_type: str | None = Query(None, description="Sensor type from the catalog, e.g. soil_moisture"),
    from_: datetime | None = Query(
        None, alias="from", description="Inclusive lower bound on measured_at, ISO 8601 with timezone"
    ),
    to: datetime | None = Query(None, description="Exclusive upper bound on measured_at, ISO 8601 with timezone"),
    limit: int = Query(HISTORY_DEFAULT_LIMIT, ge=1, le=HISTORY_MAX_LIMIT),
    user: User = Depends(current_user),
    session: Session = Depends(get_session),
):
    """Readings of one device, oldest first, whatever plot it was in.

    When more than `limit` readings match, the newest `limit` of them are returned and `truncated`
    is true; older ones can be fetched by passing the first returned `measured_at` as `to`.
    """
    check_sensor_type(sensor_type)
    check_time_range(from_, to)
    get_visible_device(session, user, device_id)

    stmt = select(SensorReading).where(SensorReading.device_id == device_id)
    if sensor_type is not None:
        stmt = stmt.where(SensorReading.sensor_type == sensor_type)
    if from_ is not None:
        stmt = stmt.where(SensorReading.measured_at >= from_)
    if to is not None:
        stmt = stmt.where(SensorReading.measured_at < to)
    # Newest first so a cut keeps the most recent part of the range; flipped to oldest first below.
    stmt = stmt.order_by(SensorReading.measured_at.desc(), SensorReading.id.desc()).limit(limit + 1)
    rows = list(session.scalars(stmt))
    readings = [ReadingOut.model_validate(r, from_attributes=True) for r in reversed(rows[:limit])]
    return ReadingHistoryOut(
        device_id=device_id,
        sensor_type=sensor_type,
        from_=from_.astimezone(timezone.utc) if from_ else None,
        to=to.astimezone(timezone.utc) if to else None,
        limit=limit,
        count=len(readings),
        truncated=len(rows) > limit,
        readings=readings,
    )


@router.get("/dashboard/latest", response_model=DashboardLatestOut)
def dashboard_latest(user: User = Depends(current_user), session: Session = Depends(get_session)):
    """Everything the dashboard needs in one call: the user's devices, with or without a plot."""
    devices = list(session.scalars(visible_devices(user).order_by(Device.device_id)))
    return {
        "server_time": datetime.now(timezone.utc),
        "offline_after_seconds": get_settings().device_offline_after_seconds,
        "devices": devices_with_latest(session, user, devices),
    }
