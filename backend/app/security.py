"""Secrets handling with the standard library only (AGENTS.md rule 9: no new packages).

- user passwords and device claim codes: scrypt with a random salt
- session tokens: random opaque strings; the database stores only their SHA-256
- device MQTT passwords: Mosquitto password-file format `$7$` (PBKDF2-HMAC-SHA512), so the broker's
  password file can be generated from the database without ever storing the password itself
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from functools import lru_cache

# scrypt cost: 16 MiB of memory per hash (128 * r * n bytes); well inside hashlib's 32 MiB default.
SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32

# Mosquitto 2.1 writes `$7$1000$<64-byte salt>$<64-byte hash>` (checked against mosquitto_passwd 2.1.2).
MOSQUITTO_ITERATIONS = 1000
MOSQUITTO_SALT_BYTES = 64

# Crockford base32 without I, L, O, U: easy to read off a label and to type.
CLAIM_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
CLAIM_CODE_LENGTH = 12  # 60 bits
_CLAIM_ALIASES = str.maketrans({"O": "0", "I": "1", "L": "1"})


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.b64decode(text.encode("ascii"), validate=True)


# ---------- passwords and claim codes ----------
def hash_secret(secret: str) -> str:
    """scrypt hash of a password or claim code, as `scrypt$n$r$p$salt$hash`."""
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(
        secret.encode("utf-8"), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=SCRYPT_DKLEN
    )
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${_b64(salt)}${_b64(derived)}"


def verify_secret(secret: str, encoded: str | None) -> bool:
    """True if `secret` matches `encoded`. Malformed or missing hashes never match."""
    if not encoded:
        return False
    try:
        scheme, n, r, p, salt_b64, derived_b64 = encoded.split("$")
        if scheme != "scrypt":
            return False
        expected = _unb64(derived_b64)
        derived = hashlib.scrypt(
            secret.encode("utf-8"), salt=_unb64(salt_b64), n=int(n), r=int(r), p=int(p), dklen=len(expected)
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(derived, expected)


@lru_cache
def _dummy_hash() -> str:
    return hash_secret(secrets.token_urlsafe(16))


def burn_verify_time() -> None:
    """Spend the same time as a real check, so an unknown account cannot be told apart by timing."""
    verify_secret("not-the-password", _dummy_hash())


# ---------- session tokens ----------
def new_session_token() -> str:
    return secrets.token_urlsafe(32)


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# ---------- device claim codes ----------
def new_claim_code() -> str:
    """Random 12-character code shown on the device label, formatted XXXX-XXXX-XXXX."""
    raw = "".join(secrets.choice(CLAIM_ALPHABET) for _ in range(CLAIM_CODE_LENGTH))
    return f"{raw[0:4]}-{raw[4:8]}-{raw[8:12]}"


def normalize_claim_code(code: str) -> str:
    """Upper-case, drop spaces and dashes, and read O as 0 and I/L as 1 (Crockford base32)."""
    return code.upper().replace("-", "").replace(" ", "").translate(_CLAIM_ALIASES)


def label_text(device_id: str, claim_code: str) -> str:
    """Text printed on the device label and encoded in its QR code."""
    return f"AGT1:{device_id}:{claim_code}"


# ---------- device MQTT credentials ----------
def new_device_password() -> str:
    return secrets.token_urlsafe(24)


def mosquitto_hash(password: str, *, salt: bytes | None = None, iterations: int = MOSQUITTO_ITERATIONS) -> str:
    """Password-file hash in Mosquitto's `$7$` format (PBKDF2-HMAC-SHA512)."""
    salt = salt if salt is not None else secrets.token_bytes(MOSQUITTO_SALT_BYTES)
    derived = hashlib.pbkdf2_hmac("sha512", password.encode("utf-8"), salt, iterations, 64)
    return f"$7${iterations}${_b64(salt)}${_b64(derived)}"


def verify_mosquitto_hash(password: str, encoded: str) -> bool:
    try:
        _, alg, iterations, salt_b64, derived_b64 = encoded.split("$")
        if alg != "7":
            return False
        expected = _unb64(derived_b64)
        derived = hashlib.pbkdf2_hmac("sha512", password.encode("utf-8"), _unb64(salt_b64), int(iterations), 64)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(derived, expected)
