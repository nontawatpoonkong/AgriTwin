"""Integration tests: ingest -> PostgreSQL -> REST API. Requires TEST_DATABASE_URL (see conftest.py)."""

import json
from datetime import datetime, timedelta, timezone

import pytest
from alembic import command
from sqlalchemy import func, select, text, update

from conftest import REPO_DIR, TEST_DATABASE_URL, alembic_cfg

pytestmark = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL not set")

TOPIC = "agritwin/dev/devices/node-01/telemetry"


def payload(**overrides) -> str:
    data = json.loads((REPO_DIR / "contracts/examples/telemetry.valid.json").read_text(encoding="utf-8"))
    data.update(overrides)
    return json.dumps(data)


def count(db, model) -> int:
    return db.scalar(select(func.count()).select_from(model))


def give_to(db, device_id: str, user_id: int) -> None:
    """Development step (cli set-owner): an auto-registered simulated device gets an owner."""
    from app.models import Device

    db.execute(update(Device).where(Device.device_id == device_id).values(owner_user_id=user_id))
    db.commit()


def test_migration_down_and_up_is_repeatable(db):
    cfg = alembic_cfg()
    db.rollback()  # release locks/snapshot held by the test session
    command.downgrade(cfg, "base")
    assert db.execute(text("SELECT to_regclass('sensor_readings')")).scalar() is None
    assert db.execute(text("SELECT to_regclass('plots')")).scalar() is None
    db.rollback()
    command.upgrade(cfg, "head")
    assert db.execute(text("SELECT to_regclass('sensor_readings')")).scalar() == "sensor_readings"
    assert db.execute(text("SELECT to_regclass('plots')")).scalar() == "plots"


def test_accept_and_show_on_dashboard(db, client, alice):
    from app.ingest import ingest_message

    assert ingest_message(db, TOPIC, payload().encode()).outcome == "accepted"
    give_to(db, "node-01", alice.user_id)

    body = client.get("/api/v1/dashboard/latest", headers=alice.headers).json()
    assert len(body["devices"]) == 1
    device = body["devices"][0]
    assert device["device_id"] == "node-01"
    assert device["status"] == "online" and device["connectivity"] == "online"
    assert device["kind"] == "simulated"
    assert device["plot"] is None  # no plot is a normal state
    assert device["last_source"] == "simulator"
    by_type = {r["sensor_type"]: r for r in device["readings"]}
    assert by_type["soil_moisture"]["value"] == 41.2
    assert by_type["soil_moisture"]["unit"] == "%"
    assert by_type["soil_moisture"]["quality"] == "ok"
    assert by_type["soil_moisture"]["source"] == "simulator"
    assert len(by_type) == 6


def test_reads_need_a_signed_in_user(client):
    assert client.get("/api/v1/dashboard/latest").status_code == 401
    assert client.get("/api/v1/devices").status_code == 401
    assert client.get("/api/v1/health").status_code == 200  # health stays open for monitoring


def test_duplicate_message_is_ignored(db):
    from app.ingest import ingest_message
    from app.models import SensorReading

    assert ingest_message(db, TOPIC, payload()).outcome == "accepted"
    assert ingest_message(db, TOPIC, payload()).outcome == "duplicate"
    assert count(db, SensorReading) == 6


@pytest.mark.parametrize(
    "topic, body, code",
    [
        (TOPIC, "not json", "invalid_json"),
        (TOPIC, payload(schema_version="9.9"), "invalid_payload"),
        ("agritwin/dev/devices/node-99/telemetry", payload(), "topic_mismatch"),
        (TOPIC, payload(source="device"), "device_not_registered"),  # real data from an unknown device
    ],
)
def test_rejected_messages_are_quarantined(db, client, alice, topic, body, code):
    from app.ingest import ingest_message
    from app.models import IngestReject, SensorReading

    result = ingest_message(db, topic, body)
    assert result.outcome == "rejected" and result.error and result.error_code == code
    assert count(db, IngestReject) == 1
    assert count(db, SensorReading) == 0
    assert client.get("/api/v1/dashboard/latest", headers=alice.headers).json()["devices"] == []


def test_out_of_order_message_does_not_override_latest(db, client, alice):
    from app.ingest import ingest_message

    new = payload(message_id="m-new", ts="2026-11-09T13:00:00Z")
    old = json.loads(payload(message_id="m-old", ts="2026-11-09T12:00:00Z"))
    old["readings"] = [{"sensor_type": "soil_moisture", "value": 10.0, "unit": "%"}]
    assert ingest_message(db, TOPIC, new).outcome == "accepted"
    assert ingest_message(db, TOPIC, json.dumps(old)).outcome == "accepted"
    give_to(db, "node-01", alice.user_id)

    readings = client.get("/api/v1/devices/node-01/latest", headers=alice.headers).json()["readings"]
    soil = next(r for r in readings if r["sensor_type"] == "soil_moisture")
    assert soil["value"] == 41.2


def test_suspect_value_is_stored_and_flagged(db, client, alice):
    from app.ingest import ingest_message

    data = json.loads(payload())
    data["readings"] = [{"sensor_type": "soil_moisture", "value": 140.0, "unit": "%"}]
    assert ingest_message(db, TOPIC, json.dumps(data)).outcome == "accepted"
    give_to(db, "node-01", alice.user_id)
    reading = client.get("/api/v1/devices/node-01/latest", headers=alice.headers).json()["readings"][0]
    assert reading["quality"] == "suspect"


def test_device_goes_offline(db, client, alice):
    from app.ingest import ingest_message
    from app.models import Device

    ingest_message(db, TOPIC, payload())
    give_to(db, "node-01", alice.user_id)
    db.execute(update(Device).values(last_seen_at=datetime.now(timezone.utc) - timedelta(hours=1)))
    db.commit()
    device = client.get("/api/v1/devices", headers=alice.headers).json()[0]
    assert device["status"] == "offline" and device["connectivity"] == "offline"


def test_unknown_device_404(client, alice):
    assert client.get("/api/v1/devices/nope/latest", headers=alice.headers).status_code == 404


def test_health_reports_database_and_mqtt_disabled(client):
    body = client.get("/api/v1/health").json()
    assert body["database"] == "up"
    assert body["mqtt"] == "disabled"
    assert body["status"] == "ok"
