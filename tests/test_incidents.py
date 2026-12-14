from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app.models import CheckResult, Incident, Monitor, User
from app.services.checker import CheckOutcome
from app.services.incidents import apply_outcome, prune_old_results

T0 = datetime(2026, 1, 1, 12, 0, 0)
OK = CheckOutcome(is_up=True, status_code=200, latency_ms=50)
FAIL = CheckOutcome(is_up=False, status_code=500, latency_ms=40, error="Unexpected status 500")


@pytest.fixture
def db(session_factory):
    with session_factory() as s:
        yield s


@pytest.fixture
def monitor(db):
    user = User(email="o@example.com", password_hash="x", status_slug="o-1")
    db.add(user)
    db.flush()
    m = Monitor(
        owner_id=user.id,
        name="Site",
        url="https://example.com",
        failure_threshold=2,
        interval_seconds=60,
    )
    db.add(m)
    db.flush()
    return m


def test_first_success_marks_up_and_schedules_next(db, monitor):
    events = apply_outcome(db, monitor, OK, T0)
    assert events == []
    assert monitor.status == "up"
    assert monitor.next_check_at == T0 + timedelta(seconds=60)
    db.flush()
    assert db.scalar(select(CheckResult.is_up)) is True


def test_single_failure_below_threshold_does_not_alert(db, monitor):
    apply_outcome(db, monitor, OK, T0)
    events = apply_outcome(db, monitor, FAIL, T0 + timedelta(minutes=1))
    assert events == []
    assert monitor.status == "up"
    assert monitor.consecutive_failures == 1


def test_threshold_failures_open_incident_once(db, monitor):
    apply_outcome(db, monitor, OK, T0)
    apply_outcome(db, monitor, FAIL, T0 + timedelta(minutes=1))
    events = apply_outcome(db, monitor, FAIL, T0 + timedelta(minutes=2))
    assert [e.kind for e in events] == ["down"]
    assert events[0].cause == "Unexpected status 500"
    assert monitor.status == "down"

    # Staying down must not open more incidents or re-alert.
    assert apply_outcome(db, monitor, FAIL, T0 + timedelta(minutes=3)) == []
    db.flush()
    assert len(db.scalars(select(Incident)).all()) == 1


def test_recovery_resolves_incident_with_duration(db, monitor):
    apply_outcome(db, monitor, FAIL, T0)
    apply_outcome(db, monitor, FAIL, T0 + timedelta(minutes=1))
    db.flush()
    events = apply_outcome(db, monitor, OK, T0 + timedelta(minutes=6))
    assert [e.kind for e in events] == ["recovered"]
    assert events[0].downtime_seconds == 300
    incident = db.scalar(select(Incident))
    assert incident.resolved_at == T0 + timedelta(minutes=6)
    assert monitor.status == "up" and monitor.consecutive_failures == 0


def test_flapping_below_threshold_never_alerts(db, monitor):
    t = T0
    for outcome in [OK, FAIL, OK, FAIL, OK, FAIL, OK]:
        assert apply_outcome(db, monitor, outcome, t) == []
        t += timedelta(minutes=1)
    assert monitor.status == "up"


def test_prune_removes_only_old_results(db, monitor):
    apply_outcome(db, monitor, OK, T0 - timedelta(days=100))
    apply_outcome(db, monitor, OK, T0 - timedelta(days=10))
    db.flush()
    assert prune_old_results(db, T0, retention_days=90) == 1
    assert len(db.scalars(select(CheckResult)).all()) == 1
