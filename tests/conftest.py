import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from app.db import Base, make_session_factory
from app.main import create_app


@pytest.fixture
def session_factory():
    # One shared in-memory connection so every session sees the same data.
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    yield make_session_factory(engine)
    engine.dispose()


@pytest.fixture
def app(session_factory):
    return create_app(session_factory, run_scheduler=False, resolve_targets=False)


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c


def register(client, email="ana@example.com", password="correct-horse"):
    resp = client.post("/api/auth/register", json={"email": email, "password": password})
    assert resp.status_code == 201, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


@pytest.fixture
def auth(client):
    return register(client)


def make_monitor(client, headers, **overrides):
    body = {"name": "API", "url": "https://api.example.com/health", "interval_seconds": 60}
    body.update(overrides)
    resp = client.post("/api/monitors", json=body, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()
