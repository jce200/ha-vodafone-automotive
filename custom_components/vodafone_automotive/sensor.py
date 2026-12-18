"""Sensors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    EntityCategory,
    UnitOfElectricPotential,
    UnitOfLength,
    UnitOfSpeed,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import ALERT_OPTIONS, alert_type
from .coordinator import Vehicle, VodafoneConfigEntry
from .entity import VodafoneEntity

PARALLEL_UPDATES = 0

PROTECTION_STATES = ["set", "unset", "arming", "disarming"]


@dataclass(frozen=True, kw_only=True)
class VodafoneSensorDescription(SensorEntityDescription):
    """Describes a sensor."""

    value_fn: Callable[[Vehicle], str | float | datetime | None]
    needs_trips: bool = False


def _protection(vehicle: Vehicle) -> str | None:
    state = vehicle.status.protection
    return state if state in PROTECTION_STATES else None


SENSORS = (
    VodafoneSensorDescription(
        key="protection",
        device_class=SensorDeviceClass.ENUM,
        options=PROTECTION_STATES,
        value_fn=_protection,
    ),
    VodafoneSensorDescription(
        key="vehicle_battery",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=2,
        value_fn=lambda v: v.status.vehicle_battery,
    ),
    VodafoneSensorDescription(
        key="backup_battery",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=2,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda v: v.status.backup_battery,
    ),
    VodafoneSensorDescription(
        # The app receives this value but never shows it, so its unit is unknown.
        key="mileage_raw",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda v: v.status.mileage,
    ),
    VodafoneSensorDescription(
        key="gsm_signal",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda v: v.status.gsm_signal,
    ),
    VodafoneSensorDescription(
        key="last_contact",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda v: v.status.updated,
    ),
    VodafoneSensorDescription(
        key="position_time",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda v: v.position.time if v.position else None,
    ),
    VodafoneSensorDescription(
        key="last_alert",
        device_class=SensorDeviceClass.ENUM,
        options=ALERT_OPTIONS,
        value_fn=lambda v: alert_type(v.alerts[0].reason) if v.alerts else None,
    ),
    VodafoneSensorDescription(
        key="last_trip_end",
        device_class=SensorDeviceClass.TIMESTAMP,
        needs_trips=True,
        value_fn=lambda v: v.last_trip.stop if v.last_trip else None,
    ),
    VodafoneSensorDescription(
        key="last_trip_distance",
        device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        needs_trips=True,
        value_fn=lambda v: v.last_trip.distance_km if v.last_trip else None,
    ),
    VodafoneSensorDescription(
        key="last_trip_duration",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_unit_of_measurement=UnitOfTime.MINUTES,
        suggested_display_precision=0,
        needs_trips=True,
        value_fn=lambda v: v.last_trip.duration_s if v.last_trip else None,
    ),
    VodafoneSensorDescription(
        key="last_trip_top_speed",
        device_class=SensorDeviceClass.SPEED,
        native_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR,
        entity_registry_enabled_default=False,
        needs_trips=True,
        value_fn=lambda v: v.last_trip.top_speed if v.last_trip else None,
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
        VodafoneSensor(coordinator, contract_id, description)
        for contract_id, vehicle in coordinator.data.items()
        for description in SENSORS
        if not description.needs_trips or vehicle.contract.allows("MOB_TRIP_REPORT")
    )


class VodafoneSensor(VodafoneEntity, SensorEntity):
    """A sensor."""

    entity_description: VodafoneSensorDescription

    def __init__(self, coordinator, contract_id, description) -> None:
        """Initialise."""
        super().__init__(coordinator, contract_id, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> str | float | datetime | None:
        """Current value."""
        return self.entity_description.value_fn(self.vehicle)
