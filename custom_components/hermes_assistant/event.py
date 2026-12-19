"""event.py — Home Assistant event entity for the Hermes gateway.

Shows when the gateway last became healthy or unhealthy, and fires the same
change on the Home Assistant event bus for automations:
  - hermes_assistant_gateway_healthy
  - hermes_assistant_gateway_unhealthy

The events of background runs are fired by runs.py.
"""

from homeassistant.components.event import EventEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity, DataUpdateCoordinator

from .const import DOMAIN


class HermesGatewayEventEntity(CoordinatorEntity, EventEntity):
    """Event entity that reports when the Hermes gateway goes down or comes back."""

    _attr_has_entity_name = True
    _attr_name = "Hermes Gateway Events"
    _attr_event_types = ["gateway_healthy", "gateway_unhealthy"]

    def __init__(
        self, entry: ConfigEntry, coordinator: DataUpdateCoordinator, gateway_url: str
    ) -> None:
        super().__init__(coordinator)
        self._gateway_url = gateway_url
        self._was_healthy = self._is_healthy()
        self._attr_unique_id = f"{DOMAIN}_gateway_events"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=f"Hermes {entry.data.get('name', 'Assistant')}",
            manufacturer="Hermes Agent",
        )

    def _is_healthy(self) -> bool:
        return self.coordinator.last_update_success and self.coordinator.data.get("status") == "ok"

    @property
    def available(self) -> bool:
        """Always available, so the last event stays visible while the gateway is down."""
        return True

    @callback
    def _handle_coordinator_update(self) -> None:
        """Fire an event when the gateway changed between healthy and unhealthy."""
        healthy = self._is_healthy()
        if healthy == self._was_healthy:
            return
        self._was_healthy = healthy
        event_type = "gateway_healthy" if healthy else "gateway_unhealthy"
        data = {
            "gateway_url": self._gateway_url,
            "status": self.coordinator.data.get("status"),
            "error": self.coordinator.data.get("error"),
        }
        self._trigger_event(event_type, data)
        self.async_write_ha_state()
        self.hass.bus.async_fire(f"{DOMAIN}_{event_type}", data)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities
) -> bool:
    """Set up the event entity for a config entry."""
    entry_data = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [HermesGatewayEventEntity(entry, entry_data["coordinator"], entry_data["gateway_url"])]
    )
    return True
