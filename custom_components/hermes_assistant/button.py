"""button.py — Hermes gateway control buttons.

Provides HA button entities for:
  - Restart gateway (POST /v1/runs/{run_id}/stop + restart signal)
  - Refresh sensors (force immediate coordinator refresh)
  - Trigger health check (hit /health/detailed on demand)
  - Clear conversation history (continue in new Hermes sessions)
"""

import logging

from homeassistant.components.button import ButtonDeviceClass, ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo

from .api import HermesApiClient
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)


class HermesRefreshSensorsButton(ButtonEntity):
    """Button to force an immediate sensor refresh."""

    _attr_has_entity_name = True
    _attr_device_class = ButtonDeviceClass.RESTART
    _attr_icon = "mdi:refresh"

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        coordinator,
        gateway_url: str,
    ) -> None:
        self._hass = hass
        self._entry = entry
        self._coordinator = coordinator
        self._gateway_url = gateway_url
        self._attr_unique_id = f"{DOMAIN}_refresh_sensors"
        self._attr_name = "Refresh Sensors"

    @property
    def device_info(self) -> DeviceInfo:
        name = self._entry.data.get("name", "Assistant")
        return DeviceInfo(
            identifiers={(DOMAIN, self._entry.entry_id)},
            name=f"Hermes {name}",
            manufacturer="Hermes Agent",
        )

    async def async_press(self) -> None:
        """Trigger immediate coordinator refresh."""
        await self._coordinator.async_refresh()
        _LOGGER.debug("Manual sensor refresh triggered via button")


class HermesHealthCheckButton(ButtonEntity):
    """Button to trigger a Hermes gateway health check."""

    _attr_has_entity_name = True
    _attr_device_class = ButtonDeviceClass.IDENTIFY
    _attr_icon = "mdi:heart-pulse"

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        gateway_url: str,
        client: HermesApiClient,
    ) -> None:
        self._hass = hass
        self._entry = entry
        self._gateway_url = gateway_url
        self._client = client
        self._attr_unique_id = f"{DOMAIN}_health_check"
        self._attr_name = "Health Check"

    @property
    def device_info(self) -> DeviceInfo:
        name = self._entry.data.get("name", "Assistant")
        return DeviceInfo(
            identifiers={(DOMAIN, self._entry.entry_id)},
            name=f"Hermes {name}",
            manufacturer="Hermes Agent",
        )

    async def async_press(self) -> None:
        """Get the detailed health and fire an event so automations can react."""
        try:
            data = await self._client.async_get_detailed_health()
        except Exception as exc:
            _LOGGER.warning("Health check button failed: %s", exc)
            self._hass.bus.async_fire(
                f"{DOMAIN}_health_check_failed",
                {"gateway_url": self._gateway_url, "error": str(exc)},
            )
            return
        self._hass.bus.async_fire(
            f"{DOMAIN}_health_check_completed",
            {
                "gateway_url": self._gateway_url,
                "status": data.get("status"),
                "version": data.get("version"),
                "gateway_state": data.get("gateway_state"),
                "active_agents": data.get("active_agents"),
            },
        )


class HermesClearHistoryButton(ButtonEntity):
    """Button to make Hermes forget the current conversations."""

    _attr_has_entity_name = True
    _attr_device_class = ButtonDeviceClass.UPDATE
    _attr_icon = "mdi:history-clear"

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
    ) -> None:
        self._hass = hass
        self._entry = entry
        self._attr_unique_id = f"{DOMAIN}_clear_history"
        self._attr_name = "Clear Conversation History"

    @property
    def device_info(self) -> DeviceInfo:
        name = self._entry.data.get("name", "Assistant")
        return DeviceInfo(
            identifiers={(DOMAIN, self._entry.entry_id)},
            name=f"Hermes {name}",
            manufacturer="Hermes Agent",
        )

    async def async_press(self) -> None:
        """Start the next message of every conversation without its earlier messages."""
        self._hass.data[DOMAIN][self._entry.entry_id]["conversation_agent"].clear_history()
        self._hass.bus.async_fire(
            f"{DOMAIN}_history_cleared",
            {"entry_id": self._entry.entry_id},
        )


class HermesRestartButton(ButtonEntity):
    """Button to request Hermes gateway restart via Hermes local SSH.

    This button SSHs to the Hermes host and runs `hermes gateway restart`.
    Requires the SSH credentials to be configured in the integration config.
    """

    _attr_has_entity_name = True
    _attr_device_class = ButtonDeviceClass.RESTART
    _attr_icon = "mdi:restart"

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
    ) -> None:
        self._hass = hass
        self._entry = entry
        self._attr_unique_id = f"{DOMAIN}_restart_gateway"
        self._attr_name = "Restart Gateway"

    @property
    def device_info(self) -> DeviceInfo:
        name = self._entry.data.get("name", "Assistant")
        return DeviceInfo(
            identifiers={(DOMAIN, self._entry.entry_id)},
            name=f"Hermes {name}",
            manufacturer="Hermes Agent",
        )

    async def async_press(self) -> None:
        """SSH to Hermes host and run `hermes gateway restart`."""
        ssh_host = self._entry.data.get("ssh_host")
        ssh_user = self._entry.data.get("ssh_user")
        ssh_key_path = self._entry.data.get("ssh_key_path")

        if not ssh_host:
            _LOGGER.warning(
                "Restart button pressed but SSH host not configured. "
                "Set 'ssh_host' in the integration configuration."
            )
            self._hass.bus.async_fire(
                f"{DOMAIN}_restart_failed",
                {"reason": "ssh_host not configured", "entry_id": self._entry.entry_id},
            )
            return

        import asyncssh

        try:
            async with asyncssh.connect(
                host=ssh_host,
                username=ssh_user or "root",
                client_keys=[ssh_key_path] if ssh_key_path else (),
            ) as conn:
                result = await conn.run("hermes gateway restart", check=True)
                _LOGGER.info(
                    "Gateway restart initiated via button: %s",
                    result.stdout or "command sent",
                )
                self._hass.bus.async_fire(
                    f"{DOMAIN}_restart_initiated",
                    {"ssh_host": ssh_host, "entry_id": self._entry.entry_id},
                )
        except Exception as exc:
            _LOGGER.error("Gateway restart button failed: %s", exc)
            self._hass.bus.async_fire(
                f"{DOMAIN}_restart_failed",
                {"ssh_host": ssh_host, "error": str(exc), "entry_id": self._entry.entry_id},
            )


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities
) -> bool:
    """Set up button entities for a config entry."""
    entry_data = hass.data[DOMAIN].get(entry.entry_id, {})
    coordinator = entry_data.get("coordinator")
    gateway_url = entry.data.get("gateway_url", "http://localhost:8642")

    buttons = [
        HermesRefreshSensorsButton(hass, entry, coordinator, gateway_url),
        HermesHealthCheckButton(hass, entry, gateway_url, entry_data["client"]),
        HermesClearHistoryButton(hass, entry),
    ]

    # Only add restart button if SSH host is configured
    if entry.data.get("ssh_host"):
        buttons.append(HermesRestartButton(hass, entry))
    async_add_entities(buttons)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload button entities."""
    return True
