"""Unit tests (no database): secrets handling, plot geometry and the device contract additions."""

import json
import math

import pytest
from pydantic import ValidationError

from app import geo
from app.contract import (
    EXTRA_SCHEMAS,
    AckV1,
    StatusV1,
    TelemetryV1,
    device_id_from_topic,
    device_topic,
    parse_device_topic,
)
from app.security import (
    hash_secret,
    label_text,
    mosquitto_hash,
    new_claim_code,
    normalize_claim_code,
    token_digest,
    verify_mosquitto_hash,
    verify_secret,
)
from conftest import REPO_DIR

# Produced by `mosquitto_passwd -b` of eclipse-mosquitto 2.1.2 for user agt-test-user and the
# dummy password "not-a-real-secret" (a published test vector, not a credential).
MOSQUITTO_VECTOR = (
    "$7$1000$Ebjd/kfZNOrp9p9rYTQboT9kkPvuGcKvXiq+7/oNjSS3ow9F0KQ/rldwHXH7qtltx+r/YrFwGPo/2p2b5fQJOQ==$"
    "mq5hipH05V5TCXo95FYhY+jLWaK01saf3YOuA9pNBp0hVJ4TTaKX7lJK5iGFZ04HRfRpRpVd4fuuGxM2gPRI7w=="
)


# ---------- security ----------
def test_mosquitto_hash_matches_mosquitto_passwd():
    assert verify_mosquitto_hash("not-a-real-secret", MOSQUITTO_VECTOR)
    assert not verify_mosquitto_hash("wrong", MOSQUITTO_VECTOR)
    salt_b64 = MOSQUITTO_VECTOR.split("$")[3]
    import base64

    assert mosquitto_hash("not-a-real-secret", salt=base64.b64decode(salt_b64)) == MOSQUITTO_VECTOR


def test_new_mosquitto_hashes_are_salted_and_never_contain_the_password():
    first, second = mosquitto_hash("pw-123456"), mosquitto_hash("pw-123456")
    assert first != second and first.startswith("$7$1000$") and "pw-123456" not in first
    assert verify_mosquitto_hash("pw-123456", first)


def test_scrypt_secret_round_trip_and_bad_hashes():
    encoded = hash_secret("correct horse battery staple")
    assert encoded.startswith("scrypt$") and "correct" not in encoded
    assert verify_secret("correct horse battery staple", encoded)
    assert not verify_secret("correct horse battery stapler", encoded)
    for bad in (None, "", "plain", "scrypt$1$2$3$!!$!!", "bcrypt$x$y$z$a$b"):
        assert not verify_secret("anything", bad)


def test_claim_codes_are_readable_and_forgiving_when_typed():
    code = new_claim_code()
    assert len(code) == 14 and code[4] == code[9] == "-"
    assert normalize_claim_code(code.lower().replace("-", " ")) == code.replace("-", "")
    assert normalize_claim_code("o1l0-IOLX") == "0110101X"  # O->0, I/L->1 (Crockford)
    assert label_text("node-0001", code) == f"AGT1:node-0001:{code}"


def test_token_digest_is_sha256_hex():
    assert len(token_digest("abc")) == 64 and token_digest("abc") != token_digest("abd")


# ---------- geometry ----------
def square(lon: float, lat: float, d: float, *, clockwise: bool = False) -> dict:
    ring = [[lon, lat], [lon + d, lat], [lon + d, lat + d], [lon, lat + d], [lon, lat]]
    return {"type": "Polygon", "coordinates": [list(reversed(ring)) if clockwise else ring]}


def exact_quadrangle_m2(lon1, lat1, lon2, lat2) -> float:
    """Exact ellipsoidal area of a latitude/longitude quadrangle (independent reference)."""
    return math.radians(lon2 - lon1) * geo.WGS84_A**2 / 2 * (geo._q(math.radians(lat2)) - geo._q(math.radians(lat1)))


@pytest.mark.parametrize("lat", [0.0, 13.75, 18.8, 45.0])
def test_area_matches_the_exact_ellipsoidal_formula(lat):
    info = geo.validate_polygon(square(100.5, lat, 0.01))
    exact = exact_quadrangle_m2(100.5, lat, 100.51, lat + 0.01)
    assert abs(info.area_m2 - exact) / exact < 1e-6


def test_area_is_not_degree_arithmetic():
    """A 0.001 x 0.001 degree square shrinks with latitude (about cos(lat) on the ellipsoid);
    area computed from raw degrees would give the same number everywhere."""
    equator = geo.validate_polygon(square(100.5, 0.0, 0.001)).area_m2
    north = geo.validate_polygon(square(100.5, 60.0, 0.001)).area_m2
    exact_ratio = exact_quadrangle_m2(100.5, 60.0, 100.501, 60.001) / exact_quadrangle_m2(100.5, 0.0, 100.501, 0.001)
    assert north / equator == pytest.approx(exact_ratio, rel=1e-6)
    assert north / equator == pytest.approx(0.5, abs=0.01)


def test_rai_conversion():
    lat, lon = 13.75, 100.5
    d_lat = 40 / 110_700
    d_lon = 40 / (111_320 * math.cos(math.radians(lat)))
    info = geo.validate_polygon(
        {"type": "Polygon", "coordinates": [[[lon, lat], [lon + d_lon, lat], [lon + d_lon, lat + d_lat], [lon, lat + d_lat], [lon, lat]]]}
    )
    assert info.area_rai == pytest.approx(1.0, abs=0.01)  # 40 m x 40 m = 1 rai = 1,600 m^2
    assert geo.rai_ngan_wa(1600 * 2 + 400 * 3 + 4 * 50.5) == (2, 3, 50.5)


def test_clockwise_rings_are_stored_counter_clockwise_and_closed():
    info = geo.validate_polygon(square(100.5, 13.75, 0.001, clockwise=True))
    ring = info.ring
    assert ring[0] == ring[-1] and info.vertex_count == 4
    signed = sum(ring[i][0] * ring[i + 1][1] - ring[i + 1][0] * ring[i][1] for i in range(len(ring) - 1))
    assert signed > 0


@pytest.mark.parametrize(
    "geometry, code",
    [
        ({"type": "Point", "coordinates": [100, 13]}, "not_a_polygon"),
        ({"type": "Polygon", "coordinates": [[[100, 13], [100.001, 13], [100, 13.001]]]}, "too_few_vertices"),
        ({"type": "Polygon", "coordinates": [[[100, 13], [100.001, 13], [100.001, 13.001], [100, 13.001]]]}, "ring_not_closed"),
        (  # bow tie
            {"type": "Polygon", "coordinates": [[[100, 13], [100.001, 13.001], [100.001, 13], [100, 13.001], [100, 13]]]},
            "self_intersection",
        ),
        ({"type": "Polygon", "coordinates": [[[200, 13], [100.001, 13], [100.001, 13.001], [200, 13]]]}, "coordinate_out_of_range"),
        ({"type": "Polygon", "coordinates": [[["a", 13], [100.001, 13], [100.001, 13.001], ["a", 13]]]}, "invalid_position"),
        ({"type": "Polygon", "coordinates": [[[100, 13], [100, 13], [100.001, 13.001], [100.001, 13], [100, 13]]]}, "repeated_vertex"),
        (  # all points on one line: no area
            {"type": "Polygon", "coordinates": [[[100, 13], [100.001, 13], [100.002, 13], [100, 13]]]},
            "area_too_small",
        ),
        (
            {"type": "Polygon", "coordinates": [square(100, 13, 0.01)["coordinates"][0], square(100.002, 13.002, 0.001)["coordinates"][0]]},
            "holes_not_supported",
        ),
        (square(100, 13, 2.0), "too_large"),
    ],
)
def test_invalid_polygons_are_rejected(geometry, code):
    with pytest.raises(geo.GeometryError) as exc:
        geo.validate_polygon(geometry)
    assert exc.value.code == code


# ---------- contract additions ----------
def valid_telemetry() -> dict:
    return json.loads((REPO_DIR / "contracts/examples/telemetry.valid.json").read_text(encoding="utf-8"))


def test_device_source_is_accepted():
    data = valid_telemetry()
    data["source"] = "device"
    assert TelemetryV1.model_validate(data).source == "device"


def test_status_and_ack_payloads():
    status = StatusV1.model_validate({"schema_version": "1.0", "device_id": "node-01", "state": "offline"})
    assert status.ts is None  # the LWT has no time
    with pytest.raises(ValidationError):
        StatusV1.model_validate({"schema_version": "1.0", "device_id": "node-01", "state": "sleeping"})
    ack = AckV1(schema_version="1.0", message_id="m-1", outcome="accepted", received_at="2026-11-16T00:00:00Z")
    assert json.loads(ack.model_dump_json(exclude_none=True)) == {
        "schema_version": "1.0",
        "message_id": "m-1",
        "outcome": "accepted",
        "received_at": "2026-11-16T00:00:00Z",
    }


def test_topics():
    assert device_topic("prod", "node-01", "ack") == "agritwin/prod/devices/node-01/ack"
    assert parse_device_topic("agritwin/prod/devices/node-01/status") == ("prod", "node-01", "status")
    assert parse_device_topic("agritwin/prod/gateways/gw/devices/node-01/telemetry") is None
    assert device_id_from_topic("agritwin/prod/devices/node-01/ack") is None


@pytest.mark.parametrize("name, model", list(EXTRA_SCHEMAS.items()))
def test_device_schema_files_are_up_to_date(name, model):
    """If this fails: cd backend && python -m app.contract --write"""
    on_disk = json.loads((REPO_DIR / "contracts" / name).read_text(encoding="utf-8"))
    assert on_disk == model.model_json_schema()
