"""ORM models. Schema changes must go through an Alembic migration in migrations/versions.

Device-first model (migration 0002): a device belongs to a user, not to a farm or plot. Plot assignment
is optional and kept as a history of time intervals, so readings are attributed to the plot the device
was in when they were measured. There is no farm table yet; plots stand on their own.
"""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


# ---------- users ----------
class User(Base):
    """An AgriTwin account. Created with `python -m app.cli create-user` (the owner types the password)."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)  # stored lower-case
    display_name: Mapped[str | None] = mapped_column(String(128))
    password_hash: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UserSession(Base):
    """Opaque bearer token; only its SHA-256 is stored."""

    __tablename__ = "user_sessions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ---------- devices ----------
DEVICE_KINDS = ("field_node", "camera", "npk_portable", "simulated")
LIFECYCLE_STATES = ("unclaimed", "provisioning", "registered", "disabled")


class Device(Base):
    """One physical (or simulated) device with its own identity.

    lifecycle_state: unclaimed (in the registry, nobody owns it) -> provisioning (claimed, not connected
    yet) -> registered (has sent authenticated data) -> disabled (credentials revoked). Connectivity
    (online/offline) and plot assignment are separate and computed, never stored in this field.
    """

    __tablename__ = "devices"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('field_node', 'camera', 'npk_portable', 'simulated')", name="ck_devices_kind"
        ),
        CheckConstraint(
            "lifecycle_state IN ('unclaimed', 'provisioning', 'registered', 'disabled')",
            name="ck_devices_lifecycle_state",
        ),
        CheckConstraint(
            "reported_state IS NULL OR reported_state IN ('online', 'offline')", name="ck_devices_reported_state"
        ),
        Index("ix_devices_owner", "owner_user_id"),
    )

    device_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    display_name: Mapped[str | None] = mapped_column(String(128))
    kind: Mapped[str] = mapped_column(String(16), server_default="field_node")
    owner_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    lifecycle_state: Mapped[str] = mapped_column(String(16), server_default="registered")
    registered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    claim_code_hash: Mapped[str | None] = mapped_column(Text)
    claim_failed_attempts: Mapped[int] = mapped_column(Integer, server_default="0")
    claim_locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Mosquitto password-file hash ($7$ PBKDF2-SHA512) of the device's MQTT password. Never the password.
    mqtt_password_hash: Mapped[str | None] = mapped_column(Text)
    credential_version: Mapped[int] = mapped_column(Integer, server_default="0")
    credential_issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Connectivity facts (NULL until the device has connected).
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_source: Mapped[str | None] = mapped_column(String(16))
    reported_state: Mapped[str | None] = mapped_column(String(16))  # from the status topic / LWT
    reported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fw_version: Mapped[str | None] = mapped_column(String(32))


# ---------- telemetry ----------
class TelemetryMessage(Base):
    """One accepted MQTT message (provenance + raw payload)."""

    __tablename__ = "telemetry_messages"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    message_id: Mapped[str] = mapped_column(String(128), unique=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.device_id"))
    schema_version: Mapped[str] = mapped_column(String(8))
    source: Mapped[str] = mapped_column(String(16))
    seq: Mapped[int | None] = mapped_column(BigInteger)
    measured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    topic: Mapped[str] = mapped_column(Text)
    raw: Mapped[dict] = mapped_column(JSONB)


class SensorReading(Base):
    __tablename__ = "sensor_readings"
    __table_args__ = (
        CheckConstraint("quality IN ('ok', 'suspect')", name="ck_sensor_readings_quality"),
        Index("ix_sensor_readings_latest", "device_id", "sensor_type", "measured_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    message_pk: Mapped[int] = mapped_column(ForeignKey("telemetry_messages.id", ondelete="CASCADE"))
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.device_id"))
    sensor_type: Mapped[str] = mapped_column(String(32))
    value: Mapped[float] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(String(16))
    quality: Mapped[str] = mapped_column(String(16))
    source: Mapped[str] = mapped_column(String(16))
    measured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class IngestReject(Base):
    """Quarantine: messages that failed validation. Never shown on the dashboard."""

    __tablename__ = "ingest_rejects"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    topic: Mapped[str] = mapped_column(Text)
    payload: Mapped[str] = mapped_column(Text)
    error: Mapped[str] = mapped_column(Text)


# ---------- plots ----------
class Plot(Base):
    """A field boundary drawn by its owner. `boundary` is a GeoJSON Polygon in WGS84 (EPSG:4326),
    [longitude, latitude] order, one closed counter-clockwise exterior ring, no holes."""

    __tablename__ = "plots"
    __table_args__ = (
        CheckConstraint("area_m2 > 0", name="ck_plots_area_positive"),
        Index("ix_plots_owner", "owner_user_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    owner_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    name: Mapped[str] = mapped_column(String(128))
    boundary: Mapped[dict] = mapped_column(JSONB)
    area_m2: Mapped[float] = mapped_column(Float)
    centroid_lon: Mapped[float] = mapped_column(Float)
    centroid_lat: Mapped[float] = mapped_column(Float)
    min_lon: Mapped[float] = mapped_column(Float)
    min_lat: Mapped[float] = mapped_column(Float)
    max_lon: Mapped[float] = mapped_column(Float)
    max_lat: Mapped[float] = mapped_column(Float)
    vertex_count: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DevicePlotAssignment(Base):
    """Device in a plot during [assigned_at, unassigned_at). At most one open interval per device."""

    __tablename__ = "device_plot_assignments"
    __table_args__ = (
        CheckConstraint(
            "unassigned_at IS NULL OR unassigned_at >= assigned_at", name="ck_device_plot_assignments_interval"
        ),
        Index(
            "uq_device_plot_assignments_open",
            "device_id",
            unique=True,
            postgresql_where=text("unassigned_at IS NULL"),
        ),
        Index("ix_device_plot_assignments_plot", "plot_id", "assigned_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.device_id"))
    plot_id: Mapped[int] = mapped_column(ForeignKey("plots.id"))
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    unassigned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    assigned_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


# ---------- portable NPK ----------
class NpkMeasurement(Base):
    """One soil measurement from a portable NPK device, uploaded after the fact (offline-first).

    `readings` keeps every parameter with the unit the device reported; units are not converted.
    `measurement_id` comes from the device, so a retried upload is recognised as a duplicate.
    """

    __tablename__ = "npk_measurements"
    __table_args__ = (
        UniqueConstraint("device_id", "measurement_id", name="uq_npk_measurements_device_measurement"),
        CheckConstraint("(latitude IS NULL) = (longitude IS NULL)", name="ck_npk_measurements_lat_lon_pair"),
        CheckConstraint("latitude IS NULL OR latitude BETWEEN -90 AND 90", name="ck_npk_measurements_latitude"),
        CheckConstraint(
            "longitude IS NULL OR longitude BETWEEN -180 AND 180", name="ck_npk_measurements_longitude"
        ),
        CheckConstraint(
            "location_source IS NULL OR location_source IN ('device_gnss', 'phone_gps', 'manual')",
            name="ck_npk_measurements_location_source",
        ),
        CheckConstraint(
            "synced_via IN ('app_ble', 'field_node_mqtt', 'manual_upload')", name="ck_npk_measurements_synced_via"
        ),
        Index("ix_npk_measurements_owner_measured", "owner_user_id", "measured_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.device_id"))
    measurement_id: Mapped[str] = mapped_column(String(128))
    owner_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    measured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    readings: Mapped[list] = mapped_column(JSONB)
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    location_accuracy_m: Mapped[float | None] = mapped_column(Float)
    location_source: Mapped[str | None] = mapped_column(String(16))
    location_acquired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    plot_id: Mapped[int | None] = mapped_column(ForeignKey("plots.id"))
    content_hash: Mapped[str] = mapped_column(String(64))
    synced_via: Mapped[str] = mapped_column(String(24))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    raw: Mapped[dict] = mapped_column(JSONB)


# ---------- cameras ----------
class CameraConfig(Base):
    """Connection metadata of an RTSP/ONVIF camera on a plot network. Credentials are NOT stored here
    (see app/camera_secrets.py); `host` must be a private address reachable through the VPN."""

    __tablename__ = "camera_configs"
    __table_args__ = (
        CheckConstraint("rtsp_port BETWEEN 1 AND 65535", name="ck_camera_configs_rtsp_port"),
        CheckConstraint("onvif_port BETWEEN 1 AND 65535", name="ck_camera_configs_onvif_port"),
    )

    device_id: Mapped[str] = mapped_column(ForeignKey("devices.device_id", ondelete="CASCADE"), primary_key=True)
    vendor: Mapped[str | None] = mapped_column(String(32))
    model: Mapped[str | None] = mapped_column(String(64))
    host: Mapped[str] = mapped_column(String(255))
    rtsp_port: Mapped[int] = mapped_column(Integer, server_default="554")
    onvif_port: Mapped[int] = mapped_column(Integer, server_default="2020")
    main_stream_path: Mapped[str] = mapped_column(String(128), server_default="/stream1")
    sub_stream_path: Mapped[str] = mapped_column(String(128), server_default="/stream2")
    media_path: Mapped[str] = mapped_column(String(80), unique=True)
    ptz_supported: Mapped[bool | None] = mapped_column(Boolean)
    last_probe_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_probe_result: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
