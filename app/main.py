import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.db import Base, make_engine, make_session_factory
from app.routers import alerts, auth, monitors, public
from app.scheduler import Scheduler

BASE_DIR = Path(__file__).resolve().parent
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def create_app(
    session_factory: sessionmaker[Session] | None = None,
    *,
    run_scheduler: bool | None = None,
    resolve_targets: bool = True,
) -> FastAPI:
    if session_factory is None:
        session_factory = make_session_factory(make_engine(settings.database_url))
    # No migrations yet: create missing tables on boot (see README roadmap).
    Base.metadata.create_all(bind=session_factory.kw["bind"])

    scheduler = Scheduler(
        session_factory,
        tick_seconds=settings.scheduler_tick_seconds,
        max_concurrency=settings.max_concurrent_checks,
        retention_days=settings.result_retention_days,
    )
    should_run = settings.scheduler_enabled if run_scheduler is None else run_scheduler

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if should_run:
            scheduler.start()
        yield
        await scheduler.stop()

    app = FastAPI(
        title="PulseWatch",
        version="0.1.0",
        description="Uptime monitoring, incident tracking and public status pages.",
        lifespan=lifespan,
    )
    app.state.session_factory = session_factory
    app.state.scheduler = scheduler
    app.state.resolve_targets = resolve_targets

    app.include_router(auth.router)
    app.include_router(monitors.router)
    app.include_router(alerts.router)
    app.include_router(public.router)
    app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")

    templates = Jinja2Templates(directory=BASE_DIR / "templates")

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def dashboard(request: Request):
        return templates.TemplateResponse(request, "dashboard.html", {})

    @app.get("/healthz", include_in_schema=False)
    def healthz():
        return {"ok": True}

    return app


app = create_app()
