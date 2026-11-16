"""MQTT subscriber that runs inside the FastAPI process (one process to start for a solo developer).

Subscribes to every device's telemetry and status topics, stores them through app/ingest.py and, after
the database commit, publishes the application-level ack (contract.AckV1) on the device's ack topic.
QoS 1 PUBACK only tells the device that the broker has the message; the ack tells it the message is
stored, so the device may delete it from its offline buffer.

Run the API with a single worker (the default for `uvicorn` / `fastapi dev`), otherwise each worker
would subscribe and try to ingest the same messages (harmless thanks to message_id, but wasteful).
"""

from __future__ import annotations

import logging
import ssl
import threading

import paho.mqtt.client as mqtt

from .config import Settings
from .contract import device_topic, parse_device_topic, status_subscription, telemetry_subscription
from .db import get_sessionmaker
from .ingest import IngestResult, ingest_message, ingest_status

log = logging.getLogger(__name__)


class MqttIngestWorker:
    def __init__(self, settings: Settings, client: mqtt.Client | None = None):
        self.settings = settings
        self.subscriptions = [telemetry_subscription(settings.mqtt_env), status_subscription(settings.mqtt_env)]
        self.connected = threading.Event()
        self._pending_subscriptions: set[int] = set()
        self._subscription_failed = False
        self.counts = {"accepted": 0, "duplicate": 0, "rejected": 0, "errors": 0, "status": 0, "acks": 0}
        self.client = client or mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2, client_id=settings.mqtt_client_id, clean_session=False
        )
        if settings.mqtt_username:
            self.client.username_pw_set(settings.mqtt_username, settings.mqtt_password)
        if settings.mqtt_tls_enabled:
            self.client.tls_set(
                ca_certs=settings.mqtt_tls_ca_file or None,
                cert_reqs=ssl.CERT_REQUIRED,
                tls_version=ssl.PROTOCOL_TLS_CLIENT,
            )
        self.client.reconnect_delay_set(min_delay=1, max_delay=30)
        self.client.on_connect = self._on_connect
        self.client.on_subscribe = self._on_subscribe
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message

    def start(self) -> None:
        log.info("MQTT connecting to %s:%s", self.settings.mqtt_host, self.settings.mqtt_port)
        # connect_async + loop_start: the API still starts if the broker is down and keeps retrying.
        self.client.connect_async(self.settings.mqtt_host, self.settings.mqtt_port, keepalive=30)
        self.client.loop_start()

    def stop(self) -> None:
        self.client.disconnect()
        self.client.loop_stop()

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        self.connected.clear()
        self._pending_subscriptions.clear()
        self._subscription_failed = False
        if reason_code.is_failure:
            log.error("MQTT connect failed: %s", reason_code)
            return
        for topic in self.subscriptions:
            result, mid = client.subscribe(topic, qos=1)
            if result != mqtt.MQTT_ERR_SUCCESS or mid is None:
                self._subscription_failed = True
                log.error("MQTT subscribe request failed for %s: %s", topic, result)
            else:
                self._pending_subscriptions.add(mid)
        log.info("MQTT connected; awaiting subscription acknowledgements")

    def _on_subscribe(self, client, userdata, mid, reason_code_list, properties):
        if mid not in self._pending_subscriptions:
            return
        self._pending_subscriptions.remove(mid)
        if not reason_code_list or any(
            getattr(code, "is_failure", False) or (isinstance(code, int) and code >= 128)
            for code in reason_code_list
        ):
            self._subscription_failed = True
            log.error("MQTT subscription rejected for message id %s", mid)
        if not self._pending_subscriptions and not self._subscription_failed:
            self.connected.set()
            log.info("MQTT subscriptions acknowledged: %s", ", ".join(self.subscriptions))

    def _on_disconnect(self, client, userdata, flags, reason_code, properties):
        self.connected.clear()
        self._pending_subscriptions.clear()
        log.warning("MQTT disconnected (%s), will retry", reason_code)

    def handle(self, topic: str, payload: bytes) -> IngestResult | None:
        """Store one message and send its ack. Separate from the callback so tests can call it."""
        parsed = parse_device_topic(topic)
        channel = parsed[2] if parsed else "telemetry"
        with get_sessionmaker()() as session:
            if channel == "status":
                result = ingest_status(session, topic, payload)
                self.counts["status" if result.outcome == "accepted" else "rejected"] += 1
                return result
            result = ingest_message(session, topic, payload)
        self.counts[result.outcome] += 1
        self._send_ack(parsed, result)
        return result

    def _send_ack(self, parsed: tuple[str, str, str] | None, result: IngestResult) -> None:
        ack = result.ack()
        if not self.settings.mqtt_ack_enabled or ack is None or parsed is None:
            return
        env, device_id, _ = parsed
        topic = device_topic(env, device_id, "ack")
        self.client.publish(topic, ack.model_dump_json(exclude_none=True), qos=1)
        self.counts["acks"] += 1

    def _on_message(self, client, userdata, msg: mqtt.MQTTMessage):
        try:
            self.handle(msg.topic, msg.payload)
        except Exception:  # never kill the network thread
            self.counts["errors"] += 1
            log.exception("failed to handle message on %s", msg.topic)
