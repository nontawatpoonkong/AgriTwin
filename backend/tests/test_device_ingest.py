"""Direct MQTT telemetry from field nodes (no gateway, no plot needed). Requires TEST_DATABASE_URL.

The MQTT worker is driven through MqttIngestWorker.handle with a fake MQTT client, so the tests cover
what happens after the broker delivers a message: storage, deduplication, acks and status. No real
ESP32, router, SIM or broker connection is involved.
"""

import json
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select, update

from conftest import TEST_DATABASE_URL, owned_field_node, register_device

pytestmark = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL not set")

ENV = "dev"
TELEMETRY = f"agritwin/{ENV}/devices/node-01/telemetry"
STATUS = f"agritwin/{ENV}/devices/node-01/status"


class FakeMqttClient:
    """Captures what the worker publishes (acks)."""

    def __init__(self):
        self.published: list[tuple[str, dict, int]] = []
        self.on_connect = self.on_disconnect = self.on_message = None

    def username_pw_set(self, *_):
        pass

    def reconnect_delay_set(self, **_):
        pass

    def publish(self, topic, payload, qos=0):
        self.published.append((topic, json.loads(payload), qos))


@pytest.fixture()
def worker(db):
    from app.config import get_settings
    from app.mqtt_worker import MqttIngestWorker

    return MqttIngestWorker(get_settings(), client=FakeMqttClient())


def reading(seq: int, ts: datetime, soil: float, *, source: str = "device", device: str = "node-01") -> bytes:
    return json.dumps(
        {
            "schema_version": "1.0",
            "message_id": f"{device}-00000001-{seq:08x}",
            "device_id": device,
            "seq": seq,
            "ts": ts.isoformat().replace("+00:00", "Z"),
            "source": source,
            "readings": [{"sensor_type": "soil_moisture", "value": soil, "unit": "%"}],
        }
    ).encode()


def soil_values(db) -> list[tuple[datetime, float]]:
    from app.models import SensorReading

    return list(db.execute(select(SensorReading.measured_at, SensorReading.value).order_by(SensorReading.measured_at)))


# ---------- scenario 3: an unassigned device sends telemetry ----------
def test_unassigned_device_telemetry_is_accepted_and_shown(db, client, alice, worker):
    owned_field_node(db, client, alice)
    t = datetime.now(timezone.utc).replace(microsecond=0)

    result = worker.handle(TELEMETRY, reading(1, t, 41.2))

    assert result.outcome == "accepted"
    device = client.get("/api/v1/devices/node-01/latest", headers=alice.headers).json()
    assert device["plot"] is None
    assert device["lifecycle_state"] == "registered"  # first authenticated data completes provisioning
    assert device["connectivity"] == "online" and device["last_source"] == "device"
    assert device["readings"][0]["value"] == 41.2 and device["readings"][0]["source"] == "device"
    dashboard = client.get("/api/v1/dashboard/latest", headers=alice.headers).json()
    assert [d["device_id"] for d in dashboard["devices"]] == ["node-01"]


def test_ack_is_sent_after_storing(db, client, alice, worker):
    owned_field_node(db, client, alice)
    t = datetime.now(timezone.utc).replace(microsecond=0)
    worker.handle(TELEMETRY, reading(1, t, 41.2))

    topic, ack, qos = worker.client.published[-1]
    assert topic == f"agritwin/{ENV}/devices/node-01/ack" and qos == 1
    assert ack["message_id"] == "node-01-00000001-00000001" and ack["outcome"] == "accepted"


@pytest.mark.parametrize(
    "setup, source, code",
    [
        ("unregistered", "device", "device_not_registered"),
        ("unregistered", "gateway", "device_not_registered"),  # real sources never register a device by themselves
        ("unclaimed", "device", "device_not_claimed"),
        ("disabled", "device", "device_disabled"),
    ],
)
def test_device_rules(db, client, alice, worker, setup, source, code):
    from app.models import SensorReading

    if setup == "unclaimed":
        register_device(db, "node-01")
    elif setup == "disabled":
        owned_field_node(db, client, alice)
        client.post("/api/v1/devices/node-01/disable", headers=alice.headers)

    result = worker.handle(TELEMETRY, reading(1, datetime.now(timezone.utc), 40.0, source=source))

    assert result.outcome == "rejected" and result.error_code == code
    assert db.scalar(select(func.count()).select_from(SensorReading)) == 0
    _, ack, _ = worker.client.published[-1]
    assert ack["outcome"] == "rejected" and ack["error_code"] == code


# ---------- DEC-1 (owner, 16 Nov 2026): real ESP32 data is "device", "test" is for simulated data only ----------
@pytest.mark.parametrize(
    "kind, source, expected",
    [
        ("field_node", "device", "accepted"),
        ("field_node", "gateway", "accepted"),  # legacy value, still real data
        ("field_node", "simulator", "source_not_allowed"),
        ("field_node", "test", "source_not_allowed"),  # a real ESP32 may not label its data as test data
        ("simulated", "simulator", "accepted"),
        ("simulated", "test", "accepted"),
        ("simulated", "device", "source_not_allowed"),  # simulated data can never pass as field data
        ("simulated", "gateway", "source_not_allowed"),
    ],
)
def test_source_must_match_the_kind_of_device(db, client, alice, worker, kind, source, expected):
    """The rule is enforced by ingest.py against the device registry, not only written in the contract."""
    from app.models import Device, IngestReject, SensorReading

    if kind == "field_node":
        owned_field_node(db, client, alice)
    else:
        db.add(Device(device_id="node-01", kind="simulated", lifecycle_state="registered"))
        db.commit()

    result = worker.handle(TELEMETRY, reading(1, datetime.now(timezone.utc), 40.0, source=source))

    stored = db.scalars(select(SensorReading.source)).all()
    rejects = db.scalars(select(IngestReject.error)).all()
    if expected == "accepted":
        assert result.outcome == "accepted"
        assert stored == [source] and rejects == []
    else:
        assert result.outcome == "rejected" and result.error_code == expected
        assert stored == []  # never in sensor_readings (AGENTS.md rule 5)
        assert len(rejects) == 1 and rejects[0].startswith(f"{expected}: ")


# ---------- scenario 8: repeated MQTT deliveries ----------
def test_repeated_messages_are_stored_once_and_acked_as_duplicate(db, client, alice, worker):
    owned_field_node(db, client, alice)
    body = reading(7, datetime.now(timezone.utc), 50.0)
    outcomes = [worker.handle(TELEMETRY, body).outcome for _ in range(3)]

    assert outcomes == ["accepted", "duplicate", "duplicate"]
    assert len(soil_values(db)) == 1
    assert [a["outcome"] for _, a, _ in worker.client.published] == ["accepted", "duplicate", "duplicate"]


def test_reused_message_id_with_changed_content_is_rejected(db, client, alice, worker):
    owned_field_node(db, client, alice)
    now = datetime.now(timezone.utc)
    first = reading(7, now, 50.0)
    changed = reading(7, now, 51.0)

    assert worker.handle(TELEMETRY, first).outcome == "accepted"
    result = worker.handle(TELEMETRY, changed)

    assert result.outcome == "rejected" and result.error_code == "message_id_conflict"
    assert len(soil_values(db)) == 1 and soil_values(db)[0][1] == 50.0
    assert worker.client.published[-1][1]["outcome"] == "rejected"
    assert worker.client.published[-1][1]["error_code"] == "message_id_conflict"


def test_reused_message_id_from_another_device_is_rejected(db, client, alice, worker):
    owned_field_node(db, client, alice, "node-01")
    owned_field_node(db, client, alice, "node-02")
    now = datetime.now(timezone.utc)
    first = json.loads(reading(7, now, 50.0))
    other = json.loads(reading(7, now, 60.0, device="node-02"))
    other["message_id"] = first["message_id"]

    assert worker.handle(TELEMETRY, json.dumps(first).encode()).outcome == "accepted"
    result = worker.handle("agritwin/dev/devices/node-02/telemetry", json.dumps(other).encode())

    assert result.outcome == "rejected" and result.error_code == "message_id_conflict"
    assert len(soil_values(db)) == 1 and soil_values(db)[0][1] == 50.0
    assert worker.client.published[-1][1]["error_code"] == "message_id_conflict"


@pytest.mark.parametrize("channel", ["telemetry", "status"])
def test_ingest_waits_for_concurrent_disable_and_rejects(db, client, alice, worker, channel):
    from app.models import Device
    from app.registry import disable_device

    owned_field_node(db, client, alice)
    device = db.get(Device, "node-01", with_for_update=True, populate_existing=True)
    disable_device(device, datetime.now(timezone.utc))
    db.flush()  # hold the uncommitted row lock while the worker tries to authorize
    topic = TELEMETRY if channel == "telemetry" else STATUS
    body = (
        reading(8, datetime.now(timezone.utc), 44.0)
        if channel == "telemetry"
        else json.dumps({"schema_version": "1.0", "device_id": "node-01", "state": "online"}).encode()
    )
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(worker.handle, topic, body)
        try:
            with pytest.raises(FutureTimeout):
                future.result(timeout=0.3)
        finally:
            db.commit()  # always release the lock, even if the assertion fails
        result = future.result(timeout=10)
    assert result.outcome == "rejected"
    assert result.error_code == ("device_disabled" if channel == "telemetry" else "device_not_registered")
    assert soil_values(db) == []


def test_auto_registration_rechecks_existing_device_after_insert_conflict(db, client, alice, monkeypatch):
    from app.ingest import ingest_message
    from app.models import Device

    owned_field_node(db, client, alice)
    original_get = db.get
    first_lookup = True

    def stale_lookup(model, ident, **kwargs):
        nonlocal first_lookup
        if model is Device and ident == "node-01" and first_lookup:
            first_lookup = False  # model a concurrent registration after the initial lookup
            return None
        return original_get(model, ident, **kwargs)

    monkeypatch.setattr(db, "get", stale_lookup)
    result = ingest_message(db, TELEMETRY, reading(9, datetime.now(timezone.utc), 44.0, source="simulator"))
    assert result.outcome == "rejected" and result.error_code == "source_not_allowed"
    assert soil_values(db) == []


# ---------- scenario 9: recovery after a cellular/VPN outage ----------
def test_buffer_flush_after_outage_keeps_measurement_times(db, client, alice, worker):
    """Readings measured during the outage arrive late and out of order, one earlier message is re-sent
    because its ack was lost, and new live data arrives in between. Every reading is stored once with
    the time it was measured, and the latest value is the newest measurement, not the last received."""
    owned_field_node(db, client, alice)
    t0 = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(minutes=10)
    at = [t0 + timedelta(minutes=i) for i in range(6)]

    assert worker.handle(TELEMETRY, reading(1, at[0], 40.0)).outcome == "accepted"
    assert worker.handle(TELEMETRY, reading(2, at[1], 41.0)).outcome == "accepted"
    # --- outage: seq 3..5 measured and buffered on the device ---
    # reconnect: live data first, then the buffer oldest-first, plus a re-send of seq 2
    assert worker.handle(TELEMETRY, reading(6, at[5], 45.0)).outcome == "accepted"
    assert worker.handle(TELEMETRY, reading(2, at[1], 41.0)).outcome == "duplicate"
    for seq in (3, 4, 5):
        assert worker.handle(TELEMETRY, reading(seq, at[seq - 1], 39.0 + seq)).outcome == "accepted"

    assert soil_values(db) == [(at[i], 40.0 + i) for i in range(6)]
    latest = client.get("/api/v1/devices/node-01/latest", headers=alice.headers).json()["readings"][0]
    assert latest["value"] == 45.0 and latest["measured_at"].startswith(at[5].strftime("%Y-%m-%dT%H:%M"))
    acked = {a["message_id"]: a["outcome"] for _, a, _ in worker.client.published}
    assert all(outcome in ("accepted", "duplicate") for outcome in acked.values())  # the device may clear its buffer


# ---------- scenario 10: offline detection ----------
def test_status_lwt_and_timeout_drive_connectivity(db, client, alice, worker):
    from app.models import Device

    owned_field_node(db, client, alice)

    def connectivity():
        return client.get("/api/v1/devices", headers=alice.headers).json()[0]["connectivity"]

    assert connectivity() == "never_connected"
    status = {"schema_version": "1.0", "device_id": "node-01", "state": "online", "fw_version": "0.1.0"}
    assert worker.handle(STATUS, json.dumps(status).encode()).outcome == "accepted"
    assert connectivity() == "online"
    device = client.get("/api/v1/devices", headers=alice.headers).json()[0]
    assert device["fw_version"] == "0.1.0" and device["lifecycle_state"] == "registered"

    lwt = {"schema_version": "1.0", "device_id": "node-01", "state": "offline"}
    worker.handle(STATUS, json.dumps(lwt).encode())
    assert connectivity() == "offline"  # the broker published the LWT: offline right away

    worker.handle(TELEMETRY, reading(1, datetime.now(timezone.utc), 40.0))
    assert connectivity() == "online"
    db.execute(
        update(Device).values(
            last_seen_at=datetime.now(timezone.utc) - timedelta(minutes=10), reported_state=None, reported_at=None
        )
    )
    db.commit()
    assert connectivity() == "offline"  # nothing heard for longer than DEVICE_OFFLINE_AFTER_SECONDS
    assert client.get("/api/v1/devices", headers=alice.headers).json()[0]["lifecycle_state"] == "registered"


def test_status_for_another_device_topic_is_rejected(db, client, alice, worker):
    owned_field_node(db, client, alice)
    status = {"schema_version": "1.0", "device_id": "node-02", "state": "online"}
    assert worker.handle(STATUS, json.dumps(status).encode()).outcome == "rejected"


@pytest.mark.parametrize("source", ["simulator", "test"])
def test_simulated_devices_still_auto_register_in_development(db, worker, source):
    from app.models import Device

    body = reading(1, datetime.now(timezone.utc), 40.0, source=source, device="sim-node-01")
    assert worker.handle("agritwin/dev/devices/sim-node-01/telemetry", body).outcome == "accepted"
    device = db.get(Device, "sim-node-01")
    assert device.kind == "simulated" and device.owner_user_id is None


def test_simulated_autoregister_can_be_turned_off(db, worker, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "allow_simulated_autoregister", False)
    body = reading(1, datetime.now(timezone.utc), 40.0, source="simulator", device="sim-node-01")
    result = worker.handle("agritwin/dev/devices/sim-node-01/telemetry", body)
    assert result.outcome == "rejected" and result.error_code == "device_not_registered"
