"""Vehicle position."""

from __future__ import annotations

from typing import Any

from homeassistant.components.device_tracker import TrackerEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import VodafoneConfigEntry
from .entity import VodafoneEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VodafoneConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up."""
    coordinator = entry.runtime_data
    async_add_entities(
        VodafoneTracker(coordinator, contract_id, "location")
        for contract_id in coordinator.data
    )


class VodafoneTracker(VodafoneEntity, TrackerEntity):
    """Where the vehicle was last seen."""

    _attr_name = None

    @property
    def latitude(self) -> float | None:
        """Latitude."""
        return self.vehicle.position.latitude if self.vehicle.position else None

    @property
    def longitude(self) -> float | None:
        """Longitude."""
        return self.vehicle.position.longitude if self.vehicle.position else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Details of the fix."""
        position = self.vehicle.position
        if position is None:
            return {}
        return {
            "speed": position.speed,
            "direction": position.direction,
            "position_time": position.time,
        }
