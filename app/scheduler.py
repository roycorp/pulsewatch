"""Background loop that runs due checks concurrently.

Each tick:
  1. load monitors whose ``next_check_at`` has passed (short read transaction),
  2. run their HTTP checks concurrently, bounded by a semaphore, with no DB
     session held open while waiting on the network,
  3. write results, update monitor state and incidents (short write transaction),
  4. deliver any alerts produced.
"""

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.models import Monitor
from app.services import alerts
from app.services.checker import CheckOutcome, MonitorSpec, run_check
from app.services.incidents import AlertEvent, apply_outcome, prune_old_results
from app.timeutil import utcnow

log = logging.getLogger(__name__)

BATCH_SIZE = 500
PRUNE_EVERY = timedelta(hours=1)


class Scheduler:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        *,
        tick_seconds: float = 5.0,
        max_concurrency: int = 20,
        retention_days: int = 90,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self.session_factory = session_factory
        self.tick_seconds = tick_seconds
        self.max_concurrency = max_concurrency
        self.retention_days = retention_days
        self.clock = clock
        self._task: asyncio.Task | None = None
        self._stopping = asyncio.Event()
        self._last_prune: datetime | None = None

    # -- lifecycle -----------------------------------------------------------

    def start(self) -> None:
        if self._task is None:
            self._stopping.clear()
            self._task = asyncio.create_task(self._loop(), name="pulsewatch-scheduler")

    async def stop(self) -> None:
        if self._task is None:
            return
        self._stopping.set()
        await self._task
        self._task = None

    async def _loop(self) -> None:
        log.info("scheduler started (tick=%ss)", self.tick_seconds)
        while not self._stopping.is_set():
            try:
                await self.run_due()
                self._maybe_prune()
            except Exception:  # keep the loop alive no matter what one tick does
                log.exception("scheduler tick failed")
            try:
                await asyncio.wait_for(self._stopping.wait(), timeout=self.tick_seconds)
            except TimeoutError:
                pass
        log.info("scheduler stopped")

    # -- work ----------------------------------------------------------------

    async def run_due(self) -> int:
        """Check every monitor that is due now. Returns the number checked."""
        now = self.clock()
        with self.session_factory() as db:
            due = db.scalars(
                select(Monitor)
                .where(Monitor.is_paused.is_(False), Monitor.next_check_at <= now)
                .order_by(Monitor.next_check_at)
                .limit(BATCH_SIZE)
            ).all()
            specs = [MonitorSpec.from_model(m) for m in due]
        if specs:
            await self.check_specs(specs)
        return len(specs)

    async def check_monitor(self, monitor_id: int) -> CheckOutcome | None:
        """Run one monitor's check right now, regardless of its schedule."""
        with self.session_factory() as db:
            monitor = db.get(Monitor, monitor_id)
            if monitor is None:
                return None
            spec = MonitorSpec.from_model(monitor)
        outcomes = await self.check_specs([spec])
        return outcomes[0]

    async def check_specs(self, specs: list[MonitorSpec]) -> list[CheckOutcome]:
        sem = asyncio.Semaphore(self.max_concurrency)

        async def guarded(client: httpx.AsyncClient, spec: MonitorSpec) -> CheckOutcome:
            async with sem:
                return await run_check(client, spec)

        async with httpx.AsyncClient() as client:
            outcomes = await asyncio.gather(*(guarded(client, s) for s in specs))

        events: list[AlertEvent] = []
        now = self.clock()
        with self.session_factory() as db:
            for spec, outcome in zip(specs, outcomes, strict=True):
                monitor = db.get(Monitor, spec.id)
                if monitor is None:  # deleted while the check was in flight
                    continue
                events.extend(apply_outcome(db, monitor, outcome, now))
            db.commit()

        if events:
            await alerts.dispatch(self.session_factory, events)
        return list(outcomes)

    def _maybe_prune(self) -> None:
        now = self.clock()
        if self._last_prune and now - self._last_prune < PRUNE_EVERY:
            return
        with self.session_factory() as db:
            removed = prune_old_results(db, now, self.retention_days)
            db.commit()
        self._last_prune = now
        if removed:
            log.info("pruned %d old check results", removed)
