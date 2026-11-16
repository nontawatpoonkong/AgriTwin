"""Accounts, device-first onboarding (claim) and ownership. Requires TEST_DATABASE_URL."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, update

from conftest import TEST_DATABASE_URL, TEST_PASSWORD, claim, owned_field_node, register_device

pytestmark = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL not set")


# ---------- accounts ----------
def test_login_me_logout(client, alice):
    assert client.get("/api/v1/auth/me", headers=alice.headers).json()["email"] == "alice@example.test"
    assert client.post("/api/v1/auth/logout", headers=alice.headers).status_code == 204
    assert client.get("/api/v1/auth/me", headers=alice.headers).status_code == 401


def test_wrong_password_and_unknown_account_look_the_same(client, alice):
    wrong = client.post("/api/v1/auth/login", json={"email": alice.email, "password": "not the password"})
    unknown = client.post("/api/v1/auth/login", json={"email": "nobody@example.test", "password": TEST_PASSWORD})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_expired_session_and_disabled_user_are_refused(db, client, alice, bob):
    from app.models import User, UserSession

    db.execute(update(UserSession).where(UserSession.user_id == alice.user_id).values(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)))
    db.execute(update(User).where(User.id == bob.user_id).values(disabled_at=datetime.now(timezone.utc)))
    db.commit()
    assert client.get("/api/v1/auth/me", headers=alice.headers).status_code == 401
    assert client.get("/api/v1/auth/me", headers=bob.headers).status_code == 401


def test_password_is_never_stored_in_plain_text(db, alice):
    from app.models import User

    stored = db.scalar(select(User.password_hash).where(User.id == alice.user_id))
    assert TEST_PASSWORD not in stored and stored.startswith("scrypt$")


# ---------- scenario 1: register a device without farm or plot ----------
def test_claim_device_without_farm_or_plot(db, client, alice):
    code = register_device(db, "node-01")
    response = claim(client, alice, "node-01", code, display_name="แปลงทดลอง 1")

    assert response.status_code == 200, response.text
    body = response.json()
    device = body["device"]
    assert device["device_id"] == "node-01" and device["display_name"] == "แปลงทดลอง 1"
    assert device["kind"] == "field_node" and device["owned"] is True
    assert device["lifecycle_state"] == "provisioning"  # claimed, not connected yet
    assert device["connectivity"] == "never_connected"
    assert device["plot"] is None  # no farm, no plot: a valid state
    bundle = body["provisioning"]
    assert bundle["mqtt_username"] == bundle["mqtt_client_id"] == "node-01"
    assert bundle["mqtt_host"] == "10.88.0.2" and bundle["mqtt_tls"] is True
    assert bundle["topic_prefix"] == "agritwin/dev/devices/node-01"
    assert len(bundle["mqtt_password"]) >= 24

    listed = client.get("/api/v1/devices", headers=alice.headers).json()
    assert [d["device_id"] for d in listed] == ["node-01"]


def test_mqtt_password_is_stored_only_as_a_hash(db, client, alice):
    from app.models import Device
    from app.security import verify_mosquitto_hash

    password = owned_field_node(db, client, alice)["provisioning"]["mqtt_password"]
    stored = db.scalar(select(Device.mqtt_password_hash).where(Device.device_id == "node-01"))
    assert password not in stored and verify_mosquitto_hash(password, stored)


def test_npk_device_is_claimed_without_mqtt_credentials(db, client, alice):
    code = register_device(db, "npk-01", kind="npk_portable")
    body = claim(client, alice, "npk-01", code).json()
    assert body["device"]["kind"] == "npk_portable" and body["provisioning"] is None


# ---------- scenario 2: unauthorized claiming ----------
def test_wrong_code_unknown_device_and_someone_elses_device_get_the_same_answer(db, client, alice, bob):
    code = register_device(db, "node-01")
    assert claim(client, alice, "node-01", code).status_code == 200

    wrong_code = claim(client, bob, "node-02-unknown", "ABCD-EFGH-JKMN")
    taken = claim(client, bob, "node-01", code)  # bob has the label but alice owns the device
    register_device(db, "node-03")
    bad_code = claim(client, bob, "node-03", "ABCD-EFGH-JKMN")
    assert wrong_code.status_code == taken.status_code == bad_code.status_code == 403
    assert wrong_code.json() == taken.json() == bad_code.json()


def test_claim_needs_a_signed_in_user(db, client):
    code = register_device(db, "node-01")
    assert client.post("/api/v1/devices/claim", json={"device_id": "node-01", "claim_code": code}).status_code == 401


def test_repeated_wrong_codes_lock_the_device(db, client, alice):
    from app.models import Device

    code = register_device(db, "node-01")
    for _ in range(5):
        assert claim(client, alice, "node-01", "ZZZZ-ZZZZ-ZZZZ").status_code == 403
    assert claim(client, alice, "node-01", code).status_code == 429  # even the right code waits
    db.execute(update(Device).values(claim_locked_until=datetime.now(timezone.utc) - timedelta(seconds=1)))
    db.commit()
    assert claim(client, alice, "node-01", code).status_code == 200


def test_claim_code_is_forgiving_about_case_and_dashes(db, client, alice):
    code = register_device(db, "node-01")
    assert claim(client, alice, "node-01", code.lower().replace("-", " ")).status_code == 200


def test_reserved_device_ids_cannot_be_registered(db):
    from app.registry import RegistryError, register_device as reg

    with pytest.raises(RegistryError) as exc:
        reg(db, "agritwin-backend", "field_node")
    assert exc.value.code == "reserved_device_id"


# ---------- scenario 7 (devices): other users ----------
def test_other_users_cannot_see_or_change_a_device(db, client, alice, bob):
    owned_field_node(db, client, alice)
    assert client.get("/api/v1/devices", headers=bob.headers).json() == []
    for method, url, body in [
        ("get", "/api/v1/devices/node-01/latest", None),
        ("get", "/api/v1/devices/node-01/readings", None),
        ("patch", "/api/v1/devices/node-01", {"display_name": "mine now"}),
        ("post", "/api/v1/devices/node-01/credentials", None),
        ("post", "/api/v1/devices/node-01/disable", None),
        ("delete", "/api/v1/devices/node-01/plot", None),
    ]:
        response = client.request(method, url, json=body, headers=bob.headers)
        assert response.status_code == 404, (method, url, response.text)


# ---------- credentials, revocation, re-provisioning ----------
def test_rotate_credentials_changes_the_hash(db, client, alice):
    from app.models import Device

    first = owned_field_node(db, client, alice)["provisioning"]
    rotated = client.post("/api/v1/devices/node-01/credentials", headers=alice.headers).json()
    assert rotated["credential_version"] == first["credential_version"] + 1
    assert rotated["mqtt_password"] != first["mqtt_password"]
    from app.security import verify_mosquitto_hash

    stored = db.scalar(select(Device.mqtt_password_hash).where(Device.device_id == "node-01"))
    assert verify_mosquitto_hash(rotated["mqtt_password"], stored)
    assert not verify_mosquitto_hash(first["mqtt_password"], stored)


def test_disable_revokes_and_owner_can_claim_again(db, client, alice):
    from app.models import Device

    code = register_device(db, "node-01")
    claim(client, alice, "node-01", code)
    disabled = client.post("/api/v1/devices/node-01/disable", headers=alice.headers).json()
    assert disabled["lifecycle_state"] == "disabled"
    assert db.scalar(select(Device.mqtt_password_hash).where(Device.device_id == "node-01")) is None
    assert client.post("/api/v1/devices/node-01/credentials", headers=alice.headers).status_code == 409

    again = claim(client, alice, "node-01", code).json()
    assert again["device"]["lifecycle_state"] == "provisioning" and again["provisioning"]["mqtt_password"]


def test_rename(db, client, alice):
    owned_field_node(db, client, alice)
    body = client.patch("/api/v1/devices/node-01", json={"display_name": "  หัวแปลง  "}, headers=alice.headers).json()
    assert body["display_name"] == "หัวแปลง"
