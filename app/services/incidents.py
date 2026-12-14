"""Turn raw check outcomes into monitor state, incidents and alert events.

State machine per monitor:

    PENDING --ok--> UP
    PENDING/UP --fail x failure_threshold--> DOWN   (opens an incident, alerts "down")
    DOWN --ok--> UP                                 (resolves the incident, alerts "recovered")

A single failed check below the threshold does not change the state, which
keeps one-off network blips from paging anyone.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import CheckResult, Incident, Monitor, MonitorStatus
from app.services.checker import CheckOutcome


@dataclass(frozen=True)
class AlertEvent:
    kind: Literal["down", "recovered", "test"]
    owner_id: int
    monitor_id: int | None
    monitor_name: str
    url: str
    at: datetime
    cause: str | None = None
    downtime_seconds: float | None = None


def apply_outcome(
    db: Session, monitor: Monitor, outcome: CheckOutcome, now: datetime
) -> list[AlertEvent]:
    db.add(
        CheckResult(
            monitor_id=monitor.id,
            checked_at=now,
            is_up=outcome.is_up,
            status_code=outcome.status_code,
            latency_ms=outcome.latency_ms,
            error=outcome.error,
        )
    )
    monitor.last_checked_at = now
    monitor.last_latency_ms = outcome.latency_ms
    monitor.next_check_at = now + timedelta(seconds=monitor.interval_seconds)

    events: list[AlertEvent] = []
    if outcome.is_up:
        monitor.consecutive_failures = 0
        if monitor.status == MonitorStatus.DOWN.value:
            incident = open_incident(db, monitor.id)
            downtime = None
            if incident is not None:
                incident.resolved_at = now
                downtime = incident.duration_seconds
            events.append(_event("recovered", monitor, now, downtime_seconds=downtime))
        monitor.status = MonitorStatus.UP.value
        return events

    monitor.consecutive_failures += 1
    if (
        monitor.status != MonitorStatus.DOWN.value
        and monitor.consecutive_failures >= monitor.failure_threshold
    ):
        monitor.status = MonitorStatus.DOWN.value
        cause = outcome.error or "Check failed"
        db.add(Incident(monitor_id=monitor.id, started_at=now, cause=cause))
        events.append(_event("down", monitor, now, cause=cause))
    return events


def open_incident(db: Session, monitor_id: int) -> Incident | None:
    return db.scalars(
        select(Incident)
        .where(Incident.monitor_id == monitor_id, Incident.resolved_at.is_(None))
        .order_by(Incident.started_at.desc())
        .limit(1)
    ).first()


def prune_old_results(db: Session, now: datetime, retention_days: int) -> int:
    cutoff = now - timedelta(days=retention_days)
    result = db.execute(delete(CheckResult).where(CheckResult.checked_at < cutoff))
    return result.rowcount or 0


def _event(kind, monitor: Monitor, now: datetime, **extra) -> AlertEvent:
    return AlertEvent(
        kind=kind,
        owner_id=monitor.owner_id,
        monitor_id=monitor.id,
        monitor_name=monitor.name,
        url=monitor.url,
        at=now,
        **extra,
    )
