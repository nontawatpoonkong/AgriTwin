"""Optional integration test: disposable loopback broker + disposable test DB only.

Set AGRITWIN_TEST_MQTT_PORT, AGRITWIN_TEST_MQTT_CA, AGRITWIN_TEST_MQTT_WORKER_PASSWORD
and AGRITWIN_TEST_MQTT_NODE_PASSWORD for a dedicated broker with the test ACL described in
docs/DEVICE_PROVISIONING.md. Never point this at a shared or production broker/database.
"""

import json
import os
import ssl
import threading
import uuid
from datetime import datetime, timezone

import paho.mqtt.client as mqtt
import pytest
from sqlalchemy import select

from conftest import TEST_DATABASE_URL, owned_field_node

_REQUIRED = (
    "AGRITWIN_TEST_MQTT_PORT",
    "AGRITWIN_TEST_MQTT_CA",
    "AGRITWIN_TEST_MQTT_WORKER_PASSWORD",
    "AGRITWIN_TEST_MQTT_NODE_PASSWORD",
)
pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL or not all(os.environ.get(name) for name in _REQUIRED),
    reason="requires an explicitly configured disposable loopback TLS broker and test DB",
)


def test_tls_device_to_database_and_ack(db, client, alice):
    from app.config import get_settings
    from app.models import SensorReading
    from app.mqtt_worker import MqttIngestWorker

    owned_field_node(db, client, alice, "node-01")
    ca = os.environ["AGRITWIN_TEST_MQTT_CA"]
    port = int(os.environ["AGRITWIN_TEST_MQTT_PORT"])
    worker_settings = get_settings().model_copy(update={
        "mqtt_host": "127.0.0.1", "mqtt_port": port, "mqtt_env": "codexverify",
        "mqtt_username": "worker", "mqtt_password": os.environ["AGRITWIN_TEST_MQTT_WORKER_PASSWORD"],
        "mqtt_client_id": f"test-worker-{uuid.uuid4().hex}",
        "mqtt_tls_enabled": True, "mqtt_tls_ca_file": ca,
    })
    worker = MqttIngestWorker(worker_settings)
    node = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"test-node-{uuid.uuid4().hex}")
    node.username_pw_set("node-01", os.environ["AGRITWIN_TEST_MQTT_NODE_PASSWORD"])
    node.tls_set(ca_certs=ca, cert_reqs=ssl.CERT_REQUIRED, tls_version=ssl.PROTOCOL_TLS_CLIENT)
    connection = threading.Event()
    subscribed = threading.Event()
    received = threading.Event()
    acks = []

    def on_connect(_client, _userdata, _flags, reason, _properties):
        if not reason.is_failure:
            connection.set()

    def on_subscribe(_client, _userdata, _mid, reasons, _properties):
        if reasons and not any(reason.is_failure for reason in reasons):
            subscribed.set()

    def on_message(_client, _userdata, message):
        acks.append(json.loads(message.payload))
        received.set()

    node.on_connect, node.on_subscribe, node.on_message = on_connect, on_subscribe, on_message
    try:
        worker.start()
        assert worker.connected.wait(10), "worker did not receive successful SUBACKs"
        node.connect("127.0.0.1", port, keepalive=10)
        node.loop_start()
        assert connection.wait(10), "node did not connect"
        node.subscribe("agritwin/codexverify/devices/node-01/ack", qos=1)
        assert subscribed.wait(10), "node did not receive SUBACK"
        marker = f"e2e-{uuid.uuid4()}"
        body = {"schema_version": "1.0", "device_id": "node-01", "message_id": marker,
                "ts": datetime.now(timezone.utc).isoformat(), "source": "device",
                "readings": [{"sensor_type": "soil_moisture", "value": 43.2, "unit": "%"}]}
        node.publish("agritwin/codexverify/devices/node-01/telemetry", json.dumps(body), qos=1).wait_for_publish(5)
        assert received.wait(10), "application ACK not received"
        assert acks[-1]["message_id"] == marker and acks[-1]["outcome"] == "accepted"
        db.expire_all()
        stored = db.scalar(select(SensorReading).where(SensorReading.device_id == "node-01"))
        assert stored is not None and stored.value == 43.2
        response = client.get("/api/v1/devices/node-01/latest", headers=alice.headers)
        assert response.status_code == 200
        assert response.json()["plot"] is None
        assert response.json()["readings"][0]["value"] == 43.2
    finally:
        node.disconnect()
        node.loop_stop()
        worker.stop()
