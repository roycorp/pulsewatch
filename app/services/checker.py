"""Perform a single HTTP check against a monitor's target."""

import time
from dataclasses import dataclass

import httpx

from app.models import Monitor
from app.services.status_codes import status_matches

USER_AGENT = "PulseWatch/0.1 (+uptime monitor)"
MAX_BODY_BYTES = 1_000_000  # keyword search only looks at the first 1 MB


@dataclass(frozen=True)
class MonitorSpec:
    """Detached, immutable copy of what a check needs.

    Checks run concurrently outside any DB session, so they get a plain value
    object instead of an ORM instance.
    """

    id: int
    owner_id: int
    name: str
    url: str
    method: str
    timeout_seconds: float
    expected_status_codes: str
    keyword: str | None

    @classmethod
    def from_model(cls, m: Monitor) -> "MonitorSpec":
        return cls(
            id=m.id,
            owner_id=m.owner_id,
            name=m.name,
            url=m.url,
            method=m.method,
            timeout_seconds=m.timeout_seconds,
            expected_status_codes=m.expected_status_codes,
            keyword=m.keyword,
        )


@dataclass(frozen=True)
class CheckOutcome:
    is_up: bool
    status_code: int | None = None
    latency_ms: float | None = None
    error: str | None = None


async def run_check(client: httpx.AsyncClient, spec: MonitorSpec) -> CheckOutcome:
    started = time.perf_counter()
    try:
        async with client.stream(
            spec.method,
            spec.url,
            timeout=spec.timeout_seconds,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT},
        ) as resp:
            body = b""
            if spec.keyword and spec.method != "HEAD":
                async for chunk in resp.aiter_bytes():
                    body += chunk
                    if len(body) >= MAX_BODY_BYTES:
                        break
            latency_ms = round((time.perf_counter() - started) * 1000, 1)
            code = resp.status_code
    except httpx.TimeoutException:
        return CheckOutcome(is_up=False, error=f"Timed out after {spec.timeout_seconds:g}s")
    except httpx.HTTPError as exc:
        message = str(exc) or type(exc).__name__
        return CheckOutcome(is_up=False, error=f"{type(exc).__name__}: {message}"[:500])

    if not status_matches(code, spec.expected_status_codes):
        return CheckOutcome(
            is_up=False,
            status_code=code,
            latency_ms=latency_ms,
            error=f"Unexpected status {code} (expected {spec.expected_status_codes})",
        )
    if spec.keyword and spec.method != "HEAD":
        text = body.decode(resp.encoding or "utf-8", errors="replace")
        if spec.keyword not in text:
            return CheckOutcome(
                is_up=False,
                status_code=code,
                latency_ms=latency_ms,
                error=f"Keyword {spec.keyword!r} not found in response",
            )
    return CheckOutcome(is_up=True, status_code=code, latency_ms=latency_ms)
