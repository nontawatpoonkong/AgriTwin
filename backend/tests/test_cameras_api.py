"""Cameras: registration, secret handling, ONVIF PTZ authorization, outages, playback tokens.

A fake ONVIF camera stands in for the Tapo C510W: no real camera, router or VPN is involved.
Requires TEST_DATABASE_URL.
"""

import base64
import hashlib
import re

import pytest

from conftest import TEST_DATABASE_URL

pytestmark = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL not set")

CAMERA_USER = "tapo-test-account"
CAMERA_PASSWORD = "camera-test-password"  # test value for the fake camera only


def soap(body: str) -> bytes:
    return (
        '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" xmlns:tt="http://www.onvif.org/ver10/schema"'
        ' xmlns:tds="http://www.onvif.org/ver10/device/wsdl" xmlns:trt="http://www.onvif.org/ver10/media/wsdl">'
        f"<s:Body>{body}</s:Body></s:Envelope>"
    ).encode()


class FakeCamera:
    """Answers like an ONVIF Profile S camera with PTZ. Checks the WS-Security digest."""

    def __init__(self, password=CAMERA_PASSWORD, reachable=True, ptz=True):
        self.password = password
        self.reachable = reachable
        self.ptz = ptz
        self.requests: list[bytes] = []
        self.moves: list[str] = []

    def _authorized(self, body: bytes) -> bool:
        text = body.decode()
        user = re.search(r"<Username>(.*?)</Username>", text)
        digest = re.search(r'#PasswordDigest">(.*?)</Password>', text)
        nonce = re.search(r'#Base64Binary">(.*?)</Nonce>', text)
        created = re.search(r"<Created[^>]*>(.*?)</Created>", text)
        if not (user and digest and nonce and created) or user.group(1) != CAMERA_USER:
            return False
        expected = base64.b64encode(
            hashlib.sha1(base64.b64decode(nonce.group(1)) + created.group(1).encode() + self.password.encode()).digest()
        ).decode()
        return digest.group(1) == expected

    def __call__(self, host, port, path, body, timeout):
        self.requests.append(body)
        if not self.reachable:
            raise OSError("timed out")
        text = body.decode()
        if "GetSystemDateAndTime" in text:
            return 200, soap(
                "<tds:GetSystemDateAndTimeResponse><tds:SystemDateAndTime><tt:UTCDateTime>"
                "<tt:Date><tt:Year>2026</tt:Year><tt:Month>11</tt:Month><tt:Day>16</tt:Day></tt:Date>"
                "<tt:Time><tt:Hour>3</tt:Hour><tt:Minute>0</tt:Minute><tt:Second>0</tt:Second></tt:Time>"
                "</tt:UTCDateTime></tds:SystemDateAndTime></tds:GetSystemDateAndTimeResponse>"
            )
        if not self._authorized(body):
            return 401, b""
        if "GetCapabilities" in text:
            ptz = f"<tt:PTZ><tt:XAddr>http://{host}:{port}/onvif/service</tt:XAddr></tt:PTZ>" if self.ptz else ""
            return 200, soap(
                "<tds:GetCapabilitiesResponse><tds:Capabilities>"
                f"<tt:Media><tt:XAddr>http://{host}:{port}/onvif/service</tt:XAddr></tt:Media>{ptz}"
                "</tds:Capabilities></tds:GetCapabilitiesResponse>"
            )
        if "GetProfiles" in text:
            return 200, soap('<trt:GetProfilesResponse><trt:Profiles token="profile_1"/></trt:GetProfilesResponse>')
        if "ContinuousMove" in text:
            self.moves.append("move")
            return 200, soap("<ContinuousMoveResponse/>")
        if "<Stop" in text:
            self.moves.append("stop")
            return 200, soap("<StopResponse/>")
        return 500, soap("<s:Fault><s:Reason>ActionNotSupported</s:Reason></s:Fault>")


@pytest.fixture(autouse=True)
def empty_secret_store():
    """Every test starts without stored camera credentials (the database is reset too)."""
    from pathlib import Path

    from app.config import get_settings

    Path(get_settings().camera_secrets_file).unlink(missing_ok=True)


@pytest.fixture()
def camera(monkeypatch):
    from app import cameras_api

    fake = FakeCamera()
    monkeypatch.setattr(cameras_api, "onvif_transport", fake)
    return fake


@pytest.fixture()
def registered(client, alice, camera):
    body = {"device_id": "cam-01", "display_name": "กล้องหัวแปลง", "host": "10.89.1.20"}
    response = client.post("/api/v1/cameras", json=body, headers=alice.headers)
    assert response.status_code == 201, response.text
    return response.json()


def set_credentials(client, who, password=CAMERA_PASSWORD):
    return client.put(
        "/api/v1/cameras/cam-01/credentials", json={"username": CAMERA_USER, "password": password}, headers=who.headers
    )


def test_register_camera_without_plot(registered):
    assert registered["device"]["kind"] == "camera" and registered["device"]["plot"] is None
    assert registered["media_path"] == "cam-cam-01" and registered["has_credentials"] is False


@pytest.mark.parametrize("host", ["8.8.8.8", "camera.example.com", "127.0.0.1", "169.254.1.1", "::1"])
def test_camera_host_must_be_a_private_ipv4(client, alice, host):
    response = client.post("/api/v1/cameras", json={"device_id": "cam-02", "host": host}, headers=alice.headers)
    assert response.status_code == 422


def test_credentials_are_never_returned(client, alice, registered):
    assert set_credentials(client, alice).status_code == 204
    for url in ("/api/v1/cameras/cam-01", "/api/v1/cameras", "/api/v1/devices/cam-01/latest"):
        text = client.get(url, headers=alice.headers).text
        assert CAMERA_PASSWORD not in text and CAMERA_USER not in text
    assert client.get("/api/v1/cameras/cam-01", headers=alice.headers).json()["has_credentials"] is True


# ---------- scenario 13: wrong camera credentials ----------
def test_wrong_credentials_are_reported_without_secrets(client, alice, registered, camera):
    set_credentials(client, alice, password="wrong-password-123")

    status = client.get("/api/v1/cameras/cam-01/status", headers=alice.headers)
    move = client.post("/api/v1/cameras/cam-01/ptz", json={"action": "move", "pan": 0.5}, headers=alice.headers)

    assert status.status_code == 200 and status.json()["reachable"] is True and status.json()["auth"] == "failed"
    assert move.status_code == 502 and move.json()["detail"].startswith("auth_failed")
    for text in (status.text, move.text):
        assert "wrong-password-123" not in text and CAMERA_USER not in text
    # the password never travels in clear text, only as a WS-Security digest
    assert all(b"wrong-password-123" not in request for request in camera.requests)


# ---------- scenario 14: PTZ authorization ----------
def test_owner_can_move_and_stop(client, alice, registered, camera):
    set_credentials(client, alice)
    assert client.get("/api/v1/cameras/cam-01/status", headers=alice.headers).json() | {"checked_at": None} == {
        "device_id": "cam-01",
        "reachable": True,
        "auth": "ok",
        "ptz_supported": True,
        "checked_at": None,
        "error_code": None,
    }
    move = client.post("/api/v1/cameras/cam-01/ptz", json={"action": "move", "pan": -0.5, "tilt": 0.2}, headers=alice.headers)
    stop = client.post("/api/v1/cameras/cam-01/ptz", json={"action": "stop"}, headers=alice.headers)
    assert move.status_code == stop.status_code == 202
    assert camera.moves == ["move", "stop"]


def test_other_users_and_anonymous_cannot_control_the_camera(client, alice, bob, registered, camera):
    set_credentials(client, alice)
    assert client.post("/api/v1/cameras/cam-01/ptz", json={"action": "stop"}, headers=bob.headers).status_code == 404
    assert client.post("/api/v1/cameras/cam-01/ptz", json={"action": "stop"}).status_code == 401
    assert client.put(
        "/api/v1/cameras/cam-01/credentials", json={"username": "x", "password": "y"}, headers=bob.headers
    ).status_code == 404
    assert client.post("/api/v1/cameras/cam-01/stream", headers=bob.headers).status_code == 404
    assert camera.moves == []


def test_ptz_needs_credentials_and_valid_speeds(client, alice, registered):
    assert client.post("/api/v1/cameras/cam-01/ptz", json={"action": "stop"}, headers=alice.headers).status_code == 409
    set_credentials(client, alice)
    assert client.post(
        "/api/v1/cameras/cam-01/ptz", json={"action": "move", "pan": 2.0}, headers=alice.headers
    ).status_code == 422


def test_camera_without_ptz(client, alice, registered, camera):
    camera.ptz = False
    set_credentials(client, alice)
    response = client.post("/api/v1/cameras/cam-01/ptz", json={"action": "stop"}, headers=alice.headers)
    assert response.status_code == 409 and response.json()["detail"].startswith("not_supported")


# ---------- scenario 15: camera or VPN down ----------
def test_unreachable_camera_is_a_normal_status_and_a_clean_ptz_error(client, alice, registered, camera):
    set_credentials(client, alice)
    camera.reachable = False

    status = client.get("/api/v1/cameras/cam-01/status", headers=alice.headers)
    move = client.post("/api/v1/cameras/cam-01/ptz", json={"action": "move", "pan": 0.3}, headers=alice.headers)

    assert status.status_code == 200
    assert status.json()["reachable"] is False and status.json()["error_code"] == "unreachable"
    assert move.status_code == 504 and move.json()["detail"].startswith("unreachable")
    assert client.get("/api/v1/cameras/cam-01", headers=alice.headers).json()["last_probe_result"] == "unreachable"


# ---------- live video: tokens instead of camera secrets ----------
def test_stream_session_and_media_server_auth(client, alice, registered):
    session = client.post("/api/v1/cameras/cam-01/stream", headers=alice.headers).json()
    assert session["media_path"] == "cam-cam-01-sub"
    assert session["webrtc_url"] == "http://media.test:8889/cam-cam-01-sub/whep"
    assert session["hls_url"] == "http://media.test:8888/cam-cam-01-sub/index.m3u8"
    assert "rtsp" not in str(session).lower()

    def ask(**body):
        return client.post("/api/v1/media/auth", json={"action": "read", "protocol": "webrtc", **body}).status_code

    token = session["token"]
    assert ask(path="cam-cam-01-sub", token=token) == 204
    assert ask(path="cam-cam-01-sub", query=f"token={token}") == 204
    assert ask(path="cam-cam-01-sub", user="", password=token) == 204
    assert ask(path="cam-cam-01", token=token) == 401  # token is for one path only
    assert ask(path="cam-cam-01-sub", token=token[:-2] + "xx") == 401
    assert client.post("/api/v1/media/auth", json={"action": "publish", "path": "cam-cam-01-sub", "token": token}).status_code == 401


def test_expired_token_is_refused():
    from app.media import issue_token, verify_token

    token, _ = issue_token("k", "cam-x", 1, ttl_seconds=60, now=1_000_000)
    assert verify_token("k", token, "cam-x", now=1_000_030)
    assert not verify_token("k", token, "cam-x", now=1_000_061)
    assert not verify_token("other-key", token, "cam-x", now=1_000_030)


def test_stream_is_unavailable_when_video_is_not_configured(client, alice, registered, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "media_token_secret", None)
    assert client.post("/api/v1/cameras/cam-01/stream", headers=alice.headers).status_code == 503
