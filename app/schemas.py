from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator

from app.services.status_codes import StatusSpecError, parse_status_spec

Email = Annotated[str, Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=255)]
# bcrypt only looks at the first 72 bytes, so cap it rather than silently truncate.
Password = Annotated[str, Field(min_length=8, max_length=72)]
Slug = Annotated[str, Field(pattern=r"^[a-z0-9](?:[a-z0-9-]{1,62}[a-z0-9])$")]
HttpMethod = Literal["GET", "HEAD", "POST"]


# --- auth -------------------------------------------------------------------


class Credentials(BaseModel):
    email: Email
    password: Password

    @field_validator("email")
    @classmethod
    def normalise_email(cls, v: str) -> str:
        return v.strip().lower()


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    status_slug: str
    status_title: str


class StatusPageUpdate(BaseModel):
    slug: Slug | None = None
    title: Annotated[str, Field(min_length=1, max_length=120)] | None = None


# --- monitors ---------------------------------------------------------------


def _check_status_spec(v: str | None) -> str | None:
    if v is None:
        return v
    v = v.replace(" ", "")
    try:
        parse_status_spec(v)
    except StatusSpecError as exc:
        raise ValueError(str(exc)) from exc
    return v


class MonitorCreate(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=100)]
    url: HttpUrl
    method: HttpMethod = "GET"
    interval_seconds: Annotated[int, Field(ge=30, le=86_400)] = 60
    timeout_seconds: Annotated[float, Field(gt=0, le=60)] = 10.0
    expected_status_codes: str = "200-299"
    keyword: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    failure_threshold: Annotated[int, Field(ge=1, le=10)] = 2
    is_public: bool = True

    _spec = field_validator("expected_status_codes")(_check_status_spec)


class MonitorUpdate(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=100)] | None = None
    url: HttpUrl | None = None
    method: HttpMethod | None = None
    interval_seconds: Annotated[int, Field(ge=30, le=86_400)] | None = None
    timeout_seconds: Annotated[float, Field(gt=0, le=60)] | None = None
    expected_status_codes: str | None = None
    keyword: Annotated[str, Field(max_length=200)] | None = None
    failure_threshold: Annotated[int, Field(ge=1, le=10)] | None = None
    is_public: bool | None = None

    _spec = field_validator("expected_status_codes")(_check_status_spec)


class MonitorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    url: str
    method: str
    interval_seconds: int
    timeout_seconds: float
    expected_status_codes: str
    keyword: str | None
    failure_threshold: int
    is_public: bool
    is_paused: bool
    status: str
    consecutive_failures: int
    last_checked_at: datetime | None
    last_latency_ms: float | None
    created_at: datetime
    uptime_24h: float | None = None


class CheckOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    checked_at: datetime
    is_up: bool
    status_code: int | None
    latency_ms: float | None
    error: str | None


class IncidentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    monitor_id: int
    started_at: datetime
    resolved_at: datetime | None
    cause: str
    duration_seconds: float | None


class UptimeSummary(BaseModel):
    checks: int
    up: int
    uptime_pct: float | None
    avg_latency_ms: float | None


class DailyBar(BaseModel):
    date: str
    checks: int
    uptime_pct: float | None


class MonitorStats(BaseModel):
    last_24h: UptimeSummary
    last_7d: UptimeSummary
    last_30d: UptimeSummary
    daily: list[DailyBar]


# --- alerting ---------------------------------------------------------------


class AlertChannelCreate(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=100)]
    kind: Literal["webhook", "slack"]
    target_url: HttpUrl


class AlertChannelOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    kind: str
    target_url: str
    is_enabled: bool
    created_at: datetime


# --- public status page -----------------------------------------------------


class PublicMonitor(BaseModel):
    name: str
    status: str
    uptime_90d: float | None
    daily: list[DailyBar]


class PublicIncident(BaseModel):
    monitor_name: str
    started_at: datetime
    resolved_at: datetime | None
    cause: str


class PublicStatus(BaseModel):
    title: str
    overall: Literal["operational", "partial_outage", "major_outage", "unknown"]
    monitors: list[PublicMonitor]
    incidents: list[PublicIncident]
    generated_at: datetime
