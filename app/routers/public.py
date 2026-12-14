"""Public, unauthenticated status pages (JSON + HTML)."""

from datetime import timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Incident, Monitor, MonitorStatus, User
from app.schemas import PublicIncident, PublicMonitor, PublicStatus
from app.services import stats
from app.timeutil import utcnow

router = APIRouter(tags=["public"])
templates = Jinja2Templates(directory=Path(__file__).resolve().parent.parent / "templates")

STATUS_DAYS = 90
INCIDENT_DAYS = 14


def build_public_status(db: Session, slug: str) -> PublicStatus:
    owner = db.scalar(select(User).where(User.status_slug == slug))
    if owner is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Status page not found")

    now = utcnow()
    monitors = db.scalars(
        select(Monitor)
        .where(Monitor.owner_id == owner.id, Monitor.is_public.is_(True))
        .order_by(Monitor.name)
    ).all()

    public_monitors = []
    for m in monitors:
        state = "paused" if m.is_paused else m.status
        public_monitors.append(
            PublicMonitor(
                name=m.name,
                status=state,
                uptime_90d=stats.uptime_since(
                    db, m.id, now - timedelta(days=STATUS_DAYS)
                ).uptime_pct,
                daily=stats.daily_bars(db, m.id, STATUS_DAYS, now),
            )
        )

    names = {m.id: m.name for m in monitors}
    incidents = []
    if names:
        rows = db.scalars(
            select(Incident)
            .where(
                Incident.monitor_id.in_(names),
                Incident.started_at >= now - timedelta(days=INCIDENT_DAYS),
            )
            .order_by(Incident.started_at.desc())
            .limit(50)
        ).all()
        incidents = [
            PublicIncident(
                monitor_name=names[i.monitor_id],
                started_at=i.started_at,
                resolved_at=i.resolved_at,
                cause=i.cause,
            )
            for i in rows
        ]

    return PublicStatus(
        title=owner.status_title,
        overall=_overall(public_monitors),
        monitors=public_monitors,
        incidents=incidents,
        generated_at=now,
    )


def _overall(monitors: list[PublicMonitor]) -> str:
    active = [m for m in monitors if m.status in (MonitorStatus.UP.value, MonitorStatus.DOWN.value)]
    if not active:
        return "unknown"
    down = sum(m.status == MonitorStatus.DOWN.value for m in active)
    if down == 0:
        return "operational"
    return "major_outage" if down == len(active) else "partial_outage"


@router.get("/api/status/{slug}", response_model=PublicStatus)
def public_status_json(slug: str, db: Session = Depends(get_db)) -> PublicStatus:
    return build_public_status(db, slug)


@router.get("/status/{slug}", response_class=HTMLResponse, include_in_schema=False)
def public_status_page(slug: str, request: Request, db: Session = Depends(get_db)):
    page = build_public_status(db, slug)
    return templates.TemplateResponse(request, "status.html", {"page": page})
