"""Test setup.

Contract tests need nothing. Integration tests need a *disposable* PostgreSQL database given by
TEST_DATABASE_URL (env var or backend/.env). They are skipped when it is not set.
WARNING: integration tests drop and recreate all tables in that database, so the run stops unless
the database name ends with "_test" and differs from the one in DATABASE_URL.
"""

import itertools
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

import pytest
from sqlalchemy.engine import make_url

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = BACKEND_DIR.parent


def _read_dotenv_value(key: str) -> str | None:
    env_file = BACKEND_DIR / ".env"
    if not env_file.exists():
        return None
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith(f"{key}="):
            return line.split("=", 1)[1].strip()
    return None


def unsafe_test_database_reason(test_url: str | None, dev_url: str | None) -> str | None:
    """Why ``test_url`` must not be used by the destructive integration tests (None when it is safe)."""
    if not test_url:
        return None
    name = make_url(test_url).database or ""
    if not name.endswith("_test"):
        return f"TEST_DATABASE_URL points at database '{name}', whose name does not end with '_test'"
    if dev_url and make_url(dev_url).database == name:
        return f"TEST_DATABASE_URL and DATABASE_URL both point at database '{name}'"
    return None


TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL") or _read_dotenv_value("TEST_DATABASE_URL")
_UNSAFE_REASON = unsafe_test_database_reason(
    TEST_DATABASE_URL, os.environ.get("DATABASE_URL") or _read_dotenv_value("DATABASE_URL")
)

# Must happen before app modules create cached settings/engines.
if TEST_DATABASE_URL:
    os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["MQTT_ENABLED"] = "false"
# Test-only values (no real secret): camera credentials go to a throwaway folder, video URLs are fake.
_TEST_TMP = Path(tempfile.mkdtemp(prefix="agritwin-tests-"))
os.environ["CAMERA_SECRETS_FILE"] = str(_TEST_TMP / "camera_credentials.json")
os.environ["MEDIA_TOKEN_SECRET"] = "test-only-media-token-key"
os.environ["MEDIA_WEBRTC_BASE_URL"] = "http://media.test:8889"
os.environ["MEDIA_HLS_BASE_URL"] = "http://media.test:8888"
os.environ["DEVICE_MQTT_HOST"] = "10.88.0.2"
os.environ["ALLOW_SIMULATED_AUTOREGISTER"] = "true"
os.environ["SHARE_UNOWNED_SIMULATED_DEVICES"] = "false"
TEST_PASSWORD = "correct horse battery staple"  # test accounts only


def pytest_configure(config):
    if _UNSAFE_REASON:
        raise pytest.UsageError(f"{_UNSAFE_REASON}. Integration tests drop every table, so the run stops here.")


def pytest_report_header(config):
    if not TEST_DATABASE_URL:
        return "integration tests: skipped (TEST_DATABASE_URL not set)"
    url = make_url(TEST_DATABASE_URL)
    return f"integration test database: {url.database} @ {url.host}:{url.port}"


def alembic_cfg():
    from alembic.config import Config

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.attributes["database_url"] = TEST_DATABASE_URL
    return cfg


@pytest.fixture()
def db():
    """A fresh schema in the test database for every test (all tables are dropped first)."""
    from alembic import command

    from app.db import get_sessionmaker

    cfg = alembic_cfg()
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    with get_sessionmaker()() as session:
        yield session


@pytest.fixture()
def client(db):
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app()) as c:
        yield c


# ---------- accounts and devices ----------
_emails = itertools.count(1)


@dataclass
class SignedIn:
    user_id: int
    email: str
    headers: dict


@pytest.fixture()
def sign_up(db, client):
    """sign_up() -> a new user, already signed in through the API (Bearer headers in .headers)."""
    from app.auth import create_user

    def _make(email: str | None = None) -> SignedIn:
        email = email or f"user{next(_emails)}@example.test"
        user = create_user(db, email, TEST_PASSWORD)
        db.commit()
        response = client.post("/api/v1/auth/login", json={"email": email, "password": TEST_PASSWORD})
        assert response.status_code == 200, response.text
        return SignedIn(user.id, email, {"Authorization": f"Bearer {response.json()['access_token']}"})

    return _make


@pytest.fixture()
def alice(sign_up):
    return sign_up("alice@example.test")


@pytest.fixture()
def bob(sign_up):
    return sign_up("bob@example.test")


def register_device(db, device_id: str = "node-01", kind: str = "field_node") -> str:
    """Factory registration; returns the claim code (as printed on the label)."""
    from app.registry import register_device as _register

    _, code = _register(db, device_id, kind)
    db.commit()
    return code


def claim(client, who: SignedIn, device_id: str, code: str, **extra):
    return client.post("/api/v1/devices/claim", json={"device_id": device_id, "claim_code": code, **extra}, headers=who.headers)


def owned_field_node(db, client, who: SignedIn, device_id: str = "node-01") -> dict:
    """A field node claimed by `who`; returns the claim response (with the one-time provisioning bundle)."""
    response = claim(client, who, device_id, register_device(db, device_id))
    assert response.status_code == 200, response.text
    return response.json()
