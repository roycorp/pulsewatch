from tests.conftest import register


def test_register_login_and_me(client):
    headers = register(client, "Ana@Example.com")
    me = client.get("/api/me", headers=headers).json()
    assert me["email"] == "ana@example.com"  # normalised
    assert me["status_slug"].startswith("ana-")

    resp = client.post(
        "/api/auth/login", json={"email": "ana@example.com", "password": "correct-horse"}
    )
    assert resp.status_code == 200
    assert resp.json()["token_type"] == "bearer"


def test_duplicate_email_rejected(client):
    register(client)
    resp = client.post(
        "/api/auth/register", json={"email": "ana@example.com", "password": "another-pass"}
    )
    assert resp.status_code == 409


def test_wrong_password_rejected(client):
    register(client)
    resp = client.post(
        "/api/auth/login", json={"email": "ana@example.com", "password": "wrong-pass"}
    )
    assert resp.status_code == 401


def test_short_password_rejected(client):
    resp = client.post("/api/auth/register", json={"email": "a@b.co", "password": "short"})
    assert resp.status_code == 422


def test_protected_routes_need_valid_token(client):
    assert client.get("/api/me").status_code == 401
    bad = {"Authorization": "Bearer not-a-jwt"}
    assert client.get("/api/monitors", headers=bad).status_code == 401


def test_update_status_page_and_slug_conflict(client):
    a = register(client, "a@example.com")
    b = register(client, "b@example.com")
    resp = client.patch(
        "/api/me/status-page", json={"slug": "acme", "title": "Acme Status"}, headers=a
    )
    assert resp.status_code == 200
    assert resp.json()["status_slug"] == "acme"

    taken = client.patch("/api/me/status-page", json={"slug": "acme"}, headers=b)
    assert taken.status_code == 409

    invalid = client.patch("/api/me/status-page", json={"slug": "Not Valid!"}, headers=b)
    assert invalid.status_code == 422
