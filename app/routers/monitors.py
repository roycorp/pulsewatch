from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.models import CheckResult, Incident, Monitor, MonitorStatus, User
from app.schemas import (
    CheckOut,
    IncidentOut,
    MonitorCreate,
    MonitorOut,
    MonitorStats,
    MonitorUpdate,
)
from app.security import get_current_user
from app.services import stats
from app.services.targets import TargetNotAllowed, ensure_public_target
from app.timeutil import utcnow

router = APIRouter(prefix="/api/monitors", tags=["monitors"])


def _owned_monitor(monitor_id: int, user: User, db: Session) -> Monitor:
    monitor = db.get(Monitor, monitor_id)
    # 404 (not 403) for other users' monitors so ids can't be probed.
    if monitor is None or monitor.owner_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Monitor not found")
    return monitor


def _check_target(request: Request, url: str) -> None:
    if settings.allow_private_targets:
        return
    try:
        ensure_public_target(url, resolve=request.app.state.resolve_targets)
    except TargetNotAllowed as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


def _to_out(monitor: Monitor, uptime_24h: float | None = None) -> MonitorOut:
    out = MonitorOut.model_validate(monitor)
    out.uptime_24h = uptime_24h
    return out


@router.get("", response_model=list[MonitorOut])
def list_monitors(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    monitors = db.scalars(
        select(Monitor).where(Monitor.owner_id == user.id).order_by(Monitor.created_at)
    ).all()
    uptimes = stats.uptime_for_many(db, [m.id for m in monitors], utcnow() - timedelta(hours=24))
    return [_to_out(m, uptimes.get(m.id)) for m in monitors]


@router.post("", response_model=MonitorOut, status_code=status.HTTP_201_CREATED)
def create_monitor(
    body: MonitorCreate,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    count = db.scalar(select(func.count(Monitor.id)).where(Monitor.owner_id == user.id))
    if count >= settings.max_monitors_per_user:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"Plan limit reached: at most {settings.max_monitors_per_user} monitors",
        )
    url = str(body.url)
    _check_target(request, url)
    monitor = Monitor(owner_id=user.id, **body.model_dump(exclude={"url"}), url=url)
    db.add(monitor)
    db.commit()
    return _to_out(monitor)


@router.get("/{monitor_id}", response_model=MonitorOut)
def get_monitor(
    monitor_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    monitor = _owned_monitor(monitor_id, user, db)
    up = stats.uptime_since(db, monitor.id, utcnow() - timedelta(hours=24))
    return _to_out(monitor, up.uptime_pct)


@router.patch("/{monitor_id}", response_model=MonitorOut)
def update_monitor(
    monitor_id: int,
    body: MonitorUpdate,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    monitor = _owned_monitor(monitor_id, user, db)
    changes = body.model_dump(exclude_unset=True)
    if "url" in changes:
        if changes["url"] is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "url cannot be null")
        changes["url"] = str(changes["url"])
        _check_target(request, changes["url"])
    if "keyword" in changes and not changes["keyword"]:
        changes["keyword"] = None  # empty string clears the keyword check
    for field, value in changes.items():
        if value is None and field != "keyword":
            continue
        setattr(monitor, field, value)
    # A changed target or rule invalidates the current verdict: re-check soon.
    if changes.keys() & {"url", "method", "expected_status_codes", "keyword"}:
        monitor.next_check_at = utcnow()
    db.commit()
    return _to_out(monitor)


@router.delete("/{monitor_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_monitor(
    monitor_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    db.delete(_owned_monitor(monitor_id, user, db))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{monitor_id}/pause", response_model=MonitorOut)
def pause_monitor(
    monitor_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    monitor = _owned_monitor(monitor_id, user, db)
    monitor.is_paused = True
    db.commit()
    return _to_out(monitor)


@router.post("/{monitor_id}/resume", response_model=MonitorOut)
def resume_monitor(
    monitor_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    monitor = _owned_monitor(monitor_id, user, db)
    monitor.is_paused = False
    monitor.next_check_at = utcnow()
    # While paused we know nothing; don't keep showing a stale UP/DOWN.
    if monitor.status != MonitorStatus.DOWN.value:
        monitor.status = MonitorStatus.PENDING.value
    db.commit()
    return _to_out(monitor)


@router.post("/{monitor_id}/check", response_model=MonitorOut)
async def check_now(
    monitor_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _owned_monitor(monitor_id, user, db)
    await request.app.state.scheduler.check_monitor(monitor_id)
    db.expire_all()
    return _to_out(_owned_monitor(monitor_id, user, db))


@router.get("/{monitor_id}/checks", response_model=list[CheckOut])
def list_checks(
    monitor_id: int,
    limit: int = Query(50, ge=1, le=500),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _owned_monitor(monitor_id, user, db)
    return db.scalars(
        select(CheckResult)
        .where(CheckResult.monitor_id == monitor_id)
        .order_by(CheckResult.checked_at.desc(), CheckResult.id.desc())
        .limit(limit)
    ).all()


@router.get("/{monitor_id}/incidents", response_model=list[IncidentOut])
def list_incidents(
    monitor_id: int,
    limit: int = Query(20, ge=1, le=200),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _owned_monitor(monitor_id, user, db)
    return db.scalars(
        select(Incident)
        .where(Incident.monitor_id == monitor_id)
        .order_by(Incident.started_at.desc())
        .limit(limit)
    ).all()


@router.get("/{monitor_id}/stats", response_model=MonitorStats)
def monitor_stats(
    monitor_id: int,
    days: int = Query(30, ge=1, le=90),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _owned_monitor(monitor_id, user, db)
    now = utcnow()
    return MonitorStats(
        last_24h=stats.uptime_since(db, monitor_id, now - timedelta(hours=24)),
        last_7d=stats.uptime_since(db, monitor_id, now - timedelta(days=7)),
        last_30d=stats.uptime_since(db, monitor_id, now - timedelta(days=30)),
        daily=stats.daily_bars(db, monitor_id, days, now),
    )
