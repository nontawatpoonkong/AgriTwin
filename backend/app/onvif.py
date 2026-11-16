"""Minimal ONVIF client for status and pan/tilt (standard library only: http.client + ElementTree).

Only what AgriTwin needs: GetSystemDateAndTime (reachability, no auth), GetCapabilities (service
addresses, PTZ support), GetProfiles (profile token), PTZ ContinuousMove and Stop. Requests use
WS-Security UsernameToken with PasswordDigest. Tapo cameras expose ONVIF on port 2020 and support
Profile S; whether a given camera model and firmware accepts PTZ commands must be checked on the
device (docs/VPN_CAMERA_STREAMING.md).

Errors never contain the username or password: callers get an OnvifError with a short code.
"""

from __future__ import annotations

import base64
import hashlib
import http.client
import secrets
import socket
import xml.etree.ElementTree as ET
from collections.abc import Callable
from datetime import datetime, timezone
from urllib.parse import urlsplit

NS = {
    "s": "http://www.w3.org/2003/05/soap-envelope",
    "tds": "http://www.onvif.org/ver10/device/wsdl",
    "trt": "http://www.onvif.org/ver10/media/wsdl",
    "tptz": "http://www.onvif.org/ver20/ptz/wsdl",
    "tt": "http://www.onvif.org/ver10/schema",
}
DEVICE_SERVICE_PATH = "/onvif/device_service"

# transport(host, port, path, body, timeout) -> (http_status, response_body)
Transport = Callable[[str, int, str, bytes, float], tuple[int, bytes]]


class OnvifError(Exception):
    """code: unreachable | auth_failed | not_supported | bad_response"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def http_transport(host: str, port: int, path: str, body: bytes, timeout: float) -> tuple[int, bytes]:
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request("POST", path, body=body, headers={"Content-Type": "application/soap+xml; charset=utf-8"})
        response = conn.getresponse()
        return response.status, response.read(1_000_000)
    finally:
        conn.close()


def _envelope(body: str, security: str = "") -> bytes:
    header = f"<s:Header>{security}</s:Header>" if security else ""
    return (
        f'<?xml version="1.0" encoding="UTF-8"?><s:Envelope xmlns:s="{NS["s"]}">{header}<s:Body>{body}</s:Body>'
        "</s:Envelope>"
    ).encode("utf-8")


def _xml_escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def password_digest(nonce: bytes, created: str, password: str) -> str:
    """WS-Security PasswordDigest = Base64(SHA-1(nonce + created + password))."""
    return base64.b64encode(hashlib.sha1(nonce + created.encode() + password.encode()).digest()).decode()


class OnvifClient:
    def __init__(
        self,
        host: str,
        port: int,
        username: str | None,
        password: str | None,
        *,
        timeout: float = 4.0,
        transport: Transport = http_transport,
    ):
        self.host = host
        self.port = port
        self._username = username
        self._password = password
        self.timeout = timeout
        self._transport = transport
        self._paths: dict[str, str] | None = None

    # ---------- plumbing ----------
    def _security(self) -> str:
        if not self._username or self._password is None:
            raise OnvifError("auth_failed", "camera credentials are not set")
        nonce = secrets.token_bytes(16)
        created = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        digest = password_digest(nonce, created, self._password)
        return (
            '<Security s:mustUnderstand="1" '
            'xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd">'
            f"<UsernameToken><Username>{_xml_escape(self._username)}</Username>"
            '<Password Type="http://docs.oasis-open.org/wss/2004/01/'
            f'oasis-200401-wss-username-token-profile-1.0#PasswordDigest">{digest}</Password>'
            '<Nonce EncodingType="http://docs.oasis-open.org/wss/2004/01/'
            f'oasis-200401-wss-soap-message-security-1.0#Base64Binary">{base64.b64encode(nonce).decode()}</Nonce>'
            '<Created xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd">'
            f"{created}</Created></UsernameToken></Security>"
        )

    def _call(self, path: str, body: str, *, auth: bool = True) -> ET.Element:
        payload = _envelope(body, self._security() if auth else "")
        try:
            status, raw = self._transport(self.host, self.port, path, payload, self.timeout)
        except (OSError, socket.timeout, http.client.HTTPException):
            raise OnvifError("unreachable", "camera did not answer (check the camera and the VPN)") from None
        try:
            root = ET.fromstring(raw) if raw else None
        except ET.ParseError:
            root = None
        fault = root.find(".//s:Fault", NS) if root is not None else None
        if status in (401, 403) or (fault is not None and "NotAuthorized" in ET.tostring(fault, encoding="unicode")):
            raise OnvifError("auth_failed", "camera rejected the credentials")
        if fault is not None:
            text = ET.tostring(fault, encoding="unicode")
            if "ActionNotSupported" in text or "NoPTZProfile" in text or "NotSupported" in text:
                raise OnvifError("not_supported", "camera does not support this command")
            raise OnvifError("bad_response", "camera returned a SOAP fault")
        if status != 200 or root is None:
            raise OnvifError("bad_response", f"camera answered HTTP {status}")
        return root

    def _service_paths(self) -> dict[str, str]:
        if self._paths is None:
            root = self._call(
                DEVICE_SERVICE_PATH, f'<GetCapabilities xmlns="{NS["tds"]}"><Category>All</Category></GetCapabilities>'
            )
            paths = {}
            for name in ("Media", "PTZ"):
                xaddr = root.find(f".//tt:{name}/tt:XAddr", NS)
                if xaddr is not None and xaddr.text:
                    paths[name] = urlsplit(xaddr.text.strip()).path or DEVICE_SERVICE_PATH
            self._paths = paths
        return self._paths

    # ---------- commands ----------
    def ping(self) -> datetime | None:
        """Reachability check without credentials (GetSystemDateAndTime). Returns the camera's UTC time."""
        root = self._call(DEVICE_SERVICE_PATH, f'<GetSystemDateAndTime xmlns="{NS["tds"]}"/>', auth=False)
        utc = root.find(".//tt:UTCDateTime", NS)
        if utc is None:
            return None
        try:
            d, t = utc.find("tt:Date", NS), utc.find("tt:Time", NS)
            return datetime(
                int(d.findtext("tt:Year", namespaces=NS)),
                int(d.findtext("tt:Month", namespaces=NS)),
                int(d.findtext("tt:Day", namespaces=NS)),
                int(t.findtext("tt:Hour", namespaces=NS)),
                int(t.findtext("tt:Minute", namespaces=NS)),
                int(t.findtext("tt:Second", namespaces=NS)),
                tzinfo=timezone.utc,
            )
        except (AttributeError, TypeError, ValueError):
            return None

    def ptz_supported(self) -> bool:
        return "PTZ" in self._service_paths()

    def profile_token(self) -> str:
        path = self._service_paths().get("Media")
        if path is None:
            raise OnvifError("not_supported", "camera has no ONVIF media service")
        root = self._call(path, f'<GetProfiles xmlns="{NS["trt"]}"/>')
        profile = root.find(".//trt:Profiles", NS)
        if profile is None or not profile.get("token"):
            raise OnvifError("bad_response", "camera returned no media profile")
        return profile.get("token")

    def continuous_move(self, pan: float, tilt: float, timeout_ms: int) -> None:
        path = self._service_paths().get("PTZ")
        if path is None:
            raise OnvifError("not_supported", "camera has no ONVIF PTZ service")
        token = self.profile_token()
        seconds = max(0.1, min(timeout_ms / 1000, 10.0))
        self._call(
            path,
            f'<ContinuousMove xmlns="{NS["tptz"]}"><ProfileToken>{_xml_escape(token)}</ProfileToken>'
            f'<Velocity><PanTilt xmlns="{NS["tt"]}" x="{pan:.3f}" y="{tilt:.3f}"/></Velocity>'
            f"<Timeout>PT{seconds:.1f}S</Timeout></ContinuousMove>",
        )

    def stop(self) -> None:
        path = self._service_paths().get("PTZ")
        if path is None:
            raise OnvifError("not_supported", "camera has no ONVIF PTZ service")
        token = self.profile_token()
        self._call(
            path,
            f'<Stop xmlns="{NS["tptz"]}"><ProfileToken>{_xml_escape(token)}</ProfileToken>'
            "<PanTilt>true</PanTilt><Zoom>false</Zoom></Stop>",
        )
