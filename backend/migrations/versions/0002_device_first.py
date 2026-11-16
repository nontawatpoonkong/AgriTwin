"""device-first: users, device registry and lifecycle, plots with polygon boundaries,
device-to-plot assignment history, portable NPK measurements, camera metadata

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-16

No existing table is dropped and no existing row is deleted:
- devices that already sent data keep their rows; simulator/test devices become kind 'simulated'
- telemetry_messages.seq becomes BIGINT (finding F-1: values above 2^31 - 1 could not be stored)

Downgrade drops the new tables and columns (their data is lost) and puts back the 0001 constraints.
Devices registered in the new registry that never connected get first/last_seen = registered_at and
last_source = 'unknown', because 0001 requires those columns. Downgrading seq back to INTEGER fails if
a stored seq is larger than 2^31 - 1.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    # ---- users and sessions ----
    op.create_table(
        "users",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("email", sa.String(254), nullable=False, unique=True),
        sa.Column("display_name", sa.String(128)),
        sa.Column("password_hash", sa.Text, nullable=False),
        sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("disabled_at", TS),
    )
    op.create_table(
        "user_sessions",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.BigInteger, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", TS, nullable=False),
        sa.Column("last_used_at", TS),
        sa.Column("revoked_at", TS),
    )
    op.create_index("ix_user_sessions_user_id", "user_sessions", ["user_id"])

    # ---- devices: registry, ownership and lifecycle (existing rows kept) ----
    op.add_column("devices", sa.Column("kind", sa.String(16), server_default="field_node", nullable=False))
    op.add_column("devices", sa.Column("owner_user_id", sa.BigInteger, sa.ForeignKey("users.id")))
    op.add_column(
        "devices", sa.Column("lifecycle_state", sa.String(16), server_default="registered", nullable=False)
    )
    op.add_column("devices", sa.Column("registered_at", TS, server_default=sa.func.now(), nullable=False))
    op.add_column("devices", sa.Column("claimed_at", TS))
    op.add_column("devices", sa.Column("claim_code_hash", sa.Text))
    op.add_column(
        "devices", sa.Column("claim_failed_attempts", sa.Integer, server_default="0", nullable=False)
    )
    op.add_column("devices", sa.Column("claim_locked_until", TS))
    op.add_column("devices", sa.Column("mqtt_password_hash", sa.Text))
    op.add_column("devices", sa.Column("credential_version", sa.Integer, server_default="0", nullable=False))
    op.add_column("devices", sa.Column("credential_issued_at", TS))
    op.add_column("devices", sa.Column("disabled_at", TS))
    op.add_column("devices", sa.Column("reported_state", sa.String(16)))
    op.add_column("devices", sa.Column("reported_at", TS))
    op.add_column("devices", sa.Column("fw_version", sa.String(32)))

    # Devices created by the old auto-registration: simulator/test data is not a field device.
    op.execute("UPDATE devices SET kind = 'simulated' WHERE last_source IN ('simulator', 'test')")
    op.execute("UPDATE devices SET registered_at = first_seen_at")

    # A registered device may never have connected, so these become nullable (no default).
    for column in ("first_seen_at", "last_seen_at"):
        op.alter_column("devices", column, existing_type=TS, nullable=True, server_default=None)
    op.alter_column("devices", "last_source", existing_type=sa.String(16), nullable=True)

    op.create_check_constraint(
        "ck_devices_kind", "devices", "kind IN ('field_node', 'camera', 'npk_portable', 'simulated')"
    )
    op.create_check_constraint(
        "ck_devices_lifecycle_state",
        "devices",
        "lifecycle_state IN ('unclaimed', 'provisioning', 'registered', 'disabled')",
    )
    op.create_check_constraint(
        "ck_devices_reported_state", "devices", "reported_state IS NULL OR reported_state IN ('online', 'offline')"
    )
    op.create_index("ix_devices_owner", "devices", ["owner_user_id"])

    # ---- telemetry: F-1 ----
    op.alter_column("telemetry_messages", "seq", existing_type=sa.Integer, type_=sa.BigInteger)

    # ---- plots and assignment history ----
    op.create_table(
        "plots",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("owner_user_id", sa.BigInteger, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("boundary", postgresql.JSONB, nullable=False),
        sa.Column("area_m2", sa.Float, nullable=False),
        sa.Column("centroid_lon", sa.Float, nullable=False),
        sa.Column("centroid_lat", sa.Float, nullable=False),
        sa.Column("min_lon", sa.Float, nullable=False),
        sa.Column("min_lat", sa.Float, nullable=False),
        sa.Column("max_lon", sa.Float, nullable=False),
        sa.Column("max_lat", sa.Float, nullable=False),
        sa.Column("vertex_count", sa.Integer, nullable=False),
        sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("archived_at", TS),
        sa.CheckConstraint("area_m2 > 0", name="ck_plots_area_positive"),
    )
    op.create_index("ix_plots_owner", "plots", ["owner_user_id"])
    op.create_table(
        "device_plot_assignments",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("device_id", sa.String(64), sa.ForeignKey("devices.device_id"), nullable=False),
        sa.Column("plot_id", sa.BigInteger, sa.ForeignKey("plots.id"), nullable=False),
        sa.Column("assigned_at", TS, nullable=False),
        sa.Column("unassigned_at", TS),
        sa.Column("assigned_by_user_id", sa.BigInteger, sa.ForeignKey("users.id")),
        sa.CheckConstraint(
            "unassigned_at IS NULL OR unassigned_at >= assigned_at", name="ck_device_plot_assignments_interval"
        ),
    )
    op.create_index(
        "uq_device_plot_assignments_open",
        "device_plot_assignments",
        ["device_id"],
        unique=True,
        postgresql_where=sa.text("unassigned_at IS NULL"),
    )
    op.create_index("ix_device_plot_assignments_plot", "device_plot_assignments", ["plot_id", "assigned_at"])

    # ---- portable NPK ----
    op.create_table(
        "npk_measurements",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("device_id", sa.String(64), sa.ForeignKey("devices.device_id"), nullable=False),
        sa.Column("measurement_id", sa.String(128), nullable=False),
        sa.Column("owner_user_id", sa.BigInteger, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("measured_at", TS, nullable=False),
        sa.Column("readings", postgresql.JSONB, nullable=False),
        sa.Column("latitude", sa.Float),
        sa.Column("longitude", sa.Float),
        sa.Column("location_accuracy_m", sa.Float),
        sa.Column("location_source", sa.String(16)),
        sa.Column("location_acquired_at", TS),
        sa.Column("plot_id", sa.BigInteger, sa.ForeignKey("plots.id")),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("synced_via", sa.String(24), nullable=False),
        sa.Column("received_at", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("raw", postgresql.JSONB, nullable=False),
        sa.UniqueConstraint("device_id", "measurement_id", name="uq_npk_measurements_device_measurement"),
        sa.CheckConstraint("(latitude IS NULL) = (longitude IS NULL)", name="ck_npk_measurements_lat_lon_pair"),
        sa.CheckConstraint("latitude IS NULL OR latitude BETWEEN -90 AND 90", name="ck_npk_measurements_latitude"),
        sa.CheckConstraint(
            "longitude IS NULL OR longitude BETWEEN -180 AND 180", name="ck_npk_measurements_longitude"
        ),
        sa.CheckConstraint(
            "location_source IS NULL OR location_source IN ('device_gnss', 'phone_gps', 'manual')",
            name="ck_npk_measurements_location_source",
        ),
        sa.CheckConstraint(
            "synced_via IN ('app_ble', 'field_node_mqtt', 'manual_upload')", name="ck_npk_measurements_synced_via"
        ),
    )
    op.create_index("ix_npk_measurements_owner_measured", "npk_measurements", ["owner_user_id", "measured_at"])

    # ---- cameras ----
    op.create_table(
        "camera_configs",
        sa.Column(
            "device_id",
            sa.String(64),
            sa.ForeignKey("devices.device_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("vendor", sa.String(32)),
        sa.Column("model", sa.String(64)),
        sa.Column("host", sa.String(255), nullable=False),
        sa.Column("rtsp_port", sa.Integer, server_default="554", nullable=False),
        sa.Column("onvif_port", sa.Integer, server_default="2020", nullable=False),
        sa.Column("main_stream_path", sa.String(128), server_default="/stream1", nullable=False),
        sa.Column("sub_stream_path", sa.String(128), server_default="/stream2", nullable=False),
        sa.Column("media_path", sa.String(80), nullable=False, unique=True),
        sa.Column("ptz_supported", sa.Boolean),
        sa.Column("last_probe_at", TS),
        sa.Column("last_probe_result", sa.String(32)),
        sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", TS, server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("rtsp_port BETWEEN 1 AND 65535", name="ck_camera_configs_rtsp_port"),
        sa.CheckConstraint("onvif_port BETWEEN 1 AND 65535", name="ck_camera_configs_onvif_port"),
    )


def downgrade() -> None:
    op.drop_table("camera_configs")
    op.drop_index("ix_npk_measurements_owner_measured", table_name="npk_measurements")
    op.drop_table("npk_measurements")
    op.drop_index("ix_device_plot_assignments_plot", table_name="device_plot_assignments")
    op.drop_index("uq_device_plot_assignments_open", table_name="device_plot_assignments")
    op.drop_table("device_plot_assignments")
    op.drop_index("ix_plots_owner", table_name="plots")
    op.drop_table("plots")

    op.alter_column("telemetry_messages", "seq", existing_type=sa.BigInteger, type_=sa.Integer)

    # 0001 requires these columns; registry-only devices get placeholder values instead of being deleted.
    op.execute(
        "UPDATE devices SET first_seen_at = COALESCE(first_seen_at, registered_at), "
        "last_seen_at = COALESCE(last_seen_at, registered_at), last_source = COALESCE(last_source, 'unknown')"
    )
    op.alter_column("devices", "last_source", existing_type=sa.String(16), nullable=False)
    for column in ("first_seen_at", "last_seen_at"):
        op.alter_column("devices", column, existing_type=TS, nullable=False, server_default=sa.func.now())

    op.drop_index("ix_devices_owner", table_name="devices")
    for name in ("ck_devices_reported_state", "ck_devices_lifecycle_state", "ck_devices_kind"):
        op.drop_constraint(name, "devices", type_="check")
    for column in (
        "fw_version",
        "reported_at",
        "reported_state",
        "disabled_at",
        "credential_issued_at",
        "credential_version",
        "mqtt_password_hash",
        "claim_locked_until",
        "claim_failed_attempts",
        "claim_code_hash",
        "claimed_at",
        "registered_at",
        "lifecycle_state",
        "owner_user_id",
        "kind",
    ):
        op.drop_column("devices", column)

    op.drop_index("ix_user_sessions_user_id", table_name="user_sessions")
    op.drop_table("user_sessions")
    op.drop_table("users")
