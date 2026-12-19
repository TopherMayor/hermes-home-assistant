"""Checks against a real Hermes gateway, skipped unless you name one.

Run with: HERMES_TEST_URL=http://localhost:8642 HERMES_TEST_KEY=... \\
          pytest tests/test_live_gateway.py --no-cov

It sends a few short messages to the model set up in Hermes.
"""

from __future__ import annotations

import asyncio
import os
from uuid import uuid4

import pytest

from custom_components.hermes_assistant.api import HermesApiClient, HermesAuthError

URL = os.getenv("HERMES_TEST_URL", "")
KEY = os.getenv("HERMES_TEST_KEY", "")

pytestmark = pytest.mark.skipif(not (URL and KEY), reason="no live Hermes gateway given")


async def test_key_and_status() -> None:
    client = HermesApiClient(URL, KEY)
    await client.async_check_api_key()
    health = await client.async_get_detailed_health()
    assert health["status"] in ("ok", "degraded")
    assert health["version"]
    assert health["platforms"]["api_server"]["state"] == "connected"
    assert (await client.async_get_capabilities())["model"]
    with pytest.raises(HermesAuthError):
        await HermesApiClient(URL, "wrong-key-wrong-key").async_check_api_key()


@pytest.mark.parametrize("method", ["async_converse", "async_send_message"])
async def test_follow_up_remembers_the_first_message(method: str) -> None:
    client = HermesApiClient(URL, KEY)
    name = {
        "async_converse": "conversation_id",
        "async_send_message": "session_id",
    }[method]
    session = {name: f"ha-test-{uuid4().hex}"}
    send = getattr(client, method)
    assert await send("The code word is Marzipan. Reply with OK.", **session)
    assert "marzipan" in (await send("What is the code word?", **session)).lower()

    sessions = await client.async_get_sessions()
    assert {"model", "started_at", "last_active", "input_tokens"} <= sessions[0].keys()


async def test_run_completes() -> None:
    client = HermesApiClient(URL, KEY)
    run = await client.async_trigger_run("Reply with the word Marzipan.")
    async with asyncio.timeout(120):
        while (status := await client.async_get_run_status(run["run_id"]))["status"] in (
            "queued",
            "started",
            "running",
        ):
            await asyncio.sleep(1)
    assert status["status"] == "completed", status
    assert "marzipan" in status["output"].lower()
