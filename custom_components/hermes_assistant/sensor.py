"""Sensor entities for Hermes gateway health monitoring."""

import logging
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

# Sensor configuration: (key, name, device_class, unit, icon, entity_category, state_class)
SENSORS = [
    (
        "model",
        "Hermes Model",
        SensorDeviceClass.ENUM,
        None,
        "mdi:robot",
        EntityCategory.DIAGNOSTIC,
        None,
    ),
    (
        "context_pct",
        "Last Session Tokens",
        None,
        "tokens",
        "mdi:message-text",
        EntityCategory.DIAGNOSTIC,
        SensorStateClass.MEASUREMENT,
    ),
    (
        "context_limit",
        "Tokens Today",
        None,
        "tokens",
        "mdi:database",
        EntityCategory.DIAGNOSTIC,
        None,
    ),
    (
        "active_threads",
        "Active Threads",
        None,
        "threads",
        "mdi:account-multiple",
        EntityCategory.DIAGNOSTIC,
        SensorStateClass.MEASUREMENT,
    ),
    (
        "rss_mb",
        "Active Sessions",
        None,
        "sessions",
        "mdi:message-draw",
        EntityCategory.DIAGNOSTIC,
        SensorStateClass.MEASUREMENT,
    ),
    # count of platforms not in "connected" state
    (
        "error_count",
        "Error Count",
        None,
        "errors",
        "mdi:alert-circle",
        EntityCategory.DIAGNOSTIC,
        SensorStateClass.MEASUREMENT,
    ),
    (
        "version",
        "Hermes Version",
        SensorDeviceClass.ENUM,
        None,
        "mdi:information",
        EntityCategory.DIAGNOSTIC,
        None,
    ),
    (
        "estimated_cost_today",
        "Cost Today",
        None,
        "USD",
        "mdi:currency-usd",
        EntityCategory.DIAGNOSTIC,
        SensorStateClass.TOTAL_INCREASING,
    ),
    (
        "estimated_cost_yesterday",
        "Cost Yesterday",
        None,
        "USD",
        "mdi:currency-usd-circle",
        EntityCategory.DIAGNOSTIC,
        SensorStateClass.TOTAL_INCREASING,
    ),
    (
        "cost_trend_pct",
        "Cost Trend",
        None,
        "%",
        "mdi:trending-up",
        EntityCategory.DIAGNOSTIC,
        SensorStateClass.MEASUREMENT,
    ),
    (
        "token_trend_pct",
        "Token Trend",
        None,
        "%",
        "mdi:chart-line",
        EntityCategory.DIAGNOSTIC,
        SensorStateClass.MEASUREMENT,
    ),
    (
        "tokens_yesterday",
        "Tokens Yesterday",
        None,
        "tokens",
        "mdi:counter",
        EntityCategory.DIAGNOSTIC,
        SensorStateClass.TOTAL_INCREASING,
    ),
]


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities
):
    """Set up Hermes sensor entities from a config entry."""
    entry_data = hass.data.get(DOMAIN, {}).get(entry.entry_id, {})
    coordinator = entry_data.get("coordinator")

    entities = []
    for row in SENSORS:
        key, name, device_class, unit, icon, category, state_class = row
        entity = HermesSensorEntity(
            coordinator=coordinator,
            entry_id=entry.entry_id,
            key=key,
            name=name,
            device_class=device_class,
            unit=unit,
            icon=icon,
            entity_category=category,
            state_class=state_class,
        )
        entities.append(entity)

    async_add_entities(entities)


class HermesSensorEntity(CoordinatorEntity, SensorEntity):
    """A sensor entity exposing Hermes gateway health and status."""

    _attr_attribution = "Hermes Agent Gateway"

    def __init__(
        self,
        coordinator,
        entry_id: str,
        key: str,
        name: str,
        device_class: SensorDeviceClass | None,
        unit: str | None,
        icon: str,
        entity_category: EntityCategory,
        state_class: SensorStateClass | None = None,
    ):
        super().__init__(coordinator)
        self.entry_id = entry_id
        self._key = key
        self._attr_name = name
        self._attr_native_unit_of_measurement = unit
        self._attr_icon = icon
        self._attr_entity_category = entity_category
        self._attr_device_class = device_class
        self._attr_state_class = state_class

        # Entity ID
        self._attr_unique_id = f"{DOMAIN}_{entry_id}_{key}"

        # Device info
        entry_data = coordinator.hass.data.get(DOMAIN, {}).get(entry_id, {})
        gateway_url = entry_data.get("gateway_url", "unknown")
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry_id)},
            "name": f"Hermes Gateway ({gateway_url})",
            "manufacturer": "Hermes Agent",
            "model": "API Gateway",
            "sw_version": entry_data.get("version", "0.14+"),
        }

    @property
    def available(self) -> bool:
        """Return False while the gateway cannot be reached."""
        return super().available and "error" not in self.coordinator.data

    @property
    def native_value(self):
        """Return the current sensor value from coordinator data."""
        return self.coordinator.data.get(self._key)

    @property
    def options(self) -> list[str] | None:
        """Return options for enum device class sensors.

        The values are dynamic — the gateway may report a model or a version
        we don't know about in advance. We include the current value plus a generic
        "unknown" fallback so HA's enum validation passes either way.
        """
        if self._key == "model":
            # Dynamic: actual LLM model from /api/sessions
            # (e.g. "MiniMax-M3", "claude-3-opus") + "unknown" fallback.
            data = self.coordinator.data or {}
            current = data.get("model") if isinstance(data, dict) else None
            opts = [v for v in (current, "unknown") if v]
            return opts or ["unknown"]
        if self._key == "version":
            data = self.coordinator.data or {}
            current = data.get("version") if isinstance(data, dict) else None
            opts = [v for v in (current, "unknown") if v]
            return opts or ["unknown"]
        return None

    @property
    def extra_state_attributes(self) -> dict:
        """Return extra state attributes for richer diagnostics."""
        attrs: dict[str, Any] = {}
        data = self.coordinator.data or {}
        if self._key == "context_pct":
            # Now: tokens used by the most recent session
            attrs["metric"] = "tokens_last_session"
            attrs["warning_threshold"] = 100000
            attrs["critical_threshold"] = 500000
        if self._key == "context_limit":
            # Now: total tokens used today (across all sessions)
            attrs["metric"] = "tokens_today"
        if self._key == "active_threads":
            attrs["max_threads"] = data.get("max_threads", 10)
        if self._key == "rss_mb":
            # Now: number of sessions used in the last 5 minutes
            attrs["metric"] = "active_sessions"
        return attrs
