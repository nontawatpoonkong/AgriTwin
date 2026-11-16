"""Portable NPK measurements captured offline and synced later (idempotent). Requires TEST_DATABASE_URL.

No BLE device is involved: the tests send what the app would upload after reading the device's queue.
"""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import func, select

from conftest import TEST_DATABASE_URL, claim, register_device

pytestmark = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL not set")

URL = "/api/v1/npk/measurements/batch"


@pytest.fixture()
def npk_device(db, client, alice):
    response = claim(client, alice, "npk-01", register_device(db, "npk-01", kind="npk_portable"))
    assert response.status_code == 200
    return "npk-01"


def measurement(mid: str = "m-0001", n: float = 12.0, **extra) -> dict:
    """Units are whatever the device documents; the server stores them as given."""
    return {
        "measurement_id": mid,
        "measured_at": "2026-11-15T08:30:00+07:00",
        "readings": [
            {"parameter": "nitrogen", "value": n, "unit": "mg/kg"},
            {"parameter": "phosphorus", "value": 7.0, "unit": "mg/kg"},
            {"parameter": "potassium", "value": 30.0, "unit": "mg/kg"},
            {"parameter": "ec", "value": 210.0, "unit": "uS/cm", "raw_value": 1023},
            {"parameter": "ph", "value": 6.4, "unit": "pH"},
        ],
        "location": {"latitude": 13.7501, "longitude": 100.5002, "accuracy_m": 4.5, "source": "phone_gps",
                     "acquired_at": "2026-11-15T01:29:50Z"},
        **extra,
    }


def upload(client, who, device_id, items, via="app_ble"):
    return client.post(URL, json={"device_id": device_id, "synced_via": via, "measurements": items}, headers=who.headers)


def stored(db) -> int:
    from app.models import NpkMeasurement

    return db.scalar(select(func.count()).select_from(NpkMeasurement))


# ---------- scenario 11: no plot needed ----------
def test_save_measurement_without_plot(db, client, alice, npk_device):
    response = upload(client, alice, npk_device, [measurement()])

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["accepted"] == 1 and body["results"][0]["outcome"] == "accepted"
    rows = client.get("/api/v1/npk/measurements", headers=alice.headers).json()
    assert len(rows) == 1
    row = rows[0]
    assert row["plot_id"] is None
    assert row["measured_at"] == "2026-11-15T01:30:00Z"  # converted to UTC, measurement time kept
    assert row["location_source"] == "phone_gps" and row["latitude"] == 13.7501
    units = {r["parameter"]: r["unit"] for r in row["readings"]}
    assert units == {"nitrogen": "mg/kg", "phosphorus": "mg/kg", "potassium": "mg/kg", "ec": "uS/cm", "ph": "pH"}
    assert next(r for r in row["readings"] if r["parameter"] == "ec")["raw_value"] == 1023


def test_measurement_without_location_is_fine(db, client, alice, npk_device):
    item = measurement()
    del item["location"]
    assert upload(client, alice, npk_device, [item]).json()["accepted"] == 1


# ---------- scenario 12: the same measurement synced twice ----------
def test_same_measurement_twice_is_stored_once(db, client, alice, npk_device):
    first = upload(client, alice, npk_device, [measurement("m-1"), measurement("m-2")]).json()
    again = upload(client, alice, npk_device, [measurement("m-1"), measurement("m-2"), measurement("m-3")]).json()

    assert (first["accepted"], first["duplicate"]) == (2, 0)
    assert (again["accepted"], again["duplicate"]) == (1, 2)
    assert stored(db) == 3


def test_same_id_twice_in_one_batch(db, client, alice, npk_device):
    body = upload(client, alice, npk_device, [measurement("m-1"), measurement("m-1")]).json()
    assert [r["outcome"] for r in body["results"]] == ["accepted", "duplicate"]
    assert stored(db) == 1


def test_same_id_with_different_content_is_a_conflict_not_an_overwrite(db, client, alice, npk_device):
    upload(client, alice, npk_device, [measurement("m-1", n=12.0)])
    body = upload(client, alice, npk_device, [measurement("m-1", n=99.0)]).json()
    assert body["conflict"] == 1 and body["results"][0]["outcome"] == "conflict"
    rows = client.get("/api/v1/npk/measurements", headers=alice.headers).json()
    assert next(r for r in rows[0]["readings"] if r["parameter"] == "nitrogen")["value"] == 12.0


@pytest.mark.parametrize(
    "values, expected",
    [([12.0, 99.0], ["accepted", "conflict"]), ([12.0, 12.0], ["accepted", "duplicate"])],
)
def test_concurrent_same_id_checks_content(db, client, alice, npk_device, monkeypatch, values, expected):
    from sqlalchemy.orm import Session

    barrier = Barrier(2)
    original_scalars = Session.scalars

    def synchronized_scalars(session, statement, *args, **kwargs):
        result = original_scalars(session, statement, *args, **kwargs)
        query = str(statement)
        if "FROM npk_measurements" in query and "measurement_id IN" in query:
            barrier.wait(timeout=10)  # both requests observed no existing measurement
        return result

    monkeypatch.setattr(Session, "scalars", synchronized_scalars)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(
            lambda n: upload(client, alice, npk_device, [measurement("concurrent-1", n=n)]),
            values,
        ))
    assert all(r.status_code == 200 for r in responses)
    assert sorted(r.json()["results"][0]["outcome"] for r in responses) == expected
    assert stored(db) == 1


def test_attach_a_plot_later(db, client, alice, npk_device):
    upload(client, alice, npk_device, [measurement("m-1")])
    plot = client.post(
        "/api/v1/plots",
        json={"name": "A", "boundary": {"type": "Polygon", "coordinates": [[[100.5, 13.75], [100.501, 13.75], [100.501, 13.751], [100.5, 13.751], [100.5, 13.75]]]}},
        headers=alice.headers,
    ).json()
    row_id = client.get("/api/v1/npk/measurements", headers=alice.headers).json()[0]["id"]
    linked = client.patch(f"/api/v1/npk/measurements/{row_id}", json={"plot_id": plot["plot_id"]}, headers=alice.headers)
    assert linked.json()["plot_id"] == plot["plot_id"]
    by_plot = client.get("/api/v1/npk/measurements", params={"plot_id": plot["plot_id"]}, headers=alice.headers).json()
    assert len(by_plot) == 1


@pytest.mark.parametrize(
    "mutate",
    [
        lambda m: m["readings"].append({"parameter": "nitrogen", "value": 1, "unit": "mg/kg"}),  # parameter twice
        lambda m: m["readings"].append({"parameter": "sulfur", "value": 1, "unit": "mg/kg"}),  # unknown parameter
        lambda m: m.update(measured_at="2026-11-15T08:30:00"),  # no timezone
        lambda m: m["location"].update(latitude=95),
        lambda m: m["readings"][0].update(unit=""),
    ],
)
def test_invalid_measurements_are_rejected(db, client, alice, npk_device, mutate):
    item = measurement()
    mutate(item)
    assert upload(client, alice, npk_device, [item]).status_code == 422
    assert stored(db) == 0


def test_other_users_and_non_npk_devices(db, client, alice, bob, npk_device):
    assert upload(client, bob, npk_device, [measurement()]).status_code == 404
    claim(client, alice, "node-01", register_device(db, "node-01"))
    assert upload(client, alice, "node-01", [measurement()]).status_code == 409
    upload(client, alice, npk_device, [measurement("m-1")])
    row_id = client.get("/api/v1/npk/measurements", headers=alice.headers).json()[0]["id"]
    assert client.get("/api/v1/npk/measurements", headers=bob.headers).json() == []
    assert client.patch(f"/api/v1/npk/measurements/{row_id}", json={"plot_id": None}, headers=bob.headers).status_code == 404
