import httpx
import respx

from app.services.checker import MonitorSpec, run_check

URL = "https://site.example.com/"


def spec(**kw):
    base = dict(
        id=1,
        owner_id=1,
        name="Site",
        url=URL,
        method="GET",
        timeout_seconds=5,
        expected_status_codes="200-299",
        keyword=None,
    )
    base.update(kw)
    return MonitorSpec(**base)


@respx.mock
async def test_up_when_status_matches():
    respx.get(URL).respond(200, text="hello")
    async with httpx.AsyncClient() as client:
        out = await run_check(client, spec())
    assert out.is_up and out.status_code == 200 and out.latency_ms is not None


@respx.mock
async def test_down_on_unexpected_status():
    respx.get(URL).respond(503)
    async with httpx.AsyncClient() as client:
        out = await run_check(client, spec())
    assert not out.is_up
    assert out.status_code == 503
    assert "Unexpected status 503" in out.error


@respx.mock
async def test_custom_expected_status():
    respx.get(URL).respond(401)
    async with httpx.AsyncClient() as client:
        out = await run_check(client, spec(expected_status_codes="401"))
    assert out.is_up


@respx.mock
async def test_keyword_present_and_missing():
    respx.get(URL).respond(200, text="<h1>All good</h1>")
    async with httpx.AsyncClient() as client:
        assert (await run_check(client, spec(keyword="All good"))).is_up
        missing = await run_check(client, spec(keyword="Checkout"))
    assert not missing.is_up
    assert "not found" in missing.error


@respx.mock
async def test_timeout_is_down():
    respx.get(URL).mock(side_effect=httpx.ReadTimeout("slow"))
    async with httpx.AsyncClient() as client:
        out = await run_check(client, spec(timeout_seconds=2))
    assert not out.is_up
    assert out.error == "Timed out after 2s"


@respx.mock
async def test_connection_error_is_down():
    respx.get(URL).mock(side_effect=httpx.ConnectError("connection refused"))
    async with httpx.AsyncClient() as client:
        out = await run_check(client, spec())
    assert not out.is_up
    assert out.error.startswith("ConnectError")
