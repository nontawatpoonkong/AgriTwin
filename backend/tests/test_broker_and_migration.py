"""Mosquitto files generated from the registry, and migration 0002 on existing data. Requires TEST_DATABASE_URL."""

import pytest
from alembic import command
from sqlalchemy import text

from conftest import TEST_DATABASE_URL, alembic_cfg, claim, owned_field_node, register_device

pytestmark = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL not set")


def test_password_file_has_only_active_claimed_field_nodes(db, client, alice):
    from app.mqtt_acl import password_file_text
    from app.security import verify_mosquitto_hash

    bundle = owned_field_node(db, client, alice, "node-01")["provisioning"]
    owned_field_node(db, client, alice, "node-02")
    client.post("/api/v1/devices/node-02/disable", headers=alice.headers)
    register_device(db, "node-03")  # never claimed
    claim(client, alice, "npk-01", register_device(db, "npk-01", kind="npk_portable"))  # no MQTT

    text_out = password_file_text(db, ["# service accounts", "agritwin-backend:$7$1000$c2FsdA==$aGFzaA=="])
    lines = [line for line in text_out.splitlines() if line and not line.startswith("#")]

    assert [line.split(":", 1)[0] for line in lines] == ["agritwin-backend", "node-01"]
    assert verify_mosquitto_hash(bundle["mqtt_password"], lines[1].split(":", 1)[1])
    assert bundle["mqtt_password"] not in text_out


def test_acl_limits_each_device_to_its_own_topics():
    from app.mqtt_acl import acl_text

    acl = acl_text("prod", "agritwin-backend")
    assert "pattern write agritwin/prod/devices/%u/telemetry" in acl
    assert "pattern read agritwin/prod/devices/%u/ack" in acl
    assert "user agritwin-backend\ntopic read agritwin/prod/devices/+/telemetry" in acl
    # no wildcard write for devices and no gateway topics any more
    assert "pattern write agritwin/prod/devices/+" not in acl and "gateways" not in acl


def test_upgrade_from_0001_keeps_existing_devices_and_telemetry(db):
    """Data written by the slice-1 schema survives 0002, and survives a downgrade back."""
    cfg = alembic_cfg()
    db.rollback()
    command.downgrade(cfg, "0001")
    db.execute(text("INSERT INTO devices (device_id, last_source) VALUES ('sim-node-01', 'simulator')"))
    db.execute(
        text(
            "INSERT INTO telemetry_messages (message_id, device_id, schema_version, source, seq, measured_at, topic, raw) "
            "VALUES ('m-legacy', 'sim-node-01', '1.0', 'simulator', 7, '2026-11-09T13:00:00Z', 't', '{}')"
        )
    )
    db.commit()

    command.upgrade(cfg, "head")
    row = db.execute(
        text("SELECT kind, lifecycle_state, owner_user_id, registered_at IS NOT NULL FROM devices WHERE device_id='sim-node-01'")
    ).one()
    assert tuple(row) == ("simulated", "registered", None, True)
    assert db.execute(text("SELECT seq FROM telemetry_messages WHERE message_id='m-legacy'")).scalar() == 7
    db.execute(text("UPDATE telemetry_messages SET seq = 3000000000 WHERE message_id='m-legacy'"))  # > 2^31-1 (F-1)
    db.commit()
    db.execute(text("UPDATE telemetry_messages SET seq = 7 WHERE message_id='m-legacy'"))
    db.execute(text("INSERT INTO devices (device_id, kind, lifecycle_state) VALUES ('node-new', 'field_node', 'unclaimed')"))
    db.commit()

    db.rollback()
    command.downgrade(cfg, "0001")
    rows = dict(db.execute(text("SELECT device_id, last_source FROM devices ORDER BY device_id")).all())
    assert rows == {"node-new": "unknown", "sim-node-01": "simulator"}
    assert db.execute(text("SELECT count(*) FROM telemetry_messages")).scalar() == 1
    db.rollback()
    command.upgrade(cfg, "head")
