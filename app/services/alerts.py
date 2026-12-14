"""Deliver alert events to a user's notification channels."""

import asyncio
import logging
from dataclasses import dataclass

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.models import AlertChannel
from app.services.incidents import AlertEvent

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ChannelTarget:
    id: int
    owner_id: int
    kind: str
    target_url: str


def format_duration(seconds: float | None) -> str:
    if seconds is None:
        return "unknown"
    seconds = int(seconds)
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}h {minutes}m"
    if minutes:
        return f"{minutes}m {secs}s"
    return f"{secs}s"


def build_payload(kind: str, event: AlertEvent) -> dict:
    if kind == "slack":
        if event.kind == "down":
            text = f":red_circle: *{event.monitor_name}* is DOWN\n{event.url}\nCause: {event.cause}"
        elif event.kind == "recovered":
            text = (
                f":large_green_circle: *{event.monitor_name}* is back UP "
                f"after {format_duration(event.downtime_seconds)}\n{event.url}"
            )
        else:
            text = ":bell: PulseWatch test alert: this channel is connected."
        return {"text": text}

    return {
        "event": event.kind,
        "monitor": {"id": event.monitor_id, "name": event.monitor_name, "url": event.url},
        "cause": event.cause,
        "downtime_seconds": event.downtime_seconds,
        "at": event.at.isoformat() + "Z",
    }


async def send(client: httpx.AsyncClient, channel: ChannelTarget, event: AlertEvent) -> bool:
    try:
        resp = await client.post(channel.target_url, json=build_payload(channel.kind, event))
        resp.raise_for_status()
        return True
    except httpx.HTTPError as exc:
        log.warning("alert delivery to channel %s failed: %s", channel.id, exc)
        return False


def load_channels(db: Session, owner_ids: set[int]) -> list[ChannelTarget]:
    rows = db.scalars(
        select(AlertChannel).where(
            AlertChannel.owner_id.in_(owner_ids), AlertChannel.is_enabled.is_(True)
        )
    ).all()
    return [ChannelTarget(c.id, c.owner_id, c.kind, c.target_url) for c in rows]


async def dispatch(session_factory: sessionmaker[Session], events: list[AlertEvent]) -> int:
    """Send every event to every enabled channel of its owner. Returns deliveries made."""
    if not events:
        return 0
    with session_factory() as db:
        channels = load_channels(db, {e.owner_id for e in events})
    if not channels:
        return 0
    async with httpx.AsyncClient(timeout=10) as client:
        results = await asyncio.gather(
            *(
                send(client, ch, ev)
                for ev in events
                for ch in channels
                if ch.owner_id == ev.owner_id
            )
        )
    return sum(results)
