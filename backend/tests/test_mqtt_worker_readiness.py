"""MQTT readiness and TLS configuration; no broker or database is required."""

import ssl
from types import SimpleNamespace

import paho.mqtt.client as mqtt
import pytest

from app.config import Settings
from app.mqtt_worker import MqttIngestWorker


class FakeClient:
    def __init__(self, fail_request=False):
        self.subscriptions = []
        self.fail_request = fail_request

    def reconnect_delay_set(self, **kwargs):
        pass

    def subscribe(self, topic, qos):
        self.subscriptions.append((topic, qos))
        if self.fail_request:
            return mqtt.MQTT_ERR_NO_CONN, None
        return mqtt.MQTT_ERR_SUCCESS, len(self.subscriptions)


def settings(**kwargs):
    return Settings(_env_file=None, database_url="postgresql://unused/unused", **kwargs)


def connected(worker, client):
    worker._on_connect(client, None, None, SimpleNamespace(is_failure=False), None)


def test_ready_only_after_both_subscriptions_are_acknowledged():
    client = FakeClient()
    worker = MqttIngestWorker(settings(), client=client)
    connected(worker, client)
    assert len(client.subscriptions) == 2 and not worker.connected.is_set()
    worker._on_subscribe(client, None, 1, [SimpleNamespace(is_failure=False)], None)
    assert not worker.connected.is_set()
    worker._on_subscribe(client, None, 2, [SimpleNamespace(is_failure=False)], None)
    assert worker.connected.is_set()
    worker._on_disconnect(client, None, None, None, None)
    assert not worker.connected.is_set()


@pytest.mark.parametrize("failure", [[SimpleNamespace(is_failure=True)], [128], []])
def test_rejected_or_missing_suback_never_marks_worker_ready(failure):
    client = FakeClient()
    worker = MqttIngestWorker(settings(), client=client)
    connected(worker, client)
    worker._on_subscribe(client, None, 1, failure, None)
    worker._on_subscribe(client, None, 2, [SimpleNamespace(is_failure=False)], None)
    assert not worker.connected.is_set()


def test_failed_subscribe_request_and_unknown_suback_do_not_mark_ready():
    client = FakeClient(fail_request=True)
    worker = MqttIngestWorker(settings(), client=client)
    connected(worker, client)
    worker._on_subscribe(client, None, 99, [SimpleNamespace(is_failure=False)], None)
    assert not worker.connected.is_set()


def test_reconnect_requires_new_subacks():
    client = FakeClient()
    worker = MqttIngestWorker(settings(), client=client)
    connected(worker, client)
    worker._on_subscribe(client, None, 1, [SimpleNamespace(is_failure=False)], None)
    worker._on_subscribe(client, None, 2, [SimpleNamespace(is_failure=False)], None)
    assert worker.connected.is_set()
    worker._on_disconnect(client, None, None, None, None)
    connected(worker, client)
    worker._on_subscribe(client, None, 1, [SimpleNamespace(is_failure=False)], None)
    assert not worker.connected.is_set()
    worker._on_subscribe(client, None, 3, [SimpleNamespace(is_failure=False)], None)
    worker._on_subscribe(client, None, 4, [SimpleNamespace(is_failure=False)], None)
    assert worker.connected.is_set()


def test_tls_requires_certificate_and_hostname_verification():
    worker = MqttIngestWorker(settings(mqtt_tls_enabled=True))
    context = worker.client._ssl_context
    assert context is not None
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname is True


def test_invalid_ca_path_fails_closed(tmp_path):
    with pytest.raises(FileNotFoundError):
        MqttIngestWorker(settings(mqtt_tls_enabled=True, mqtt_tls_ca_file=str(tmp_path / "missing.pem")))
