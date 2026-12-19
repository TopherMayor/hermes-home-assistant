"""Checks against a real Home Assistant, skipped when it is not installed.

Run with: pip install pytest-homeassistant-custom-component
          pytest tests/test_home_assistant.py
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant.components import conversation
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.core import Context, Event, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.hermes_assistant import runs
from custom_components.hermes_assistant.const import DOMAIN

KEY = "a-good-key-of-16-characters"


class Gateway:
    """A stand-in Hermes that remembers the messages of each session."""

    def __init__(self) -> None:
        self.url = ""
        self.sessions: dict[str, list[str]] = {}
        self.chat_status = 200
        self.detailed_status = 200
        self.run: dict[str, object] = {}

    async def health(self, request: web.Request) -> web.Response:
        return web.json_response({"status": "ok", "platform": "hermes-agent"})

    async def other(self, request: web.Request) -> web.Response:
        if request.headers.get("Authorization") != f"Bearer {KEY}":
            return web.json_response({"error": "bad key"}, status=401)
        return web.json_response({"object": "list", "data": []})

    async def detailed(self, request: web.Request) -> web.Response:
        body = {
            "status": "ok",
            "version": "1.0.7",
            "gateway_state": "running",
            "active_agents": 0,
            "platforms": {"api_server": {"state": "connected"}},
        }
        return web.json_response(body, status=self.detailed_status)

    async def list_sessions(self, request: web.Request) -> web.Response:
        now = time.time()
        old = {"started_at": now - 600, "last_active": now - 600, "ended_at": None}
        new = {"started_at": now, "last_active": now, "ended_at": None, "input_tokens": 120}
        return web.json_response({"data": [{**new, "model": "qwen3"}, old]})

    async def responses(self, request: web.Request) -> web.Response:
        body = await request.json()
        turns = self.sessions.setdefault(body["conversation"], [])
        turns.append(body["input"])
        part = {"type": "output_text", "text": f"message {len(turns)}"}
        return web.json_response({"output": [{"type": "message", "content": [part]}]})

    async def start_run(self, request: web.Request) -> web.Response:
        if "input" not in await request.json():
            return web.json_response({"error": "Missing 'input' field"}, status=400)
        return web.json_response({"run_id": "r1", "status": "started"}, status=202)

    async def run_status(self, request: web.Request) -> web.Response:
        return web.json_response(self.run)

    async def chat(self, request: web.Request) -> web.Response:
        if self.chat_status != 200:
            return web.json_response({"error": "failed"}, status=self.chat_status)
        turns = self.sessions.setdefault(request.headers["X-Hermes-Session-Id"], [])
        turns.append((await request.json())["messages"][-1]["content"])
        reply = {"role": "assistant", "content": f"message {len(turns)}"}
        return web.json_response({"choices": [{"message": reply}]})


@pytest.fixture
async def gateway(socket_enabled: None) -> AsyncIterator[Gateway]:
    gateway = Gateway()
    app = web.Application()
    app.router.add_get("/health", gateway.health)
    app.router.add_post("/v1/chat/completions", gateway.chat)
    app.router.add_get("/health/detailed", gateway.detailed)
    app.router.add_get("/api/sessions", gateway.list_sessions)
    app.router.add_post("/v1/responses", gateway.responses)
    app.router.add_post("/v1/runs", gateway.start_run)
    app.router.add_get("/v1/runs/r1", gateway.run_status)
    app.router.add_get("/{path:.*}", gateway.other)
    async with TestServer(app) as server:
        gateway.url = str(server.make_url("")).rstrip("/")
        yield gateway


async def _add_hermes(hass: HomeAssistant, url: str) -> str:
    """Add Hermes through the setup dialog and return the entry ID."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_USER},
        data={"name": "Hermes", "url": url, "api_key": KEY, "poll_interval": 30},
    )
    assert result["type"] == "create_entry", result
    await hass.async_block_till_done()
    entry = result["result"]
    assert entry.state is ConfigEntryState.LOADED
    return entry.entry_id


def _state(hass: HomeAssistant, name: str) -> str:
    """Return the state of the Hermes entity whose ID ends with this name."""
    (entity_id,) = (i for i in hass.states.async_entity_ids() if i.endswith(f"_{name}"))
    return hass.states.get(entity_id).state


async def _press(hass: HomeAssistant, name: str) -> None:
    (entity_id,) = (i for i in hass.states.async_entity_ids("button") if i.endswith(f"_{name}"))
    await hass.services.async_call("button", "press", {"entity_id": entity_id}, blocking=True)
    await hass.async_block_till_done()


async def test_conversation_and_re_add(
    hass: HomeAssistant, enable_custom_integrations: None, gateway: Gateway
) -> None:
    assert await async_setup_component(hass, "homeassistant", {})
    entry_id = await _add_hermes(hass, gateway.url)

    async def say(text: str, conversation_id: str | None) -> conversation.ConversationResult:
        return await conversation.async_converse(
            hass, text, conversation_id, Context(), language="en", agent_id=entry_id
        )

    # Follow-up messages stay in the same Hermes session
    first = await say("hello", None)
    assert first.response.speech["plain"]["speech"] == "message 1"
    second = await say("and again", first.conversation_id)
    assert second.response.speech["plain"]["speech"] == "message 2"
    assert second.conversation_id == first.conversation_id
    assert list(gateway.sessions.values()) == [["hello", "and again"]]

    # A new conversation starts a new session
    await say("something else", None)
    assert len(gateway.sessions) == 2

    # Failures become an error reply
    for status, words in ((401, "check your API key"), (500, "Hermes error")):
        gateway.chat_status = status
        failed = await say("hello", first.conversation_id)
        assert failed.response.error_code == "unknown"
        assert words in failed.response.speech["plain"]["speech"]
    gateway.chat_status = 200

    # The button makes the same conversation start over
    await _press(hass, "clear_conversation_history")
    fresh = await say("hello", first.conversation_id)
    assert fresh.response.speech["plain"]["speech"] == "message 1"

    agent = conversation.async_get_agent(hass, entry_id)
    assert agent is not None
    assert agent.supported_languages == "*"

    # Deleting the entry removes the agent, and it can be added again
    removed = await hass.config_entries.async_remove(entry_id)
    assert removed == {"require_restart": False}
    assert conversation.async_get_agent(hass, entry_id) is None
    entry_id = await _add_hermes(hass, gateway.url)
    assert (await say("back", None)).response.speech["plain"]["speech"] == "message 1"


async def test_actions_return_replies_and_errors(
    hass: HomeAssistant, enable_custom_integrations: None, gateway: Gateway
) -> None:
    assert await async_setup_component(hass, "homeassistant", {})
    await _add_hermes(hass, gateway.url)

    async def call(action: str, **data: str) -> Any:
        return await hass.services.async_call(
            DOMAIN, action, data, blocking=True, return_response=True
        )

    for number in (1, 2):
        reply = {"response": f"message {number}"}
        assert await call("hermes_conversation", message="hi", conversation_id="a") == reply
        assert await call("hermes_send_message", message="hi", session_id="b") == reply

    gateway.chat_status = 500
    with pytest.raises(HomeAssistantError, match="500"):
        await call("hermes_conversation", message="hi", conversation_id="a")


@pytest.mark.parametrize(
    ("status", "event"),
    [
        ("completed", "run_completed"),
        ("failed", "run_failed"),
        ("unknown", "run_failed"),
        ("cancelled", "run_cancelled"),
    ],
)
async def test_run_fires_events(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    gateway: Gateway,
    monkeypatch: pytest.MonkeyPatch,
    status: str,
    event: str,
) -> None:
    monkeypatch.setattr(runs, "RUN_POLL_INTERVAL", 0.05)
    assert await async_setup_component(hass, "homeassistant", {})
    await _add_hermes(hass, gateway.url)
    fired: list[Event] = []
    for name in ("run_started", "run_approval_required", event):
        hass.bus.async_listen(f"{DOMAIN}_{name}", fired.append)

    async def wait_for(count: int) -> None:
        async with asyncio.timeout(5):
            while len(fired) < count:
                await asyncio.sleep(0.02)

    prompt = {"kind": "approval", "prompt_id": "p1", "command": "ls"}
    gateway.run = {"status": "waiting_for_approval", "pending_controls": [prompt]}
    run = await hass.services.async_call(
        DOMAIN, "hermes_trigger_run", {"goal": "x"}, blocking=True, return_response=True
    )
    assert run == {"run_id": "r1", "status": "started"}
    await wait_for(2)
    await asyncio.sleep(0.2)  # further checks do not repeat the approval event
    gateway.run = {"status": status, "output": "done"}
    await wait_for(3)
    names = [e.event_type.removeprefix(f"{DOMAIN}_") for e in fired]
    assert names == ["run_started", "run_approval_required", event]
    assert fired[1].data["approval"] == prompt
    assert fired[2].data["run_id"] == "r1"
    assert fired[2].data["output"] == "done"
    assert fired[2].data["error"] == ("done" if event == "run_failed" else None)


async def test_entities_follow_the_gateway(
    hass: HomeAssistant, enable_custom_integrations: None, gateway: Gateway
) -> None:
    assert await async_setup_component(hass, "homeassistant", {})
    await _add_hermes(hass, gateway.url)
    fired: list[Event] = []
    for name in ("gateway_healthy", "gateway_unhealthy", "health_check_completed"):
        hass.bus.async_listen(f"{DOMAIN}_{name}", fired.append)

    async def poll() -> None:
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=31))
        await hass.async_block_till_done(wait_background_tasks=True)

    assert _state(hass, "hermes_online") == "on"
    assert _state(hass, "hermes_model") == "qwen3"
    assert _state(hass, "active_sessions") == "1"
    assert _state(hass, "last_session_tokens") == "120"

    gateway.detailed_status = 503
    await poll()
    assert _state(hass, "hermes_online") == "off"
    assert _state(hass, "hermes_model") == "unavailable"
    gateway.detailed_status = 200
    await poll()
    assert _state(hass, "hermes_online") == "on"
    await _press(hass, "health_check")
    names = [e.event_type.removeprefix(f"{DOMAIN}_") for e in fired]
    assert names == ["gateway_unhealthy", "gateway_healthy", "health_check_completed"]
    assert fired[2].data["version"] == "1.0.7"
