# PulseWatch

Uptime monitoring for small teams: add the URLs you care about, get alerted in
Slack (or any webhook) when they go down, and give your users a public status
page with 90 days of history.

It is a self-hostable alternative to the paid tiers of hosted uptime monitors,
built as a single FastAPI service with a background checker.

## Features

- **HTTP(S) checks** every 30 s – 24 h, with `GET`/`HEAD`/`POST`, custom
  timeouts, expected status codes (`200-299,301`) and an optional
  "response must contain" keyword.
- **Incident detection** with a configurable failure threshold, so a single
  network blip does not page anyone. Incidents open on the Nth consecutive
  failure and resolve on the first success, with downtime recorded.
- **Alerts** to Slack incoming webhooks or a generic JSON webhook, on down and
  on recovery, plus a "send test alert" button.
- **Public status page** per account (`/status/<slug>`): overall banner,
  90-day daily uptime bars per service, and the last 14 days of incidents.
  Monitors can be kept private.
- **Dashboard** to manage monitors and channels, see 24 h / 30 d uptime,
  average latency, daily bars, incidents and raw check history.
- **Multi-tenant JSON API** with JWT auth. Every resource is scoped to its
  owner; other users' ids return 404.
- **SSRF protection**: targets that are or resolve to loopback, private,
  link-local (e.g. cloud metadata `169.254.169.254`) or other non-public
  addresses are refused.
- **Data retention**: raw check results older than 90 days are pruned hourly.

## Architecture

```
            ┌──────────── FastAPI app ─────────────┐
 browser ──▶│ /            dashboard (vanilla JS)  │
            │ /status/{slug} public page (Jinja)   │
 clients ──▶│ /api/...     JSON API (JWT)          │
            └───────────────┬──────────────────────┘
                            │ SQLAlchemy
                       ┌────▼────┐
                       │ SQLite /│
                       │Postgres │
                       └────▲────┘
                            │
            ┌───────────────┴──────────────────────┐
            │ Scheduler (asyncio task, every 5 s)  │
            │ 1. load due monitors   (short txn)   │
            │ 2. run checks concurrently (httpx,   │
            │    semaphore, no DB session held)    │
            │ 3. apply outcomes → state, incidents │
            │ 4. deliver alerts (Slack / webhook)  │
            └──────────────────────────────────────┘
```

| Module | Responsibility |
| --- | --- |
| `app/services/checker.py` | One HTTP check → `CheckOutcome` (status, latency, keyword, errors) |
| `app/services/incidents.py` | Monitor state machine, incidents, alert events, retention |
| `app/services/alerts.py` | Slack / webhook payloads and delivery |
| `app/services/stats.py` | Uptime %, latency and daily bars, aggregated in SQL |
| `app/services/targets.py` | SSRF guard for monitor URLs |
| `app/scheduler.py` | Background loop that runs due checks concurrently |
| `app/routers/` | Auth, monitors, alert channels, public status page |

The monitor state machine:

```
PENDING ──ok──▶ UP
PENDING/UP ──fail × failure_threshold──▶ DOWN   (open incident, alert "down")
DOWN ──ok──▶ UP                                 (resolve incident, alert "recovered")
```

## Running locally

Requires Python 3.12+.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env          # set PULSEWATCH_SECRET_KEY
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000, create an account, and add a monitor. Interactive
API docs are at http://127.0.0.1:8000/docs.

### Docker

```bash
docker build -t pulsewatch .
docker run -p 8000:8000 -v pulsewatch-data:/data \
  -e PULSEWATCH_SECRET_KEY="$(python -c 'import secrets;print(secrets.token_urlsafe(48))')" \
  pulsewatch
```

### Configuration

All settings are environment variables prefixed with `PULSEWATCH_` (see
`.env.example`): database URL, JWT secret, scheduler tick, check concurrency,
retention, per-user monitor limit, and `ALLOW_PRIVATE_TARGETS` for
self-hosters who want to monitor their internal network.

## API overview

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/api/auth/register`, `/api/auth/login` | Get a bearer token |
| `GET` | `/api/me` | Current account |
| `PATCH` | `/api/me/status-page` | Status page title and address |
| `GET` `POST` | `/api/monitors` | List / create monitors |
| `GET` `PATCH` `DELETE` | `/api/monitors/{id}` | Read / update / delete |
| `POST` | `/api/monitors/{id}/check` | Run a check now |
| `POST` | `/api/monitors/{id}/pause`, `/resume` | Pause / resume |
| `GET` | `/api/monitors/{id}/checks`, `/incidents`, `/stats` | History and uptime |
| `GET` `POST` `DELETE` | `/api/alert-channels[/{id}]` | Manage alert channels |
| `POST` | `/api/alert-channels/{id}/test` | Send a test alert |
| `GET` | `/api/status/{slug}`, `/status/{slug}` | Public status (JSON / HTML) |

## Tests

```bash
pytest          # 57 tests: unit + API + scheduler, HTTP mocked with respx
ruff check .
```

A GitHub Actions workflow that runs lint, format check and tests is in
`ci/github-actions.yml`; copy it to `.github/workflows/ci.yml` to enable CI.

## Known limitations and roadmap

- Tables are created on start-up; Alembic migrations are the next step before
  any schema change in production.
- The SSRF check resolves DNS when a monitor is saved, not on every check, so
  a DNS-rebinding target could still slip through; pinning the resolved IP
  per check would close that.
- A single process runs the scheduler. Running several replicas needs a
  claim step (`SELECT … FOR UPDATE SKIP LOCKED` on Postgres) so a monitor is
  not checked twice.
- Planned: email alerts, SSL certificate expiry warnings, response-time
  alerts, maintenance windows, and team workspaces.

## License

MIT
