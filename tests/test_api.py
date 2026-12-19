"""Tests for HermesApiClient against a local aiohttp test server."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from custom_components.hermes_assistant.api import (
    HermesApiClient,
    HermesApiError,
    HermesAuthError,
    HermesConnectionError,
    HermesTimeoutError,
)

Handler = Callable[[web.Request], web.StreamResponse]


@pytest.fixture
async def gateway() -> AsyncIterator[Callable[..., object]]:
    """Start a local server; call the fixture with route handlers to get a base URL."""
    servers: list[TestServer] = []
    requests: list[dict[str, object]] = []

    async def start(routes: dict[tuple[str, str], Handler]) -> tuple[str, list]:
        app = web.Application()

        def record(handler: Handler) -> Handler:
            async def wrapped(request: web.Request) -> web.StreamResponse:
                requests.append({"headers": request.headers, "body": await request.text()})
                return await handler(request)

            return wrapped

        for (method, path), handler in routes.items():
            app.router.add_route(method, path, record(handler))
        server = TestServer(app)
        await server.start_server()
        servers.append(server)
        return str(server.make_url("")).rstrip("/"), requests

    yield start
    for server in servers:
        await server.close()


def _json(payload: object, status: int = 200) -> Handler:
    async def handler(request: web.Request) -> web.StreamResponse:
        return web.json_response(payload, status=status)

    return handler


def _status(status: int, text: str = "") -> Handler:
    async def handler(request: web.Request) -> web.StreamResponse:
        return web.Response(status=status, text=text)

    return handler


def test_init_strips_trailing_slash() -> None:
    client = HermesApiClient("http://gateway.test:8642/", "key")
    assert client._gateway_url == "http://gateway.test:8642"


def test_init_uses_env_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HERMES_API_KEY", "from-env")
    assert HermesApiClient("http://gateway.test", "")._api_key == "from-env"


def test_ssl_verification_on_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HERMES_SSL_NO_VERIFY", raising=False)
    assert HermesApiClient("http://gateway.test", "key")._get_ssl() is None


async def test_get_health_success_sends_bearer_token(gateway) -> None:
    url, requests = await gateway({("GET", "/health"): _json({"status": "ok"})})
    result = await HermesApiClient(url, "test-key").async_get_health()
    assert result == {"status": "ok"}
    assert requests[0]["headers"]["Authorization"] == "Bearer test-key"


async def test_get_health_empty_body_returns_empty_dict(gateway) -> None:
    url, _ = await gateway({("GET", "/health"): _status(200)})
    assert await HermesApiClient(url, "key").async_get_health() == {}


@pytest.mark.parametrize("status", [401, 403])
async def test_auth_errors(gateway, status: int) -> None:
    url, _ = await gateway({("GET", "/health/detailed"): _status(status)})
    with pytest.raises(HermesAuthError):
        await HermesApiClient(url, "bad").async_get_detailed_health()


async def test_server_error_raises_api_error(gateway) -> None:
    url, _ = await gateway({("GET", "/health"): _status(500, "boom")})
    with pytest.raises(HermesApiError, match="500"):
        await HermesApiClient(url, "key").async_get_health()


async def test_connection_error_is_wrapped(unused_tcp_port: int) -> None:
    # Nothing listens on this freshly reserved loopback port.
    client = HermesApiClient(f"http://127.0.0.1:{unused_tcp_port}", "key", timeout=5)
    with pytest.raises(HermesConnectionError):
        await client.async_get_health()


async def test_trigger_run_returns_run_id_and_status(gateway) -> None:
    url, requests = await gateway(
        {("POST", "/v1/runs"): _json({"run_id": "r1", "status": "queued"})}
    )
    result = await HermesApiClient(url, "key").async_trigger_run("do it", session_key="s1")
    assert result == {"run_id": "r1", "status": "queued"}
    assert requests[0]["headers"]["X-Hermes-Session-Key"] == "s1"
    # Hermes takes an unknown model name for a real model, so "default" is not sent
    assert requests[0]["body"] == '{"input": "do it"}'
    await HermesApiClient(url, "key").async_trigger_run("do it", agent_id="fast")
    assert requests[1]["body"] == '{"model": "fast", "input": "do it"}'


async def test_trigger_run_rate_limited(gateway) -> None:
    url, _ = await gateway({("POST", "/v1/runs"): _status(429)})
    with pytest.raises(HermesApiError, match="429"):
        await HermesApiClient(url, "key").async_trigger_run("goal")


async def test_send_message_skips_tool_calls_and_names_the_conversation(gateway) -> None:
    output = [
        {"type": "function_call", "name": "web_search", "arguments": "{}"},
        {"type": "function_call_output", "output": [{"type": "input_text", "text": "raw"}]},
        {"type": "message", "content": [{"type": "output_text", "text": "the answer"}]},
    ]
    url, requests = await gateway({("POST", "/v1/responses"): _json({"output": output})})
    assert await HermesApiClient(url, "key").async_send_message("hi", "kitchen") == "the answer"
    assert requests[0]["body"] == '{"input": "hi", "conversation": "kitchen"}'


async def test_failed_turn_with_status_200_is_an_error(gateway) -> None:
    choice = {"finish_reason": "error", "message": {"content": "no such model"}}
    url, _ = await gateway(
        {
            ("POST", "/v1/chat/completions"): _json({"choices": [choice]}),
            ("POST", "/v1/responses"): _json(
                {"status": "failed", "error": {"message": "no such model"}, "output": []}
            ),
        }
    )
    client = HermesApiClient(url, "key")
    for send in (client.async_converse, client.async_send_message):
        with pytest.raises(HermesApiError, match="no such model"):
            await send("hi")


async def test_slow_reply_is_a_timeout_not_a_lost_connection(gateway) -> None:
    async def slow(request: web.Request) -> web.StreamResponse:
        await asyncio.sleep(5)
        return web.json_response({})

    url, _ = await gateway({("POST", "/v1/chat/completions"): slow})
    with pytest.raises(HermesTimeoutError):
        await HermesApiClient(url, "key", timeout=1).async_converse("hi")
