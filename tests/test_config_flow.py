"""Tests for the config flow: URL validation, key testing and form errors."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import voluptuous as vol
from aiohttp import web
from aiohttp.test_utils import TestServer

from custom_components.hermes_assistant import config_flow
from custom_components.hermes_assistant.api import api_key_from_env
from custom_components.hermes_assistant.config_flow import HermesConfigFlow, _validate_url
from custom_components.hermes_assistant.const import DEFAULT_PORT


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("http://hermes.test:9000", ("http://hermes.test:9000", 9000)),
        ("https://hermes.test/", ("https://hermes.test", DEFAULT_PORT)),
        ("hermes.test:8642", ("http://hermes.test:8642", 8642)),
        ("  http://localhost:8642/  ", ("http://localhost:8642", 8642)),
    ],
)
def test_validate_url_normalizes(raw: str, expected: tuple[str, int]) -> None:
    assert _validate_url(raw) == expected


@pytest.mark.parametrize("raw", ["http://bad host", "http://host/path", "ftp://x"])
def test_validate_url_rejects_malformed(raw: str) -> None:
    with pytest.raises(vol.Invalid):
        _validate_url(raw)


GOOD_KEY = "good-key"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("API_SERVER_KEY", "HERMES_API_KEY", "HERMES_GATEWAY_URL"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
async def gateway_url() -> AsyncIterator[str]:
    """A gateway like older Hermes releases: only /v1/models needs the key."""

    async def health(request: web.Request) -> web.Response:
        return web.json_response({"status": "ok", "platform": "hermes-agent"})

    async def models(request: web.Request) -> web.Response:
        if request.headers.get("Authorization") != f"Bearer {GOOD_KEY}":
            return web.json_response({"error": "bad key"}, status=401)
        return web.json_response({"object": "list", "data": []})

    app = web.Application()
    app.router.add_get("/health", health)
    app.router.add_get("/health/detailed", health)
    app.router.add_get("/v1/models", models)
    server = TestServer(app)
    await server.start_server()
    yield str(server.make_url("")).rstrip("/")
    await server.close()


@pytest.fixture
def flow() -> HermesConfigFlow:
    """A flow whose Home Assistant result helpers return plain dicts."""
    flow = HermesConfigFlow()
    flow.async_create_entry = lambda **kwargs: {"type": "create_entry", **kwargs}
    flow.async_show_form = lambda **kwargs: {"type": "form", **kwargs}
    flow.add_suggested_values_to_schema = lambda schema, values: {"suggested": values}
    return flow


async def test_user_step_accepts_correct_key(flow: HermesConfigFlow, gateway_url: str) -> None:
    result = await flow.async_step_user({"url": gateway_url, "api_key": GOOD_KEY})
    assert result["type"] == "create_entry"
    assert result["data"]["gateway_url"] == gateway_url
    assert result["data"]["api_key"] == GOOD_KEY


@pytest.mark.parametrize("key", ["wrong-key", ""])
async def test_user_step_rejects_wrong_key(
    flow: HermesConfigFlow, gateway_url: str, key: str
) -> None:
    user_input = {"url": gateway_url, "api_key": key, "name": "Kitchen"}
    result = await flow.async_step_user(user_input)
    assert result["type"] == "form"
    assert result["errors"] == {"base": "invalid_auth"}
    assert result["data_schema"] == {"suggested": user_input}


@pytest.mark.parametrize("has_health", [False, True])
async def test_user_step_rejects_a_model_server(flow: HermesConfigFlow, has_health: bool) -> None:
    """Model servers also serve /v1/models, and some serve a /health of their own."""

    async def models(request: web.Request) -> web.Response:
        return web.json_response({"object": "list", "data": []})

    async def health(request: web.Request) -> web.Response:
        return web.json_response({"status": "ok"})

    app = web.Application()
    app.router.add_get("/v1/models", models)
    if has_health:
        app.router.add_get("/health", health)
    async with TestServer(app) as server:
        url = str(server.make_url("")).rstrip("/")
        result = await flow.async_step_user({"url": url, "api_key": "anything"})
    assert result["errors"] == {"base": "cannot_connect"}


@pytest.mark.parametrize("status", [200, 404])
async def test_user_step_reports_server_that_is_not_hermes(
    flow: HermesConfigFlow, status: int
) -> None:
    async def page(request: web.Request) -> web.Response:
        return web.Response(text="<html></html>", content_type="text/html", status=status)

    app = web.Application()
    app.router.add_get("/{path:.*}", page)
    async with TestServer(app) as server:
        url = str(server.make_url("")).rstrip("/")
        result = await flow.async_step_user({"url": url, "api_key": GOOD_KEY})
    assert result["errors"] == {"base": "cannot_connect"}


async def test_user_step_reports_unreachable_gateway(flow: HermesConfigFlow) -> None:
    result = await flow.async_step_user({"url": "http://127.0.0.1:1", "api_key": GOOD_KEY})
    assert result["errors"] == {"base": "cannot_connect"}


async def test_user_step_reports_bad_url(flow: HermesConfigFlow) -> None:
    result = await flow.async_step_user({"url": "http://host/path", "api_key": GOOD_KEY})
    assert result["errors"] == {"url": "invalid_url"}


async def test_user_step_hides_unexpected_error_details(
    flow: HermesConfigFlow, monkeypatch: pytest.MonkeyPatch
) -> None:
    class BrokenClient:
        def __init__(self, *args: object) -> None:
            pass

        async def async_check_api_key(self) -> None:
            raise RuntimeError("boom")

    monkeypatch.setattr(config_flow, "HermesApiClient", BrokenClient)
    result = await flow.async_step_user({"url": "http://hermes.test", "api_key": GOOD_KEY})
    assert result["errors"] == {"base": "unknown"}


async def test_env_step_shows_form_when_key_is_wrong(
    flow: HermesConfigFlow, gateway_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HERMES_GATEWAY_URL", gateway_url)
    monkeypatch.setenv("API_SERVER_KEY", "wrong-key")
    assert (await flow.async_step_env())["type"] == "form"
    monkeypatch.setenv("API_SERVER_KEY", GOOD_KEY)
    assert (await flow.async_step_env())["type"] == "create_entry"


def test_api_key_from_env_prefers_hermes_name(monkeypatch: pytest.MonkeyPatch) -> None:
    assert api_key_from_env() == ""
    monkeypatch.setenv("HERMES_API_KEY", "old")
    assert api_key_from_env() == "old"
    monkeypatch.setenv("API_SERVER_KEY", "new")
    assert api_key_from_env() == "new"


def test_every_form_error_has_a_message() -> None:
    path = Path(config_flow.__file__).parent / "translations" / "en.json"
    messages = json.loads(path.read_text())["config"]["error"]
    assert {"cannot_connect", "invalid_auth", "invalid_url", "unknown"} <= set(messages)
