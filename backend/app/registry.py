"""Device registry: factory registration, claiming by a user, MQTT credentials and plot assignment.

Ownership is proven by the claim code printed on the device label (QR or text), never by an MQTT
connection. Each field node gets its own MQTT username (= device_id) and a random password that is
returned once to the claiming user's app for local provisioning; only its Mosquitto hash is stored.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .contract import DEVICE_ID_PATTERN, RESERVED_DEVICE_ID_PREFIX
from .models import Device, DevicePlotAssignment, Plot, User
from .security import (
    burn_verify_time,
    hash_secret,
    mosquitto_hash,
    new_claim_code,
    new_device_password,
    normalize_claim_code,
    verify_secret,
)

CLAIMABLE_KINDS = ("field_node", "npk_portable")
MQTT_KINDS = ("field_node",)


class RegistryError(Exception):
    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def _invalid_claim() -> RegistryError:
    # One answer for unknown id, wrong code and someone else's device: ids cannot be probed.
    return RegistryError(403, "invalid_claim", "device id or claim code is not valid")


def validate_new_device_id(session: Session, device_id: str) -> None:
    if not re.fullmatch(DEVICE_ID_PATTERN, device_id):
        raise RegistryError(422, "invalid_device_id", "device id must match ^[a-z0-9][a-z0-9_-]{1,63}$")
    if device_id.startswith(RESERVED_DEVICE_ID_PREFIX):
        raise RegistryError(422, "reserved_device_id", f"device ids may not start with {RESERVED_DEVICE_ID_PREFIX}")
    if session.get(Device, device_id) is not None:
        raise RegistryError(409, "device_exists", f"device '{device_id}' already exists")


def register_device(
    session: Session, device_id: str, kind: str, display_name: str | None = None
) -> tuple[Device, str]:
    """Factory step: add an unclaimed device and return it with its claim code (shown once).

    The caller commits and prints the label text (security.label_text) for the device.
    """
    if kind not in CLAIMABLE_KINDS:
        raise RegistryError(422, "invalid_kind", f"kind must be one of {CLAIMABLE_KINDS}")
    validate_new_device_id(session, device_id)
    code = new_claim_code()
    device = Device(
        device_id=device_id,
        kind=kind,
        display_name=display_name,
        lifecycle_state="unclaimed",
        claim_code_hash=hash_secret(normalize_claim_code(code)),
    )
    session.add(device)
    session.flush()
    return device, code


@dataclass
class ClaimResult:
    device: Device
    mqtt_password: str | None  # plaintext, only for the response; never stored


def issue_mqtt_credentials(device: Device, now: datetime) -> str:
    """New random MQTT password for a field node; the previous one stops working at the next broker sync."""
    password = new_device_password()
    device.mqtt_password_hash = mosquitto_hash(password)
    device.credential_version += 1
    device.credential_issued_at = now
    return password


def claim_device(
    session: Session, user: User, device_id: str, claim_code: str, display_name: str | None = None
) -> ClaimResult:
    """Give an unclaimed device to `user` after checking the label's claim code. The caller commits.

    The same owner may claim again (e.g. the app lost the response): that issues new credentials.
    A disabled device can be claimed again by its owner, which re-enables it with new credentials.
    """
    settings = get_settings()
    now = datetime.now(timezone.utc)
    device = session.scalar(select(Device).where(Device.device_id == device_id).with_for_update())
    if device is None or device.kind not in CLAIMABLE_KINDS or device.claim_code_hash is None:
        burn_verify_time()
        raise _invalid_claim()
    if device.claim_locked_until is not None and device.claim_locked_until > now:
        raise RegistryError(429, "claim_locked", "too many wrong claim codes; try again later")
    if not verify_secret(normalize_claim_code(claim_code), device.claim_code_hash):
        device.claim_failed_attempts += 1
        if device.claim_failed_attempts >= settings.claim_max_failed_attempts:
            device.claim_locked_until = now + timedelta(minutes=settings.claim_lockout_minutes)
            device.claim_failed_attempts = 0
        session.commit()
        raise _invalid_claim()
    if device.owner_user_id is not None and device.owner_user_id != user.id:
        raise _invalid_claim()

    device.claim_failed_attempts = 0
    device.claim_locked_until = None
    if device.owner_user_id is None:
        device.owner_user_id = user.id
        device.claimed_at = now
    if display_name:
        device.display_name = display_name
    if device.lifecycle_state in ("unclaimed", "disabled"):
        device.lifecycle_state = "provisioning"
        device.disabled_at = None
    password = issue_mqtt_credentials(device, now) if device.kind in MQTT_KINDS else None
    session.flush()
    return ClaimResult(device=device, mqtt_password=password)


def disable_device(device: Device, now: datetime) -> None:
    """Revoke: the broker drops the credential at the next sync, and ingest rejects it immediately."""
    device.lifecycle_state = "disabled"
    device.disabled_at = now
    device.mqtt_password_hash = None


# ---------- plot assignment ----------
def current_assignment(session: Session, device_id: str, *, lock: bool = False) -> DevicePlotAssignment | None:
    stmt = select(DevicePlotAssignment).where(
        DevicePlotAssignment.device_id == device_id, DevicePlotAssignment.unassigned_at.is_(None)
    )
    if lock:
        stmt = stmt.with_for_update()
    return session.scalar(stmt)


def assign_to_plot(session: Session, device: Device, plot: Plot, user: User, now: datetime) -> DevicePlotAssignment:
    """Close the device's open interval (if another plot) and open one for `plot`. The caller commits.

    Readings are never moved: a reading belongs to the plot whose interval contains its measured_at.
    """
    current = current_assignment(session, device.device_id, lock=True)
    if current is not None and current.plot_id == plot.id:
        return current
    if current is not None:
        current.unassigned_at = now
        session.flush()  # the partial unique index allows one open interval per device
    assignment = DevicePlotAssignment(
        device_id=device.device_id, plot_id=plot.id, assigned_at=now, assigned_by_user_id=user.id
    )
    session.add(assignment)
    session.flush()
    return assignment


def unassign(session: Session, device: Device, now: datetime) -> bool:
    current = current_assignment(session, device.device_id, lock=True)
    if current is None:
        return False
    current.unassigned_at = now
    session.flush()
    return True
