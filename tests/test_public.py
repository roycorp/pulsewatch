import respx

from tests.conftest import make_monitor


def set_slug(client, auth, slug="acme"):
    client.patch("/api/me/status-page", json={"slug": slug, "title": "Acme Status"}, headers=auth)


def test_unknown_slug_404(client):
    assert client.get("/api/status/nope").status_code == 404
    assert client.get("/status/nope").status_code == 404


@respx.mock
def test_public_status_reflects_monitors(client, auth):
    set_slug(client, auth)
    respx.get("https://web.example.com/").respond(200)
    respx.get("https://api.example.com/").respond(500)
    web = make_monitor(client, auth, name="Website", url="https://web.example.com/")
    api = make_monitor(
        client, auth, name="API", url="https://api.example.com/", failure_threshold=1
    )
    make_monitor(client, auth, name="Internal", url="https://int.example.com/", is_public=False)

    data = client.get("/api/status/acme").json()
    assert data["overall"] == "unknown"  # nothing checked yet

    client.post(f"/api/monitors/{web['id']}/check", headers=auth)
    client.post(f"/api/monitors/{api['id']}/check", headers=auth)

    data = client.get("/api/status/acme").json()
    assert data["title"] == "Acme Status"
    assert [m["name"] for m in data["monitors"]] == ["API", "Website"]  # private one hidden
    assert data["overall"] == "partial_outage"
    assert len(data["monitors"][0]["daily"]) == 90
    assert data["incidents"][0]["monitor_name"] == "API"

    html = client.get("/status/acme")
    assert html.status_code == 200
    assert "Partial outage" in html.text and "Internal" not in html.text


def test_dashboard_and_health(client):
    assert client.get("/healthz").json() == {"ok": True}
    assert "PulseWatch" in client.get("/").text
