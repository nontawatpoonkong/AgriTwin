"""Portable NPK device: idempotent upload of measurements captured offline (docs/NPK_OFFLINE_SYNC.md).

The app (or, later, a field node) uploads the device's stored records in batches. The response is
sent after the database commit and is the application-level acknowledgement: the device may mark a
record as synced only when its outcome is "accepted" or "duplicate". A record may have no plot and
no location; a plot can be attached later.
"""

from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .access import get_owned_device, get_owned_plot
from .auth import current_user
from .contract import DEVICE_ID_PATTERN, MAX_FUTURE_SKEW
from .db import get_session
from .models import NpkMeasurement, Plot, User

router = APIRouter(prefix="/api/v1/npk", tags=["npk"])

NPK_PARAMETERS = ("nitrogen", "phosphorus", "potassium", "ec", "ph")
MAX_BATCH = 500


def _aware_utc(v: datetime | None, field: str) -> datetime | None:
    if v is None:
        return None
    if v.tzinfo is None or v.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return v.astimezone(timezone.utc)


class NpkReadingIn(BaseModel):
    """One parameter as the device reported it. The unit is stored as given (never converted)."""

    model_config = ConfigDict(extra="forbid")

    parameter: Literal["nitrogen", "phosphorus", "potassium", "ec", "ph"]
    value: float
    unit: str = Field(min_length=1, max_length=16, description="Unit from the sensor documentation")
    raw_value: float | None = Field(default=None, description="Raw sensor value before scaling, if any")

    @field_validator("value", "raw_value")
    @classmethod
    def _finite(cls, v: float | None) -> float | None:
        if v is not None and not math.isfinite(v):
            raise ValueError("must be a finite number")
        return v


class LocationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    accuracy_m: float | None = Field(default=None, ge=0)
    source: Literal["device_gnss", "phone_gps", "manual"]
    acquired_at: datetime | None = None

    @field_validator("acquired_at")
    @classmethod
    def _tz(cls, v: datetime | None) -> datetime | None:
        return _aware_utc(v, "acquired_at")


class NpkMeasurementIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    measurement_id: str = Field(min_length=1, max_length=128)
    measured_at: datetime
    readings: list[NpkReadingIn] = Field(min_length=1, max_length=len(NPK_PARAMETERS))
    location: LocationIn | None = None
    plot_id: int | None = None

    @field_validator("measured_at")
    @classmethod
    def _measured(cls, v: datetime) -> datetime:
        v = _aware_utc(v, "measured_at")
        if v - datetime.now(timezone.utc) > MAX_FUTURE_SKEW:
            raise ValueError("measured_at is more than 5 minutes in the future (check the device clock)")
        return v

    @model_validator(mode="after")
    def _unique_parameters(self) -> "NpkMeasurementIn":
        names = [r.parameter for r in self.readings]
        if len(names) != len(set(names)):
            raise ValueError("each parameter may appear only once per measurement")
        return self

    def content_hash(self) -> str:
        """Hash of what was measured (not the plot, which may be attached later)."""
        data = self.model_dump(mode="json", exclude={"plot_id"})
        return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class NpkBatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_id: str = Field(pattern=DEVICE_ID_PATTERN)
    synced_via: Literal["app_ble", "field_node_mqtt", "manual_upload"]
    measurements: list[NpkMeasurementIn] = Field(min_length=1, max_length=MAX_BATCH)


Outcome = Literal["accepted", "duplicate", "conflict", "rejected"]


class ItemResult(BaseModel):
    measurement_id: str
    outcome: Outcome
    error: str | None = None


class BatchOut(BaseModel):
    device_id: str
    received_at: datetime
    accepted: int
    duplicate: int
    conflict: int
    rejected: int
    results: list[ItemResult]


class NpkMeasurementOut(BaseModel):
    id: int
    device_id: str
    measurement_id: str
    measured_at: datetime
    readings: list[dict]
    latitude: float | None
    longitude: float | None
    location_accuracy_m: float | None
    location_source: str | None
    location_acquired_at: datetime | None
    plot_id: int | None
    synced_via: str
    received_at: datetime


class PlotLinkIn(BaseModel):
    plot_id: int | None


@router.post("/measurements/batch", response_model=BatchOut)
def upload_batch(body: NpkBatchIn, user: User = Depends(current_user), session: Session = Depends(get_session)):
    """Store new measurements; the same measurement_id again is "duplicate", with other content "conflict"."""
    device = get_owned_device(session, user, body.device_id)
    if device.kind != "npk_portable":
        raise HTTPException(status.HTTP_409_CONFLICT, "device is not a portable NPK device")
    if device.lifecycle_state == "disabled":
        raise HTTPException(status.HTTP_409_CONFLICT, "device is disabled")

    received_at = datetime.now(timezone.utc)
    ids = [m.measurement_id for m in body.measurements]
    stored = {
        row.measurement_id: row.content_hash
        for row in session.scalars(
            select(NpkMeasurement).where(
                NpkMeasurement.device_id == device.device_id, NpkMeasurement.measurement_id.in_(ids)
            )
        )
    }
    plot_ids = {m.plot_id for m in body.measurements if m.plot_id is not None}
    own_plots = (
        set(
            session.scalars(
                select(Plot.id).where(
                    Plot.id.in_(plot_ids), Plot.owner_user_id == user.id, Plot.archived_at.is_(None)
                )
            )
        )
        if plot_ids
        else set()
    )

    results: list[ItemResult] = []
    for m in body.measurements:
        digest = m.content_hash()
        if m.measurement_id in stored:
            outcome: Outcome = "duplicate" if stored[m.measurement_id] == digest else "conflict"
            error = None if outcome == "duplicate" else "same measurement_id with different content"
            results.append(ItemResult(measurement_id=m.measurement_id, outcome=outcome, error=error))
            continue
        if m.plot_id is not None and m.plot_id not in own_plots:
            results.append(ItemResult(measurement_id=m.measurement_id, outcome="rejected", error="plot not found"))
            continue
        loc = m.location
        inserted = session.execute(
            insert(NpkMeasurement)
            .values(
                device_id=device.device_id,
                measurement_id=m.measurement_id,
                owner_user_id=user.id,
                measured_at=m.measured_at,
                readings=[r.model_dump(mode="json", exclude_none=True) for r in m.readings],
                latitude=loc.latitude if loc else None,
                longitude=loc.longitude if loc else None,
                location_accuracy_m=loc.accuracy_m if loc else None,
                location_source=loc.source if loc else None,
                location_acquired_at=loc.acquired_at if loc else None,
                plot_id=m.plot_id,
                content_hash=digest,
                synced_via=body.synced_via,
                received_at=received_at,
                raw=m.model_dump(mode="json"),
            )
            .on_conflict_do_nothing(constraint="uq_npk_measurements_device_measurement")
            .returning(NpkMeasurement.id)
        ).scalar_one_or_none()
        if inserted is None:  # stored concurrently by another upload of the same batch
            existing_hash = session.scalar(
                select(NpkMeasurement.content_hash).where(
                    NpkMeasurement.device_id == device.device_id,
                    NpkMeasurement.measurement_id == m.measurement_id,
                )
            )
            outcome: Outcome = "duplicate" if existing_hash == digest else "conflict"
            error = None if outcome == "duplicate" else "same measurement_id with different content"
            if existing_hash is not None:
                stored[m.measurement_id] = existing_hash
            results.append(ItemResult(measurement_id=m.measurement_id, outcome=outcome, error=error))
        else:
            stored[m.measurement_id] = digest
            results.append(ItemResult(measurement_id=m.measurement_id, outcome="accepted"))
    session.commit()  # the response below is the acknowledgement: everything "accepted" is now durable
    counts = {k: sum(1 for r in results if r.outcome == k) for k in ("accepted", "duplicate", "conflict", "rejected")}
    return BatchOut(device_id=device.device_id, received_at=received_at, results=results, **counts)


@router.get("/measurements", response_model=list[NpkMeasurementOut])
def list_measurements(
    device_id: str | None = Query(None),
    plot_id: int | None = Query(None),
    limit: int = Query(200, ge=1, le=1000),
    user: User = Depends(current_user),
    session: Session = Depends(get_session),
):
    stmt = select(NpkMeasurement).where(NpkMeasurement.owner_user_id == user.id)
    if device_id is not None:
        stmt = stmt.where(NpkMeasurement.device_id == device_id)
    if plot_id is not None:
        stmt = stmt.where(NpkMeasurement.plot_id == plot_id)
    rows = session.scalars(stmt.order_by(NpkMeasurement.measured_at.desc(), NpkMeasurement.id.desc()).limit(limit))
    return [NpkMeasurementOut.model_validate(r, from_attributes=True) for r in rows]


@router.patch("/measurements/{measurement_pk}", response_model=NpkMeasurementOut)
def link_plot(
    measurement_pk: int, body: PlotLinkIn, user: User = Depends(current_user), session: Session = Depends(get_session)
):
    """Attach a stored measurement to a plot (or detach it) after the fact."""
    row = session.get(NpkMeasurement, measurement_pk)
    if row is None or row.owner_user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"measurement {measurement_pk} not found")
    row.plot_id = get_owned_plot(session, user, body.plot_id).id if body.plot_id is not None else None
    session.commit()
    return NpkMeasurementOut.model_validate(row, from_attributes=True)
