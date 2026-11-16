"""Device data contract v1.0: MQTT topics and payloads.

This module is the single source of truth for the telemetry payload, the device status payload and
the application-level acknowledgement the server sends back after storing a message.
Docs: docs/DATA_CONTRACT.md. JSON Schemas: contracts/*.schema.json
(regenerate with: cd backend; python -m app.contract --write)
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SCHEMA_VERSION = "1.0"

# Max allowed clock skew into the future. Older timestamps are accepted
# (a device flushes its offline buffer after a cellular or VPN outage).
MAX_FUTURE_SKEW = timedelta(minutes=5)

DEVICE_ID_PATTERN = r"^[a-z0-9][a-z0-9_-]{1,63}$"

# MQTT usernames of devices are their device_id; this prefix is kept for service accounts
# (e.g. the backend's own MQTT user), so no device may be registered with it.
RESERVED_DEVICE_ID_PREFIX = "agritwin-"


@dataclass(frozen=True)
class SensorSpec:
    unit: str
    plausible_min: float
    plausible_max: float


# Sensor catalog v1. One fixed unit per sensor type; the server rejects any other unit.
# Values outside the plausible range are stored with quality="suspect" (not rejected).
SENSOR_CATALOG: dict[str, SensorSpec] = {
    "air_temperature": SensorSpec("°C", -10, 60),
    "air_humidity": SensorSpec("%RH", 0, 100),
    "soil_temperature": SensorSpec("°C", -10, 70),
    "soil_moisture": SensorSpec("%", 0, 100),
    "rainfall": SensorSpec("mm", 0, 500),
    "wind_speed": SensorSpec("m/s", 0, 60),
}

# Owner decision DEC-1 (16 Nov 2026): data from a real ESP32 is "device"; "test" is for simulated data only.
# "device" = real data from an authenticated field node over direct MQTT (gatewayless architecture),
#            bench tests included: test data from real hardware is kept apart by the topic env and database.
# "gateway" = the same meaning in the legacy LoRa design (kept so stored data and old senders stay valid).
# "simulator" / "test" = simulated data, never real field data; the app labels it "ข้อมูลจำลอง" (AGENTS.md rule 4).
# ingest.py accepts REAL_SOURCES only from field nodes and SIMULATED_SOURCES only from simulated devices.
Source = Literal["simulator", "gateway", "test", "device"]
REAL_SOURCES = frozenset({"device", "gateway"})
SIMULATED_SOURCES = frozenset({"simulator", "test"})
Quality = Literal["ok", "suspect"]


class Reading(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sensor_type: str = Field(description="Key from the sensor catalog, e.g. soil_moisture")
    value: float
    unit: str

    @field_validator("value")
    @classmethod
    def _finite(cls, v: float) -> float:
        if not math.isfinite(v):
            raise ValueError("value must be a finite number")
        return v

    @model_validator(mode="after")
    def _check_catalog(self) -> "Reading":
        spec = SENSOR_CATALOG.get(self.sensor_type)
        if spec is None:
            raise ValueError(
                f"unknown sensor_type '{self.sensor_type}'; allowed: {sorted(SENSOR_CATALOG)}"
            )
        if self.unit != spec.unit:
            raise ValueError(
                f"unit '{self.unit}' not allowed for {self.sensor_type}; expected '{spec.unit}'"
            )
        return self

    def quality(self) -> Quality:
        spec = SENSOR_CATALOG[self.sensor_type]
        return "ok" if spec.plausible_min <= self.value <= spec.plausible_max else "suspect"


class TelemetryV1(BaseModel):
    """Payload published to agritwin/{env}/devices/{device_id}/telemetry."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0"]
    message_id: str = Field(min_length=1, max_length=128, description="Idempotency key, unique per message")
    device_id: str = Field(pattern=DEVICE_ID_PATTERN)
    seq: int | None = Field(default=None, ge=0, description="Node frame counter, optional")
    ts: datetime = Field(description="Measurement time, ISO 8601 with timezone (UTC recommended)")
    source: Source
    readings: list[Reading] = Field(min_length=1, max_length=32)

    @field_validator("ts")
    @classmethod
    def _aware_and_not_future(cls, v: datetime) -> datetime:
        if v.tzinfo is None or v.utcoffset() is None:
            raise ValueError("ts must include a timezone, e.g. 2026-11-09T13:30:00Z")
        if v - datetime.now(timezone.utc) > MAX_FUTURE_SKEW:
            raise ValueError("ts is more than 5 minutes in the future (check the device clock)")
        return v.astimezone(timezone.utc)

    @model_validator(mode="after")
    def _unique_sensor_types(self) -> "TelemetryV1":
        types = [r.sensor_type for r in self.readings]
        if len(types) != len(set(types)):
            raise ValueError("each sensor_type may appear only once per message")
        return self


class StatusV1(BaseModel):
    """Payload published (retained) to agritwin/{env}/devices/{device_id}/status, also used as the LWT."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0"]
    device_id: str = Field(pattern=DEVICE_ID_PATTERN)
    state: Literal["online", "offline"]
    ts: datetime | None = Field(default=None, description="Device time of the report; absent in the LWT")
    fw_version: str | None = Field(default=None, max_length=32)
    boot_id: int | None = Field(default=None, ge=0)
    wifi_rssi_dbm: int | None = Field(default=None, ge=-127, le=0)
    buffered: int | None = Field(default=None, ge=0, description="Readings waiting in the offline buffer")

    @field_validator("ts")
    @classmethod
    def _aware(cls, v: datetime | None) -> datetime | None:
        if v is not None and (v.tzinfo is None or v.utcoffset() is None):
            raise ValueError("ts must include a timezone")
        return v.astimezone(timezone.utc) if v is not None else None


class AckV1(BaseModel):
    """Server -> device on agritwin/{env}/devices/{device_id}/ack, sent only after the database commit.

    MQTT PUBACK (QoS 1) only means the broker has the message; this ack means it is stored (or was
    already stored). A device deletes a buffered reading only after outcome "accepted" or "duplicate".
    """

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0"]
    message_id: str = Field(min_length=1, max_length=128)
    outcome: Literal["accepted", "duplicate", "rejected"]
    received_at: datetime
    error_code: str | None = Field(default=None, max_length=64)


CHANNELS = ("telemetry", "status", "commands", "ack")


def device_topic(env: str, device_id: str, channel: str) -> str:
    if channel not in CHANNELS:
        raise ValueError(f"unknown channel {channel}")
    return f"agritwin/{env}/devices/{device_id}/{channel}"


def telemetry_topic(env: str, device_id: str) -> str:
    return device_topic(env, device_id, "telemetry")


def telemetry_subscription(env: str) -> str:
    return f"agritwin/{env}/devices/+/telemetry"


def status_subscription(env: str) -> str:
    return f"agritwin/{env}/devices/+/status"


def parse_device_topic(topic: str) -> tuple[str, str, str] | None:
    """(env, device_id, channel) for agritwin/{env}/devices/{device_id}/{channel}, else None."""
    parts = topic.split("/")
    if len(parts) == 5 and parts[0] == "agritwin" and parts[2] == "devices" and parts[4] in CHANNELS:
        return parts[1], parts[3], parts[4]
    return None


def device_id_from_topic(topic: str) -> str | None:
    parsed = parse_device_topic(topic)
    return parsed[1] if parsed and parsed[2] == "telemetry" else None


# Committed JSON Schemas for the firmware team.
CONTRACTS_DIR = Path(__file__).resolve().parents[2] / "contracts"
SCHEMA_PATH = CONTRACTS_DIR / "telemetry.v1.schema.json"
EXTRA_SCHEMAS = {"device-status.v1.schema.json": StatusV1, "device-ack.v1.schema.json": AckV1}


def schema_json(model: type[BaseModel] = TelemetryV1) -> str:
    """JSON Schema text as committed: 2-space indent, non-ASCII kept, trailing newline."""
    return json.dumps(model.model_json_schema(), indent=2, ensure_ascii=False) + "\n"


def write_schema(path: Path = SCHEMA_PATH, model: type[BaseModel] = TelemetryV1) -> bool:
    """Write the schema as UTF-8 without BOM, LF line endings. Return True if the file changed.

    Use this instead of shell redirection: Windows PowerShell 5.1 re-encodes redirected output
    as UTF-16 (or UTF-8 with a BOM), which json.loads cannot read.
    """
    text = schema_json(model)
    if path.exists() and path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n") == text:
        return False
    path.write_text(text, encoding="utf-8", newline="\n")
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        prog="python -m app.contract",
        description="Print the telemetry v1 JSON Schema, or write all schemas to contracts/.",
    )
    parser.add_argument("--write", action="store_true", help="write contracts/*.schema.json (UTF-8, no BOM, LF)")
    if parser.parse_args().write:
        targets = [(SCHEMA_PATH, TelemetryV1)] + [(CONTRACTS_DIR / n, m) for n, m in EXTRA_SCHEMAS.items()]
        for path, model in targets:
            changed = write_schema(path, model)
            print(("updated: " if changed else "already up to date: ") + str(path))
    else:
        sys.stdout.write(schema_json())
