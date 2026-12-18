"""Alerts from the tracking device as Home Assistant events."""

from __future__ import annotations

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import ALERT_OPTIONS, alert_type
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
        VodafoneAlert(coordinator, contract_id) for contract_id in coordinator.data
    )


class VodafoneAlert(VodafoneEntity, EventEntity):
    """Fires once for every new alert."""

    _attr_event_types = ALERT_OPTIONS

    def __init__(self, coordinator, contract_id) -> None:
        """Initialise; alerts that exist already are old news."""
        super().__init__(coordinator, contract_id, "alert")
        alerts = self.vehicle.alerts
        self._seen = None if alerts is None else {alert.id for alert in alerts}

    @callback
    def _handle_coordinator_update(self) -> None:
        alerts = self.vehicle.alerts if self.available else None
        if alerts is not None:
            if self._seen is not None:
                for alert in reversed(alerts):  # the server lists newest first
                    if alert.id in self._seen:
                        continue
                    self._trigger_event(
                        alert_type(alert.reason),
                        {
                            "code": alert.reason,
                            "time": alert.time,
                            "speed": alert.speed,
                            "latitude": alert.position and alert.position.latitude,
                            "longitude": alert.position and alert.position.longitude,
                        },
                    )
                    # Write every alert, or a burst would show only the last one.
                    self.async_write_ha_state()
            self._seen = {alert.id for alert in alerts} | (self._seen or set())
        super()._handle_coordinator_update()
