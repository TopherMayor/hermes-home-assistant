"""Home Assistant integration for Hermes Agent.

Provides:
- Conversation agent for Assist / Voice PE (hermes_assistant.conversation)
- Sensor entities for Hermes gateway health status (hermes_assistant.sensor)
- Services and events for deep Hermes integration
"""

import logging
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import homeassistant.helpers.config_validation as cv
import voluptuous as vol
from homeassistant.components.conversation import async_unset_agent
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .api import (
    HermesApiClient,
    HermesApiError,
    HermesAuthError,
    HermesConnectionError,
    api_key_from_env,
)
from .const import DOMAIN, PLATFORMS
from .runs import async_watch_run

_LOGGER = logging.getLogger(__name__)

_TEXT = vol.All(cv.string, vol.Length(min=1))
_CONVERSATION_SCHEMA = vol.Schema(
    {
        vol.Required("message"): _TEXT,
        vol.Optional("agent_id", default="default"): cv.string,
        vol.Optional("conversation_id"): cv.string,
        vol.Optional("system_prompt"): cv.string,
    }
)
_SEND_MESSAGE_SCHEMA = vol.Schema(
    {vol.Required("message"): _TEXT, vol.Optional("session_id"): cv.string}
)
_TRIGGER_RUN_SCHEMA = vol.Schema(
    {vol.Required("goal"): _TEXT, vol.Optional("agent_id", default="default"): cv.string}
)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Set up the Hermes Assistant integration via YAML (no config flow)."""
    hass.data.setdefault(DOMAIN, {})
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Hermes Assistant from a config entry."""
    _LOGGER.info("Setting up Hermes Assistant integration")

    # Get configuration
    gateway_url = entry.data.get("gateway_url", "http://localhost:8642")
    api_key = entry.data.get("api_key") or api_key_from_env()
    name = entry.data.get("name", "Hermes")
    poll_interval = entry.data.get("poll_interval", 30)

    # Create API client
    client = HermesApiClient(gateway_url, api_key, name)

    # Verify connection
    try:
        health = await client.async_get_health()
        _LOGGER.info("Connected to Hermes gateway at %s: %s", gateway_url, health)
    except HermesAuthError as e:
        _LOGGER.error("Authentication failed with Hermes gateway: %s", e)
        raise ConfigEntryNotReady(f"Authentication failed: {e}") from e
    except HermesConnectionError as e:
        _LOGGER.warning("Cannot connect to Hermes gateway at %s: %s", gateway_url, e)
        # Don't fail setup — coordinator will retry with backoff
    except Exception as e:
        _LOGGER.error("Unexpected error connecting to Hermes gateway: %s", e)
        raise ConfigEntryNotReady(f"Connection error: {e}") from e

    # Create update coordinator for sensor entity
    async def async_update():
        """Fetch gateway health, status, and capabilities; merge into one dict.

        The /health/detailed endpoint provides: version, gateway_state,
        active_agents, platforms, updated_at, pid.
        The /v1/capabilities endpoint provides: model, platform, features,
        runtime, auth. The merged dict gives the sensor entities a richer
        set of keys to display.
        """
        try:
            detailed = await client.async_get_detailed_health()
        except HermesAuthError:
            return {"error": "auth_failed"}
        except HermesConnectionError:
            return {"error": "connection_failed"}
        except (HermesApiError, ValueError) as e:
            _LOGGER.debug("Detailed health fetch error: %s", e)
            return {"error": "api_error"}

        try:
            caps = await client.async_get_capabilities()
        except Exception as e:
            _LOGGER.debug("Capabilities fetch error: %s", e)
            caps = {}

        try:
            sessions = await client.async_get_sessions()
            toolsets = await client.async_get_toolsets()
            skills = await client.async_get_skills()
        except Exception as e:
            _LOGGER.debug("Sessions/toolsets/skills fetch error: %s", e)
            sessions = []
            toolsets = []
            skills = []

        # Build merged data dict
        merged = dict(detailed or {})

        # Pull fields from capabilities
        if isinstance(caps, dict):
            if caps.get("model") and not merged.get("model"):
                merged["model"] = caps["model"]
            if caps.get("platform") and not merged.get("platform"):
                merged["platform"] = caps["platform"]

        # Map /health/detailed fields to sensor keys
        if isinstance(merged.get("active_agents"), int):
            # Only one agent process at a time → "threads" == active_agents
            merged["active_threads"] = merged["active_agents"]
        if isinstance(merged.get("platforms"), dict):
            # Count platforms that report "connected" → "error_count" of those
            # not connected (proxy for gateway-level errors)
            not_connected = sum(
                1 for p in merged["platforms"].values()
                if isinstance(p, dict) and p.get("state") != "connected"
            )
            merged["error_count"] = not_connected

        # Compute session-derived metrics from /api/sessions
        if isinstance(sessions, list) and sessions:
            now_ts = dt_util.utcnow().timestamp()
            today = dt_util.start_of_local_day()
            today_start = today.timestamp()

            active_sessions = 0
            tokens_today = 0
            cost_today = 0.0
            tokens_last = 0

            # Sort sessions by started_at descending
            sorted_sessions = sorted(
                sessions,
                key=lambda s: s.get("started_at") or 0,
                reverse=True
            )

            for sess in sessions:
                started_at = sess.get("started_at") or 0
                ended_at = sess.get("ended_at")

                # Hermes never ends API sessions, so count those used in the last 5 minutes
                if ended_at is None and now_ts - (sess.get("last_active") or now_ts) < 300:
                    active_sessions += 1

                # Sessions started today. Reasoning tokens are part of the output tokens
                if started_at >= today_start:
                    tokens_today += (
                        (sess.get("input_tokens") or 0)
                        + (sess.get("output_tokens") or 0)
                        + (sess.get("cache_read_tokens") or 0)
                        + (sess.get("cache_write_tokens") or 0)
                    )
                    cost_today += sess.get("estimated_cost_usd") or 0

            # Most recent session's total tokens
            if sorted_sessions:
                latest = sorted_sessions[0]
                tokens_last = (
                    (latest.get("input_tokens") or 0)
                    + (latest.get("output_tokens") or 0)
                    + (latest.get("cache_read_tokens") or 0)
                    + (latest.get("cache_write_tokens") or 0)
                )

            # Set model from the most recent session (actual LLM being used,
            # e.g. "MiniMax-M3"). /v1/capabilities.model returns the platform
            # name ("hermes-agent") which is less useful for the dashboard.
            if sorted_sessions:
                latest_model = sorted_sessions[0].get("model")
                if latest_model:
                    merged["model"] = latest_model

            merged["rss_mb"] = active_sessions
            merged["context_limit"] = tokens_today
            merged["context_pct"] = tokens_last
            merged["estimated_cost_today"] = round(cost_today, 4)

            # Yesterday's totals for trend comparison
            yesterday_start = dt_util.start_of_local_day(today - timedelta(hours=12)).timestamp()
            cost_yesterday = 0.0
            tokens_yesterday = 0
            for sess in sessions:
                started_at = sess.get("started_at") or 0
                if yesterday_start <= started_at < today_start:
                    cost_yesterday += sess.get("estimated_cost_usd") or 0
                    tokens_yesterday += (
                        (sess.get("input_tokens") or 0)
                        + (sess.get("output_tokens") or 0)
                        + (sess.get("cache_read_tokens") or 0)
                        + (sess.get("cache_write_tokens") or 0)
                    )
            merged["estimated_cost_yesterday"] = round(cost_yesterday, 4)
            merged["tokens_yesterday"] = tokens_yesterday

            # Trend (percent change vs yesterday). When yesterday is zero,
            # we report None which HA renders as 'unknown'.
            if cost_yesterday > 0:
                cost_trend_pct = round(
                    ((cost_today - cost_yesterday) / cost_yesterday) * 100, 2
                )
                merged["cost_trend_pct"] = cost_trend_pct
            else:
                merged["cost_trend_pct"] = None

            if tokens_yesterday > 0:
                token_trend_pct = round(
                    ((tokens_today - tokens_yesterday) / tokens_yesterday) * 100, 2
                )
                merged["token_trend_pct"] = token_trend_pct
            else:
                merged["token_trend_pct"] = None

        # Toolset count
        if isinstance(toolsets, list):
            merged["toolsets_enabled"] = sum(
                1 for t in toolsets if isinstance(t, dict) and t.get("enabled")
            )
            merged["toolsets_total"] = len(toolsets)

        # Skills count
        if isinstance(skills, list):
            merged["skills_loaded"] = len(skills)

        # Features count from capabilities
        if isinstance(caps, dict):
            features = caps.get("features", {})
            if isinstance(features, dict):
                merged["features_enabled"] = sum(
                    1 for v in features.values() if v is True
                )

        return merged

    coordinator = DataUpdateCoordinator(
        hass,
        _LOGGER,
        name=DOMAIN,
        update_method=async_update,
        update_interval=timedelta(seconds=poll_interval),
    )

    await coordinator.async_config_entry_first_refresh()

    # Store in hass.data
    hass.data[DOMAIN][entry.entry_id] = {
        "coordinator": coordinator,
        "client": client,
        "gateway_url": gateway_url,
        "api_key": api_key,
        "name": name,
    }

    # Register services
    _register_services(hass, entry, client, gateway_url)

    # Forward discovery so Hermes gateway gets HA events
    # (Hermes HomeAssistant adapter watches state_changed via WebSocket)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    _LOGGER.info("Unloading Hermes Assistant")

    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

    if unload_ok:
        async_unset_agent(hass, entry)
        entry_data = hass.data[DOMAIN].pop(entry.entry_id, {})
        client: HermesApiClient | None = entry_data.get("client")
        if client:
            await client.async_close()

        # Remove services
        for service_name in [
            "hermes_conversation",
            "hermes_send_message",
            "hermes_trigger_run",
        ]:
            hass.services.async_remove(DOMAIN, service_name)

    return unload_ok


def _register_services(
    hass: HomeAssistant, entry: ConfigEntry, client: HermesApiClient, gateway_url: str
) -> None:
    """Register the actions. Each one returns its result as response data."""

    async def hermes_conversation(call: ServiceCall) -> dict[str, Any]:
        """Send a conversation message and return the reply."""
        return {
            "response": await client.async_converse(
                message=call.data["message"],
                agent_id=call.data["agent_id"],
                conversation_id=call.data.get("conversation_id"),
                system_prompt=call.data.get("system_prompt"),
            )
        }

    async def hermes_send_message(call: ServiceCall) -> dict[str, Any]:
        """Send a message through the Responses API and return the reply."""
        return {
            "response": await client.async_send_message(
                message=call.data["message"], session_id=call.data.get("session_id")
            )
        }

    async def hermes_trigger_run(call: ServiceCall) -> dict[str, Any]:
        """Start a background run and return its ID. Events report the result."""
        run = await client.async_trigger_run(
            goal=call.data["goal"], agent_id=call.data["agent_id"]
        )
        entry.async_create_background_task(
            hass,
            async_watch_run(hass, client, gateway_url, run["run_id"]),
            f"{DOMAIN} run {run['run_id']}",
        )
        return run

    def register(name: str, action: Callable, schema: vol.Schema) -> None:
        async def handle(call: ServiceCall) -> dict[str, Any]:
            try:
                return await action(call)
            except (HermesApiError, HermesAuthError, HermesConnectionError, ValueError) as err:
                raise HomeAssistantError(f"Hermes: {err}") from err

        hass.services.async_register(
            DOMAIN, name, handle, schema=schema, supports_response=SupportsResponse.OPTIONAL
        )

    register("hermes_conversation", hermes_conversation, _CONVERSATION_SCHEMA)
    register("hermes_send_message", hermes_send_message, _SEND_MESSAGE_SCHEMA)
    register("hermes_trigger_run", hermes_trigger_run, _TRIGGER_RUN_SCHEMA)
