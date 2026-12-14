"""Uptime and latency aggregates computed in SQL."""

from datetime import datetime, timedelta

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.models import CheckResult
from app.schemas import DailyBar, UptimeSummary

_up = func.sum(case((CheckResult.is_up.is_(True), 1), else_=0))


def _pct(up: int, total: int, digits: int = 3) -> float | None:
    return round(up / total * 100, digits) if total else None


def uptime_since(db: Session, monitor_id: int, since: datetime) -> UptimeSummary:
    total, up, avg = db.execute(
        select(func.count(CheckResult.id), _up, func.avg(CheckResult.latency_ms)).where(
            CheckResult.monitor_id == monitor_id, CheckResult.checked_at >= since
        )
    ).one()
    up = int(up or 0)
    return UptimeSummary(
        checks=total,
        up=up,
        uptime_pct=_pct(up, total),
        avg_latency_ms=round(avg, 1) if avg is not None else None,
    )


def uptime_for_many(db: Session, monitor_ids: list[int], since: datetime) -> dict[int, float]:
    """Uptime % per monitor in one grouped query (for list views)."""
    if not monitor_ids:
        return {}
    rows = db.execute(
        select(CheckResult.monitor_id, func.count(CheckResult.id), _up)
        .where(CheckResult.monitor_id.in_(monitor_ids), CheckResult.checked_at >= since)
        .group_by(CheckResult.monitor_id)
    ).all()
    return {mid: _pct(int(up or 0), total) for mid, total, up in rows if total}


def daily_bars(db: Session, monitor_id: int, days: int, now: datetime) -> list[DailyBar]:
    """One bar per UTC day, oldest first. Days without checks have uptime_pct=None."""
    start = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    day = func.date(CheckResult.checked_at)
    rows = db.execute(
        select(day, func.count(CheckResult.id), _up)
        .where(CheckResult.monitor_id == monitor_id, CheckResult.checked_at >= start)
        .group_by(day)
    ).all()
    by_day = {str(d): (total, int(up or 0)) for d, total, up in rows}

    bars = []
    for i in range(days):
        key = (start + timedelta(days=i)).date().isoformat()
        total, up = by_day.get(key, (0, 0))
        bars.append(DailyBar(date=key, checks=total, uptime_pct=_pct(up, total, 2)))
    return bars
