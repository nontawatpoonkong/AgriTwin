"""Plot boundaries drawn after the device exists, assignment history and ownership. Requires TEST_DATABASE_URL."""

import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, update

from conftest import TEST_DATABASE_URL, owned_field_node

pytestmark = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL not set")


def boundary(lon: float = 100.50, lat: float = 13.75, d: float = 0.001) -> dict:
    """A clockwise square (the API stores it counter-clockwise), about 108 m x 108 m near Bangkok."""
    ring = [[lon, lat], [lon, lat + d], [lon + d, lat + d], [lon + d, lat], [lon, lat]]
    return {"type": "Polygon", "coordinates": [ring]}


def send(db, ts: datetime, value: float, seq: int) -> None:
    from app.ingest import ingest_message

    body = {
        "schema_version": "1.0",
        "message_id": f"node-01-plot-{seq}",
        "device_id": "node-01",
        "seq": seq,
        "ts": ts.isoformat().replace("+00:00", "Z"),
        "source": "device",
        "readings": [{"sensor_type": "soil_moisture", "value": value, "unit": "%"}],
    }
    assert ingest_message(db, "agritwin/dev/devices/node-01/telemetry", json.dumps(body)).outcome == "accepted"


# ---------- scenario 4: draw a plot right after adding the device ----------
def test_create_plot_and_assign_the_new_device_in_one_step(db, client, alice):
    owned_field_node(db, client, alice)

    response = client.post(
        "/api/v1/plots",
        json={"name": "แปลงข้าวโพด", "boundary": boundary(), "device_id": "node-01"},
        headers=alice.headers,
    )

    assert response.status_code == 201, response.text
    plot = response.json()
    assert plot["name"] == "แปลงข้าวโพด" and plot["device_ids"] == ["node-01"]
    assert plot["vertex_count"] == 4
    assert plot["area_rai"] == pytest.approx(plot["area_m2"] / 1600, abs=1e-4)  # rounded to 4 decimals
    assert 7.0 < plot["area_rai"] < 7.5  # ~0.001 deg square at 13.75 N, ellipsoidal area
    ring = plot["boundary"]["coordinates"][0]
    assert ring[0] == ring[-1] and plot["boundary"]["type"] == "Polygon"

    device = client.get("/api/v1/devices/node-01/latest", headers=alice.headers).json()
    assert device["plot"]["plot_id"] == plot["plot_id"] and device["plot"]["name"] == "แปลงข้าวโพด"

    loaded = client.get(f"/api/v1/plots/{plot['plot_id']}", headers=alice.headers).json()
    assert loaded["boundary"] == plot["boundary"]  # stored in PostgreSQL and loaded back unchanged
    assert [d["device_id"] for d in loaded["devices"]] == ["node-01"]
    assert [p["plot_id"] for p in client.get("/api/v1/plots", headers=alice.headers).json()] == [plot["plot_id"]]


def test_plot_can_exist_without_device_and_be_assigned_later(db, client, alice):
    owned_field_node(db, client, alice)
    plot = client.post("/api/v1/plots", json={"name": "A", "boundary": boundary()}, headers=alice.headers).json()
    assert plot["device_ids"] == []

    device = client.put("/api/v1/devices/node-01/plot", json={"plot_id": plot["plot_id"]}, headers=alice.headers).json()
    assert device["plot"]["plot_id"] == plot["plot_id"]
    assert client.delete("/api/v1/devices/node-01/plot", headers=alice.headers).json()["plot"] is None


# ---------- scenario 5: moving a device keeps history in the right plot ----------
def test_reassign_keeps_readings_with_the_plot_they_were_measured_in(db, client, alice):
    from app.models import DevicePlotAssignment

    owned_field_node(db, client, alice)
    plot_a = client.post("/api/v1/plots", json={"name": "A", "boundary": boundary(), "device_id": "node-01"}, headers=alice.headers).json()
    plot_b = client.post("/api/v1/plots", json={"name": "B", "boundary": boundary(lon=100.51)}, headers=alice.headers).json()

    # Back-date the first interval so readings can be placed before and after the move.
    move_at = datetime.now(timezone.utc).replace(microsecond=0)
    db.execute(update(DevicePlotAssignment).values(assigned_at=move_at - timedelta(hours=2)))
    db.commit()
    send(db, move_at - timedelta(hours=1), 30.0, 1)  # measured in plot A

    client.put("/api/v1/devices/node-01/plot", json={"plot_id": plot_b["plot_id"]}, headers=alice.headers)
    db.execute(
        update(DevicePlotAssignment).where(DevicePlotAssignment.plot_id == plot_a["plot_id"]).values(unassigned_at=move_at)
    )
    db.execute(
        update(DevicePlotAssignment).where(DevicePlotAssignment.plot_id == plot_b["plot_id"]).values(assigned_at=move_at)
    )
    db.commit()
    send(db, move_at + timedelta(seconds=30), 50.0, 2)  # measured in plot B
    send(db, move_at - timedelta(minutes=30), 35.0, 3)  # buffered: measured in A, received after the move

    def plot_values(plot_id):
        return [r["value"] for r in client.get(f"/api/v1/plots/{plot_id}/readings", headers=alice.headers).json()["readings"]]

    assert plot_values(plot_a["plot_id"]) == [30.0, 35.0]
    assert plot_values(plot_b["plot_id"]) == [50.0]
    device_values = client.get("/api/v1/devices/node-01/readings", headers=alice.headers).json()["readings"]
    assert [r["value"] for r in device_values] == [30.0, 35.0, 50.0]  # the device history is untouched

    history = client.get("/api/v1/devices/node-01/assignments", headers=alice.headers).json()
    assert [(h["plot_name"], h["unassigned_at"] is None) for h in history] == [("B", True), ("A", False)]
    open_rows = db.scalars(select(DevicePlotAssignment).where(DevicePlotAssignment.unassigned_at.is_(None))).all()
    assert len(open_rows) == 1


def test_assigning_the_same_plot_twice_is_a_no_op(db, client, alice):
    owned_field_node(db, client, alice)
    plot = client.post("/api/v1/plots", json={"name": "A", "boundary": boundary(), "device_id": "node-01"}, headers=alice.headers).json()
    client.put("/api/v1/devices/node-01/plot", json={"plot_id": plot["plot_id"]}, headers=alice.headers)
    assert len(client.get("/api/v1/devices/node-01/assignments", headers=alice.headers).json()) == 1


# ---------- scenario 6: invalid geometry ----------
@pytest.mark.parametrize(
    "geometry, code",
    [
        ({"type": "Polygon", "coordinates": [[[100.5, 13.75], [100.501, 13.751], [100.501, 13.75], [100.5, 13.751], [100.5, 13.75]]]}, "self_intersection"),
        ({"type": "Polygon", "coordinates": [[[100.5, 13.75], [100.501, 13.75], [100.5, 13.751]]]}, "too_few_vertices"),
        ({"type": "Polygon", "coordinates": [[[100.5, 13.75], [100.501, 13.75], [100.501, 13.751], [100.5, 13.751]]]}, "ring_not_closed"),
        ({"type": "Polygon", "coordinates": [[[13.75, 100.5], [13.751, 100.5], [13.751, 100.501], [13.75, 100.5]]]}, "coordinate_out_of_range"),
    ],
)
def test_invalid_boundaries_are_rejected_and_nothing_is_saved(db, client, alice, geometry, code):
    from app.models import Plot

    response = client.post("/api/v1/plots", json={"name": "bad", "boundary": geometry}, headers=alice.headers)
    assert response.status_code == 422 and response.json()["detail"].startswith(code)
    check = client.post("/api/v1/plots/validate", json={"boundary": geometry}, headers=alice.headers).json()
    assert check["valid"] is False and check["error_code"] == code
    assert db.scalars(select(Plot)).all() == []


def test_validate_endpoint_returns_area_for_a_valid_boundary(client, alice):
    check = client.post("/api/v1/plots/validate", json={"boundary": boundary()}, headers=alice.headers).json()
    assert check["valid"] is True and check["vertex_count"] == 4
    assert check["area_thai"]["rai"] == 7


def test_redraw_recomputes_area_and_keeps_devices(db, client, alice):
    owned_field_node(db, client, alice)
    plot = client.post("/api/v1/plots", json={"name": "A", "boundary": boundary(), "device_id": "node-01"}, headers=alice.headers).json()
    bigger = client.patch(
        f"/api/v1/plots/{plot['plot_id']}", json={"boundary": boundary(d=0.002), "name": "A2"}, headers=alice.headers
    ).json()
    assert bigger["name"] == "A2" and bigger["area_m2"] == pytest.approx(plot["area_m2"] * 4, rel=1e-3)
    assert bigger["device_ids"] == ["node-01"]


def test_archived_plot_disappears_and_unassigns_devices(db, client, alice):
    owned_field_node(db, client, alice)
    plot = client.post("/api/v1/plots", json={"name": "A", "boundary": boundary(), "device_id": "node-01"}, headers=alice.headers).json()
    assert client.delete(f"/api/v1/plots/{plot['plot_id']}", headers=alice.headers).status_code == 204
    assert client.get("/api/v1/plots", headers=alice.headers).json() == []
    assert client.get("/api/v1/devices/node-01/latest", headers=alice.headers).json()["plot"] is None


# ---------- scenario 7 (plots): other users ----------
def test_other_users_cannot_use_or_change_a_plot(db, client, alice, bob):
    owned_field_node(db, client, alice)
    plot = client.post("/api/v1/plots", json={"name": "A", "boundary": boundary()}, headers=alice.headers).json()
    owned_field_node(db, client, bob, device_id="node-02")
    pid = plot["plot_id"]

    assert client.get("/api/v1/plots", headers=bob.headers).json() == []
    assert client.get(f"/api/v1/plots/{pid}", headers=bob.headers).status_code == 404
    assert client.patch(f"/api/v1/plots/{pid}", json={"name": "x"}, headers=bob.headers).status_code == 404
    assert client.delete(f"/api/v1/plots/{pid}", headers=bob.headers).status_code == 404
    assert client.get(f"/api/v1/plots/{pid}/readings", headers=bob.headers).status_code == 404
    # bob cannot put his device into alice's plot, nor alice's device into his own plot
    assert client.put("/api/v1/devices/node-02/plot", json={"plot_id": pid}, headers=bob.headers).status_code == 404
    bob_plot = client.post("/api/v1/plots", json={"name": "B", "boundary": boundary()}, headers=bob.headers).json()
    assert client.put("/api/v1/devices/node-01/plot", json={"plot_id": bob_plot["plot_id"]}, headers=bob.headers).status_code == 404
    response = client.post(
        "/api/v1/plots", json={"name": "C", "boundary": boundary(), "device_id": "node-01"}, headers=bob.headers
    )
    assert response.status_code == 404
