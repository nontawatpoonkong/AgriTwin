"""Validate and store one device message. Transport-agnostic (used by the MQTT worker and tests).

Telemetry needs no farm and no plot: a device that is not assigned to any plot is stored normally.
Who may send what:
- a registered field node (claimed, not disabled) may send source "device" (or legacy "gateway")
- a device id the registry does not know is rejected, except simulator/test data in development
  (ALLOW_SIMULATED_AUTOREGISTER), which registers an unowned "simulated" device as before
The broker's ACL already guarantees that only the device's own credentials can publish on its topic
(docs/DEVICE_PROVISIONING.md); this module adds the registry checks behind it.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal

from pydantic import ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .config import get_settings
from .contract import (
    REAL_SOURCES,
    SIMULATED_SOURCES,
    AckV1,
    StatusV1,
    TelemetryV1,
    device_id_from_topic,
    parse_device_topic,
)
from .models import Device, IngestReject, SensorReading, TelemetryMessage

log = logging.getLogger(__name__)

MAX_STORED_PAYLOAD_CHARS = 10_000

Outcome = Literal["accepted", "duplicate", "rejected"]


@dataclass
class IngestResult:
    outcome: Outcome
    message_id: str | None = None
    error: str | None = None
    error_code: str | None = None
    device_id: str | None = None

    def ack(self, received_at: datetime | None = None) -> AckV1 | None:
        """Application-level ack for the device, or None when the message had no usable message_id."""
        if self.message_id is None:
            return None
        return AckV1(
            schema_version="1.0",
            message_id=self.message_id,
            outcome=self.outcome,
            received_at=received_at or datetime.now(timezone.utc),
            error_code=self.error_code,
        )


def _format_validation_error(exc: ValidationError) -> str:
    parts = []
    for err in exc.errors():
        loc = ".".join(str(p) for p in err["loc"]) or "(root)"
        parts.append(f"{loc}: {err['msg']}")
    return "; ".join(parts)


def _reject(
    session: Session,
    topic: str,
    raw_text: str,
    code: str,
    error: str,
    *,
    message_id: str | None = None,
    device_id: str | None = None,
) -> IngestResult:
    session.rollback()
    session.add(IngestReject(topic=topic, payload=raw_text[:MAX_STORED_PAYLOAD_CHARS], error=f"{code}: {error}"))
    session.commit()
    log.warning("rejected message on %s: %s: %s", topic, code, error)
    return IngestResult("rejected", message_id=message_id, error=error, error_code=code, device_id=device_id)


def _authorize(session: Session, msg: TelemetryV1) -> tuple[str, str] | None:
    """(code, reason) when the registry does not allow this message, else None.

    Creates the simulated device for development simulator/test data when allowed.
    """
    # Serialize registry changes (especially disable) with the authorization and insert.
    device = session.get(Device, msg.device_id, with_for_update=True)
    if device is None:
        if msg.source in SIMULATED_SOURCES and get_settings().allow_simulated_autoregister:
            session.execute(
                insert(Device)
                .values(
                    device_id=msg.device_id,
                    kind="simulated",
                    lifecycle_state="registered",
                    last_source=msg.source,
                )
                .on_conflict_do_nothing(index_elements=[Device.device_id])
            )
            # A concurrent registration can win the insert. Re-read and authorize its
            # actual kind/lifecycle rather than assuming our simulated insert succeeded.
            device = session.get(Device, msg.device_id, with_for_update=True, populate_existing=True)
            if device is None:
                return "device_not_registered", f"device '{msg.device_id}' is not in the device registry"
        else:
            return "device_not_registered", f"device '{msg.device_id}' is not in the device registry"
    if device.lifecycle_state == "disabled":
        return "device_disabled", f"device '{msg.device_id}' is disabled"
    if device.lifecycle_state == "unclaimed" or (device.kind != "simulated" and device.owner_user_id is None):
        return "device_not_claimed", f"device '{msg.device_id}' has not been claimed by a user"
    allowed = SIMULATED_SOURCES if device.kind == "simulated" else REAL_SOURCES if device.kind == "field_node" else set()
    if msg.source not in allowed:
        return "source_not_allowed", f"source '{msg.source}' is not allowed for a {device.kind} device"
    return None


def ingest_message(session: Session, topic: str, payload: bytes | str) -> IngestResult:
    raw_text = payload.decode("utf-8", errors="replace") if isinstance(payload, bytes) else payload

    # 1) Parse + validate against contract v1
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        return _reject(session, topic, raw_text, "invalid_json", f"invalid JSON: {exc.msg}")
    message_id = data.get("message_id") if isinstance(data, dict) and isinstance(data.get("message_id"), str) else None
    try:
        msg = TelemetryV1.model_validate(data)
    except ValidationError as exc:
        return _reject(session, topic, raw_text, "invalid_payload", _format_validation_error(exc), message_id=message_id)

    topic_device = device_id_from_topic(topic)
    if topic_device != msg.device_id:
        return _reject(
            session,
            topic,
            raw_text,
            "topic_mismatch",
            f"device_id '{msg.device_id}' does not match topic device '{topic_device}'",
            message_id=msg.message_id,
        )

    # 2) Registry checks (no plot or farm involved)
    denied = _authorize(session, msg)
    if denied is not None:
        return _reject(session, topic, raw_text, *denied, message_id=msg.message_id, device_id=msg.device_id)

    # 3) Store (idempotent on message_id)
    message_pk = session.execute(
        insert(TelemetryMessage)
        .values(
            message_id=msg.message_id,
            device_id=msg.device_id,
            schema_version=msg.schema_version,
            source=msg.source,
            seq=msg.seq,
            measured_at=msg.ts,
            topic=topic,
            raw=data,
        )
        .on_conflict_do_nothing(index_elements=[TelemetryMessage.message_id])
        .returning(TelemetryMessage.id)
    ).scalar_one_or_none()

    if message_pk is None:
        session.rollback()
        existing = session.scalar(select(TelemetryMessage).where(TelemetryMessage.message_id == msg.message_id))
        if existing is None or existing.device_id != msg.device_id or existing.topic != topic or existing.raw != data:
            return _reject(
                session,
                topic,
                raw_text,
                "message_id_conflict",
                "message_id was already used for different telemetry",
                message_id=msg.message_id,
                device_id=msg.device_id,
            )
        log.info("duplicate message_id %s ignored", msg.message_id)
        return IngestResult("duplicate", message_id=msg.message_id, device_id=msg.device_id)

    session.add_all(
        SensorReading(
            message_pk=message_pk,
            device_id=msg.device_id,
            sensor_type=r.sensor_type,
            value=r.value,
            unit=r.unit,
            quality=r.quality(),
            source=msg.source,
            measured_at=msg.ts,
        )
        for r in msg.readings
    )
    session.execute(
        update(Device)
        .where(Device.device_id == msg.device_id)
        .values(
            last_seen_at=func.now(),
            first_seen_at=func.coalesce(Device.first_seen_at, func.now()),
            last_source=msg.source,
            # First authenticated data completes provisioning.
            lifecycle_state="registered",
        )
    )
    session.commit()
    return IngestResult("accepted", message_id=msg.message_id, device_id=msg.device_id)


def ingest_status(session: Session, topic: str, payload: bytes | str) -> IngestResult:
    """Device status (retained) or its LWT. Updates connectivity facts only; no readings."""
    raw_text = payload.decode("utf-8", errors="replace") if isinstance(payload, bytes) else payload
    parsed = parse_device_topic(topic)
    try:
        status = StatusV1.model_validate_json(raw_text)
    except ValidationError as exc:
        return _reject(session, topic, raw_text, "invalid_status", _format_validation_error(exc))
    if parsed is None or parsed[2] != "status" or parsed[1] != status.device_id:
        return _reject(session, topic, raw_text, "topic_mismatch", "status device_id does not match the topic")
    device = session.get(Device, status.device_id, with_for_update=True)
    if device is None or device.lifecycle_state in ("unclaimed", "disabled"):
        return _reject(session, topic, raw_text, "device_not_registered", "status from an unknown or disabled device")
    now = datetime.now(timezone.utc)
    device.reported_state = status.state
    device.reported_at = now
    if status.fw_version:
        device.fw_version = status.fw_version
    if status.state == "online":
        device.last_seen_at = now
        device.first_seen_at = device.first_seen_at or now
        if device.lifecycle_state == "provisioning":
            device.lifecycle_state = "registered"
    session.commit()
    return IngestResult("accepted", device_id=status.device_id)
