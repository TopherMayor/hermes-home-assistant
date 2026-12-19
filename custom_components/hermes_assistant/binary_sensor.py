"""binary_sensor.py — Hermes gateway online/offline status sensors."""

import logging

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)


class HermesOnlineBinarySensor(CoordinatorEntity, BinarySensorEntity):
    """Binary sensor that tracks Hermes gateway online/offline state.

    Reads state directly from the coordinator's data dict, which is updated
    by the coordinator on every poll cycle. This is simpler and more
    reliable than tracking a separate timestamp.
    """

    _attr_has_entity_name = True
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        coordinator,
        gateway_url: str,
    ) -> None:
        self._hass = hass
        self._entry = entry
        self._gateway_url = gateway_url
        self._attr_unique_id = f"{DOMAIN}_online"
        self._attr_name = "Hermes Online"
        super().__init__(coordinator)

    @property
    def device_info(self) -> DeviceInfo:
        name = self._entry.data.get("name", "Assistant")
        return DeviceInfo(
            identifiers={(DOMAIN, self._entry.entry_id)},
            name=f"Hermes {name}",
            manufacturer="Hermes Agent",
            model="API Gateway",
        )

    @property
    def available(self) -> bool:
        """Always available, so an unreachable gateway shows as disconnected."""
        return True

    @property
    def is_on(self) -> bool | None:
        """Return True if Hermes gateway is online."""
        return self.coordinator.last_update_success and "error" not in self.coordinator.data

    @property
    def extra_state_attributes(self) -> dict:
        """Return additional state attributes."""
        attrs = {
            "gateway_url": self._gateway_url,
            "last_update_success": getattr(self.coordinator, "last_update_success", None),
        }
        if self.coordinator.data and "error" in self.coordinator.data:
            attrs["last_error"] = self.coordinator.data["error"]
        return attrs


class HermesConnectionQualitySensor(CoordinatorEntity, BinarySensorEntity):
    """Binary sensor tracking connection quality — Good / Degraded.

    Based on poll failure rate and response latency from the coordinator.
    """

    _attr_has_entity_name = True
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        coordinator,
        gateway_url: str,
    ) -> None:
        self._hass = hass
        self._entry = entry
        self._gateway_url = gateway_url
        self._attr_unique_id = f"{DOMAIN}_connection_quality"
        self._attr_name = "Hermes Connection Quality"
        self._failure_count = 0
        self._success_count = 0
        super().__init__(coordinator)

    @property
    def device_info(self) -> DeviceInfo:
        name = self._entry.data.get("name", "Assistant")
        return DeviceInfo(
            identifiers={(DOMAIN, self._entry.entry_id)},
            name=f"Hermes {name}",
            manufacturer="Hermes Agent",
        )

    @property
    def is_on(self) -> bool | None:
        """Return True if connection quality is Good.

        Degraded if failure rate > 20% over the tracked polls.
        """
        total = self._failure_count + self._success_count
        if total == 0:
            return None  # Not enough data yet

        failure_rate = self._failure_count / total
        return failure_rate < 0.2

    def _handle_coordinator_update(self) -> None:
        """Count the poll as a success or a failure."""
        if self.coordinator.last_update_success and "error" not in self.coordinator.data:
            self._success_count += 1
        else:
            self._failure_count += 1
        self._trim_counts()
        super()._handle_coordinator_update()

    def _trim_counts(self) -> None:
        """Keep counts bounded to last 10 polls."""
        if self._success_count + self._failure_count > 10:
            # Halve both to keep sliding window
            self._success_count //= 2
            self._failure_count //= 2

    @property
    def extra_state_attributes(self) -> dict:
        """Return connection quality attributes."""
        total = self._success_count + self._failure_count
        return {
            "gateway_url": self._gateway_url,
            "total_polls": total,
            "success_count": self._success_count,
            "failure_count": self._failure_count,
        }


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities
) -> bool:
    """Set up binary sensor entities for a config entry."""
    gateway_url = entry.data.get("gateway_url", "http://localhost:8642")

    # Get the coordinator from hass.data (set up in __init__.py)
    entry_data = hass.data[DOMAIN].get(entry.entry_id, {})
    coordinator = entry_data.get("coordinator")

    if coordinator is None:
        _LOGGER.warning("No coordinator found for binary sensor setup")
        return False

    online_sensor = HermesOnlineBinarySensor(
        hass, entry, coordinator, gateway_url
    )
    quality_sensor = HermesConnectionQualitySensor(
        hass, entry, coordinator, gateway_url
    )
    async_add_entities([online_sensor, quality_sensor])
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload binary sensor entities."""
    return True
