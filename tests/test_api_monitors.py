import respx

from app.config import settings
from tests.conftest import make_monitor, register

URL = "https://api.example.com/health"


def test_create_list_get_update_delete(client, auth):
    m = make_monitor(client, auth, name="API", url=URL)
    assert m["status"] == "pending" and m["expected_status_codes"] == "200-299"

    listed = client.get("/api/monitors", headers=auth).json()
    assert [x["id"] for x in listed] == [m["id"]]

    resp = client.patch(
        f"/api/monitors/{m['id']}",
        json={"name": "Public API", "interval_seconds": 300},
        headers=auth,
    )
    assert resp.status_code == 200
    assert resp.json()["name"] == "Public API" and resp.json()["interval_seconds"] == 300

    assert client.delete(f"/api/monitors/{m['id']}", headers=auth).status_code == 204
    assert client.get(f"/api/monitors/{m['id']}", headers=auth).status_code == 404


def test_users_cannot_see_each_others_monitors(client, auth):
    m = make_monitor(client, auth)
    other = register(client, "mallory@example.com")
    assert client.get(f"/api/monitors/{m['id']}", headers=other).status_code == 404
    assert client.delete(f"/api/monitors/{m['id']}", headers=other).status_code == 404
    assert client.get("/api/monitors", headers=other).json() == []


def test_validation_errors(client, auth):
    bad = [
        {"name": "x", "url": "not a url"},
        {"name": "x", "url": URL, "interval_seconds": 5},
        {"name": "x", "url": URL, "expected_status_codes": "2xx"},
        {"name": "x", "url": URL, "method": "DELETE"},
        {"name": "x", "url": "http://127.0.0.1:5432/"},
        {"name": "x", "url": "http://169.254.169.254/latest/meta-data/"},
    ]
    for body in bad:
        assert client.post("/api/monitors", json=body, headers=auth).status_code == 422, body


def test_plan_limit(client, auth, monkeypatch):
    monkeypatch.setattr(settings, "max_monitors_per_user", 2)
    make_monitor(client, auth)
    make_monitor(client, auth)
    resp = client.post("/api/monitors", json={"name": "3", "url": URL}, headers=auth)
    assert resp.status_code == 403


@respx.mock
def test_check_now_records_result_and_updates_state(client, auth):
    respx.get(URL).respond(200, text="ok")
    m = make_monitor(client, auth, url=URL)
    resp = client.post(f"/api/monitors/{m['id']}/check", headers=auth)
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "up"
    assert body["last_checked_at"] is not None

    checks = client.get(f"/api/monitors/{m['id']}/checks", headers=auth).json()
    assert len(checks) == 1 and checks[0]["status_code"] == 200

    stats = client.get(f"/api/monitors/{m['id']}/stats?days=7", headers=auth).json()
    assert stats["last_24h"]["uptime_pct"] == 100.0
    assert len(stats["daily"]) == 7 and stats["daily"][-1]["checks"] == 1


@respx.mock
def test_outage_creates_incident_visible_in_api(client, auth):
    route = respx.get(URL).respond(500)
    m = make_monitor(client, auth, url=URL, failure_threshold=2)
    client.post(f"/api/monitors/{m['id']}/check", headers=auth)
    assert client.get(f"/api/monitors/{m['id']}/incidents", headers=auth).json() == []
    down = client.post(f"/api/monitors/{m['id']}/check", headers=auth).json()
    assert down["status"] == "down"

    incidents = client.get(f"/api/monitors/{m['id']}/incidents", headers=auth).json()
    assert len(incidents) == 1 and incidents[0]["resolved_at"] is None

    route.respond(200)
    up = client.post(f"/api/monitors/{m['id']}/check", headers=auth).json()
    assert up["status"] == "up"
    resolved = client.get(f"/api/monitors/{m['id']}/incidents", headers=auth).json()[0]
    assert resolved["resolved_at"] is not None and resolved["duration_seconds"] >= 0


def test_pause_and_resume(client, auth):
    m = make_monitor(client, auth)
    paused = client.post(f"/api/monitors/{m['id']}/pause", headers=auth).json()
    assert paused["is_paused"] is True
    resumed = client.post(f"/api/monitors/{m['id']}/resume", headers=auth).json()
    assert resumed["is_paused"] is False and resumed["status"] == "pending"


def test_clearing_keyword_with_empty_string(client, auth):
    m = make_monitor(client, auth, keyword="Welcome")
    resp = client.patch(f"/api/monitors/{m['id']}", json={"keyword": ""}, headers=auth)
    assert resp.json()["keyword"] is None
