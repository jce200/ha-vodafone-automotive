"""Binary sensors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import Vehicle, VodafoneConfigEntry
from .entity import VodafoneEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class VodafoneBinaryDescription(BinarySensorEntityDescription):
    """Describes a binary sensor."""

    value_fn: Callable[[Vehicle], bool | None]
    attributes_fn: Callable[[Vehicle], dict[str, Any]] | None = None


BINARY_SENSORS = (
    VodafoneBinaryDescription(
        key="engine",
        device_class=BinarySensorDeviceClass.RUNNING,
        value_fn=lambda v: v.engine_on,
        attributes_fn=lambda v: {
            "reported": {True: "on", False: "off"}.get(v.status.engine_on),
            "reported_at": v.engine_reported_at,
        },
    ),
    VodafoneBinaryDescription(
        key="theft",
        device_class=BinarySensorDeviceClass.SAFETY,
        value_fn=lambda v: v.under_theft,
    ),
    VodafoneBinaryDescription(
        key="engine_lock",
        value_fn=lambda v: v.status.engine_locked,
    ),
    VodafoneBinaryDescription(
        key="garage_mode",
        value_fn=lambda v: v.status.mode_active("garage"),
    ),
    VodafoneBinaryDescription(
        key="transport_mode",
        value_fn=lambda v: v.status.mode_active("transport"),
    ),
    VodafoneBinaryDescription(
        key="protection_off",
        value_fn=lambda v: v.status.mode_active("unprotected"),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VodafoneConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up."""
    coordinator = entry.runtime_data
    async_add_entities(
        VodafoneBinarySensor(coordinator, contract_id, description)
        for contract_id in coordinator.data
        for description in BINARY_SENSORS
    )


class VodafoneBinarySensor(VodafoneEntity, BinarySensorEntity):
    """A binary sensor."""

    entity_description: VodafoneBinaryDescription

    def __init__(self, coordinator, contract_id, description) -> None:
        """Initialise."""
        super().__init__(coordinator, contract_id, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """Current state."""
        return self.entity_description.value_fn(self.vehicle)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """What the car reported and when."""
        if self.entity_description.attributes_fn is None:
            return None
        return self.entity_description.attributes_fn(self.vehicle)
