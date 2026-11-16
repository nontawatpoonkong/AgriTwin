"""Plots: polygon boundaries drawn on the map after a device exists, and their devices and readings.

A plot needs no farm. Geometry rules and the area method are in app/geo.py.
"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from .access import ASSIGNABLE_KINDS, get_owned_device, get_owned_plot
from .api import (
    HISTORY_DEFAULT_LIMIT,
    HISTORY_MAX_LIMIT,
    DeviceLatestOut,
    ReadingOut,
    check_sensor_type,
    check_time_range,
    devices_with_latest,
)
from .auth import current_user
from .db import get_session
from .geo import GeometryError, PolygonInfo, rai_ngan_wa, validate_polygon
from .models import Device, DevicePlotAssignment, Plot, SensorReading, User
from .registry import assign_to_plot

router = APIRouter(prefix="/api/v1/plots", tags=["plots"])


class ThaiArea(BaseModel):
    rai: int
    ngan: int
    square_wa: float


class LonLat(BaseModel):
    lon: float
    lat: float


class PlotOut(BaseModel):
    plot_id: int
    name: str
    boundary: dict = Field(description="GeoJSON Polygon, WGS84, [longitude, latitude], closed CCW ring")
    area_m2: float
    area_rai: float
    area_thai: ThaiArea
    centroid: LonLat
    bbox: list[float] = Field(description="[min_lon, min_lat, max_lon, max_lat]")
    vertex_count: int
    device_ids: list[str]
    created_at: datetime
    updated_at: datetime


class PlotDetailOut(PlotOut):
    devices: list[DeviceLatestOut]


class PlotIn(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    boundary: dict
    device_id: str | None = Field(default=None, description="Assign this device to the new plot")


class PlotPatchIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    boundary: dict | None = None


class ValidateIn(BaseModel):
    boundary: dict


class ValidateOut(BaseModel):
    valid: bool
    error_code: str | None = None
    error: str | None = None
    area_m2: float | None = None
    area_rai: float | None = None
    area_thai: ThaiArea | None = None
    vertex_count: int | None = None
    boundary: dict | None = Field(default=None, description="Normalised boundary (closed, counter-clockwise)")


class PlotReadingOut(ReadingOut):
    device_id: str


class PlotReadingsOut(BaseModel):
    plot_id: int
    sensor_type: str | None
    limit: int
    count: int
    truncated: bool
    readings: list[PlotReadingOut]


def _thai(area_m2: float) -> ThaiArea:
    rai, ngan, wa = rai_ngan_wa(area_m2)
    return ThaiArea(rai=rai, ngan=ngan, square_wa=round(wa, 2))


def _geometry(boundary: dict) -> PolygonInfo:
    try:
        return validate_polygon(boundary)
    except GeometryError as exc:
        raise HTTPException(422, f"{exc.code}: {exc.message}") from None


def _apply_geometry(plot: Plot, info: PolygonInfo) -> None:
    plot.boundary = info.geojson()
    plot.area_m2 = info.area_m2
    plot.centroid_lon, plot.centroid_lat = info.centroid
    plot.min_lon, plot.min_lat, plot.max_lon, plot.max_lat = info.bbox
    plot.vertex_count = info.vertex_count


def _current_device_ids(session: Session, plot_ids: list[int]) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {pid: [] for pid in plot_ids}
    if plot_ids:
        rows = session.execute(
            select(DevicePlotAssignment.plot_id, DevicePlotAssignment.device_id)
            .where(DevicePlotAssignment.plot_id.in_(plot_ids), DevicePlotAssignment.unassigned_at.is_(None))
            .order_by(DevicePlotAssignment.device_id)
        )
        for plot_id, device_id in rows:
            out[plot_id].append(device_id)
    return out


def _plot_out(plot: Plot, device_ids: list[str]) -> PlotOut:
    return PlotOut(
        plot_id=plot.id,
        name=plot.name,
        boundary=plot.boundary,
        area_m2=round(plot.area_m2, 2),
        area_rai=round(plot.area_m2 / 1600.0, 4),
        area_thai=_thai(plot.area_m2),
        centroid=LonLat(lon=plot.centroid_lon, lat=plot.centroid_lat),
        bbox=[plot.min_lon, plot.min_lat, plot.max_lon, plot.max_lat],
        vertex_count=plot.vertex_count,
        device_ids=device_ids,
        created_at=plot.created_at,
        updated_at=plot.updated_at,
    )


@router.post("/validate", response_model=ValidateOut)
def validate(body: ValidateIn, user: User = Depends(current_user)) -> ValidateOut:
    """Check a boundary without saving it (the editor's live feedback uses the same rules)."""
    try:
        info = validate_polygon(body.boundary)
    except GeometryError as exc:
        return ValidateOut(valid=False, error_code=exc.code, error=exc.message)
    return ValidateOut(
        valid=True,
        area_m2=round(info.area_m2, 2),
        area_rai=round(info.area_rai, 4),
        area_thai=_thai(info.area_m2),
        vertex_count=info.vertex_count,
        boundary=info.geojson(),
    )


@router.post("", response_model=PlotOut, status_code=status.HTTP_201_CREATED)
def create_plot(body: PlotIn, user: User = Depends(current_user), session: Session = Depends(get_session)):
    """Create a plot from a drawn polygon, optionally assigning a device to it in the same step."""
    info = _geometry(body.boundary)
    device = None
    if body.device_id is not None:
        device = get_owned_device(session, user, body.device_id)
        if device.kind not in ASSIGNABLE_KINDS:
            raise HTTPException(status.HTTP_409_CONFLICT, f"a {device.kind} device is not assigned to plots")
    plot = Plot(owner_user_id=user.id, name=body.name.strip())
    _apply_geometry(plot, info)
    session.add(plot)
    session.flush()
    if device is not None:
        assign_to_plot(session, device, plot, user, datetime.now(timezone.utc))
    session.commit()
    return _plot_out(plot, [device.device_id] if device is not None else [])


@router.get("", response_model=list[PlotOut])
def list_plots(user: User = Depends(current_user), session: Session = Depends(get_session)):
    plots = list(
        session.scalars(
            select(Plot).where(Plot.owner_user_id == user.id, Plot.archived_at.is_(None)).order_by(Plot.id)
        )
    )
    devices = _current_device_ids(session, [p.id for p in plots])
    return [_plot_out(p, devices[p.id]) for p in plots]


@router.get("/{plot_id}", response_model=PlotDetailOut)
def get_plot(plot_id: int, user: User = Depends(current_user), session: Session = Depends(get_session)):
    """The plot with the devices in it now and their latest readings."""
    plot = get_owned_plot(session, user, plot_id)
    device_ids = _current_device_ids(session, [plot.id])[plot.id]
    devices = list(session.scalars(select(Device).where(Device.device_id.in_(device_ids)).order_by(Device.device_id)))
    return {**_plot_out(plot, device_ids).model_dump(), "devices": devices_with_latest(session, user, devices)}


@router.patch("/{plot_id}", response_model=PlotOut)
def update_plot(
    plot_id: int, body: PlotPatchIn, user: User = Depends(current_user), session: Session = Depends(get_session)
):
    """Rename or redraw. Redrawing keeps the plot id, its devices and their history."""
    plot = get_owned_plot(session, user, plot_id)
    if body.boundary is not None:
        _apply_geometry(plot, _geometry(body.boundary))
    if body.name is not None:
        plot.name = body.name.strip()
    plot.updated_at = datetime.now(timezone.utc)
    session.commit()
    return _plot_out(plot, _current_device_ids(session, [plot.id])[plot.id])


@router.delete("/{plot_id}", status_code=status.HTTP_204_NO_CONTENT)
def archive_plot(plot_id: int, user: User = Depends(current_user), session: Session = Depends(get_session)) -> None:
    """Archive (not delete): devices become unassigned; past intervals and readings stay."""
    plot = get_owned_plot(session, user, plot_id)
    now = datetime.now(timezone.utc)
    for assignment in session.scalars(
        select(DevicePlotAssignment).where(
            DevicePlotAssignment.plot_id == plot.id, DevicePlotAssignment.unassigned_at.is_(None)
        )
    ):
        assignment.unassigned_at = now
    plot.archived_at = now
    session.commit()


@router.get("/{plot_id}/readings", response_model=PlotReadingsOut)
def plot_readings(
    plot_id: int,
    sensor_type: str | None = Query(None),
    from_: datetime | None = Query(None, alias="from"),
    to: datetime | None = Query(None),
    limit: int = Query(HISTORY_DEFAULT_LIMIT, ge=1, le=HISTORY_MAX_LIMIT),
    user: User = Depends(current_user),
    session: Session = Depends(get_session),
):
    """Readings measured while a device was in this plot (by measured_at), oldest first.

    A device moved to another plot keeps its earlier readings here and new ones go to the new plot.
    """
    check_sensor_type(sensor_type)
    check_time_range(from_, to)
    plot = get_owned_plot(session, user, plot_id)
    a = DevicePlotAssignment
    stmt = (
        select(SensorReading)
        .join(a, and_(a.device_id == SensorReading.device_id, a.plot_id == plot.id))
        .where(
            SensorReading.measured_at >= a.assigned_at,
            or_(a.unassigned_at.is_(None), SensorReading.measured_at < a.unassigned_at),
        )
    )
    if sensor_type is not None:
        stmt = stmt.where(SensorReading.sensor_type == sensor_type)
    if from_ is not None:
        stmt = stmt.where(SensorReading.measured_at >= from_)
    if to is not None:
        stmt = stmt.where(SensorReading.measured_at < to)
    stmt = stmt.order_by(SensorReading.measured_at.desc(), SensorReading.id.desc()).limit(limit + 1)
    rows = list(session.scalars(stmt))
    readings = [PlotReadingOut.model_validate(r, from_attributes=True) for r in reversed(rows[:limit])]
    return PlotReadingsOut(
        plot_id=plot.id,
        sensor_type=sensor_type,
        limit=limit,
        count=len(readings),
        truncated=len(rows) > limit,
        readings=readings,
    )
