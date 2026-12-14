import json
from datetime import datetime, timedelta

import respx

from app.models import AlertChannel, Monitor, User
from app.scheduler import Scheduler

NOW = datetime(2026, 3, 1, 9, 0, 0)
WEBHOOK = "https://hooks.example.com/pulsewatch"


def seed(session_factory):
    with session_factory() as db:
        user = User(email="ops@example.com", password_hash="x", status_slug="ops-1")
        db.add(user)
        db.flush()
        db.add_all(
            [
                Monitor(
                    owner_id=user.id,
                    name="due",
                    url="https://a.example.com/",
                    failure_threshold=1,
                    next_check_at=NOW - timedelta(seconds=1),
                ),
                Monitor(
                    owner_id=user.id,
                    name="later",
                    url="https://b.example.com/",
                    next_check_at=NOW + timedelta(minutes=5),
                ),
                Monitor(
                    owner_id=user.id,
                    name="paused",
                    url="https://c.example.com/",
                    is_paused=True,
                    next_check_at=NOW - timedelta(minutes=5),
                ),
                AlertChannel(owner_id=user.id, name="hook", kind="webhook", target_url=WEBHOOK),
            ]
        )
        db.commit()


@respx.mock
async def test_run_due_checks_only_due_unpaused_and_alerts(session_factory):
    seed(session_factory)
    a = respx.get("https://a.example.com/").respond(503)
    b = respx.get("https://b.example.com/").respond(200)
    c = respx.get("https://c.example.com/").respond(200)
    hook = respx.post(WEBHOOK).respond(204)

    sched = Scheduler(session_factory, clock=lambda: NOW)
    assert await sched.run_due() == 1
    assert a.called and not b.called and not c.called

    with session_factory() as db:
        due = db.query(Monitor).filter_by(name="due").one()
        assert due.status == "down"
        assert due.next_check_at == NOW + timedelta(seconds=due.interval_seconds)

    assert hook.call_count == 1
    payload = json.loads(hook.calls[0].request.content)
    assert payload["event"] == "down"
    assert payload["monitor"]["name"] == "due"
    assert "503" in payload["cause"]

    # Nothing is due any more on an immediate second tick.
    assert await sched.run_due() == 0


@respx.mock
async def test_alert_delivery_failure_does_not_break_checks(session_factory):
    seed(session_factory)
    respx.get("https://a.example.com/").respond(500)
    respx.post(WEBHOOK).respond(500)
    sched = Scheduler(session_factory, clock=lambda: NOW)
    assert await sched.run_due() == 1
    with session_factory() as db:
        assert db.query(Monitor).filter_by(name="due").one().status == "down"
