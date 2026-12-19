"""Checks against a real Home Assistant, skipped when it is not installed.

Run with: pip install pytest-homeassistant-custom-component
          pytest tests/test_home_assistant.py
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant.components import conversation
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.core import Context, HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.hermes_assistant.const import DOMAIN

KEY = "a-good-key-of-16-characters"


class Gateway:
    """A stand-in Hermes that remembers the messages of each session."""

    def __init__(self) -> None:
        self.url = ""
        self.sessions: dict[str, list[str]] = {}
        self.chat_status = 200

    async def health(self, request: web.Request) -> web.Response:
        return web.json_response({"status": "ok", "platform": "hermes-agent"})

    async def other(self, request: web.Request) -> web.Response:
        if request.headers.get("Authorization") != f"Bearer {KEY}":
            return web.json_response({"error": "bad key"}, status=401)
        return web.json_response({"object": "list", "data": []})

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

    agent = conversation.async_get_agent(hass, entry_id)
    assert agent is not None
    assert agent.supported_languages == "*"

    # Deleting the entry removes the agent, and it can be added again
    removed = await hass.config_entries.async_remove(entry_id)
    assert removed == {"require_restart": False}
    assert conversation.async_get_agent(hass, entry_id) is None
    entry_id = await _add_hermes(hass, gateway.url)
    assert (await say("back", None)).response.speech["plain"]["speech"] == "message 1"
