import mongomock
import pytest

from api.ingest import grid_cell, normalize
from api.server import create_app


@pytest.fixture
def client():
    app = create_app(mongomock.MongoClient()["test"])
    return app.test_client()


def state(box_id, link, lat=5.36, lon=-3.99):
    return {"box_id": box_id, "active_link": link, "lat": lat, "lon": lon, "fiber_up": link == "fiber"}


def test_ingest_state_and_list(client):
    assert client.post("/api/ingest", json=state("b1", "fiber")).json["accepted"] == 1
    boxes = client.get("/api/boxes").json
    assert boxes[0]["box_id"] == "b1" and boxes[0]["active_link"] == "fiber"


def test_single_box_down_is_not_an_area_outage(client):
    client.post("/api/ingest", json=state("b1", "cellular"))
    assert client.get("/api/incidents").json == []


def test_area_outage_opens_and_closes(client):
    client.post("/api/ingest", json=state("b1", "cellular"))
    client.post("/api/ingest", json=state("b2", "cellular", 5.361, -3.991))
    inc = client.get("/api/incidents").json
    assert len(inc) == 1 and inc[0]["box_count"] == 2
    client.post("/api/ingest", json=state("b1", "fiber"))
    client.post("/api/ingest", json=state("b2", "fiber", 5.361, -3.991))
    assert client.get("/api/incidents").json == []
    assert client.get("/api/incidents?status=all").json[0]["status"] == "closed"


def test_iotda_forwarding_format(client):
    payload = {
        "resource": "device.property", "event": "report",
        "notify_data": {"header": {"device_id": "iot-1"},
                        "body": {"services": [{"service_id": "AyonsaPhiBox",
                                               "properties": {"active_link": "fiber", "lat": 5.3, "lon": -4.0}}]}},
    }
    assert client.post("/api/ingest", json=payload).json["accepted"] == 1
    assert client.get("/api/boxes/iot-1").json["active_link"] == "fiber"


def test_failover_event_and_stats(client):
    client.post("/api/ingest", json=state("b1", "fiber"))
    client.post("/api/ingest", json={"box_id": "b1", "event_id": "e1", "type": "failover", "from_link": "fiber",
                                     "to_link": "cellular", "switch_duration_s": 6.4})
    s = client.get("/api/stats").json
    assert s["failovers_total"] == 1 and s["failover_median_s"] == 6.4
    assert s["by_link"]["cellular"] == 1


def test_helpers():
    assert grid_cell(5.3612, -3.9904) == "5.36,-3.99"
    assert normalize({"foo": 1}) == []
