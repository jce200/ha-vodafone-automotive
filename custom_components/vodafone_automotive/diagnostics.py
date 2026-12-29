"""Diagnostics without anything that identifies the owner or the vehicle."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import CONF_PICTURES
from .coordinator import VodafoneConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: VodafoneConfigEntry
) -> dict[str, Any]:
    """Return diagnostics."""
    coordinator = entry.runtime_data
    return {
        "options": {
            **entry.options,
            CONF_PICTURES: len(entry.options.get(CONF_PICTURES, {})),
        },
        "last_update_success": coordinator.last_update_success,
        "now": dt_util.utcnow(),
        "smi_account": coordinator.client.smi_account,
        "last_position_refused": coordinator.client.last_position_refused,
        "vehicles": [
            {
                "privileges": sorted(v.contract.privileges),
                "protection": v.status.protection,
                "engine_on": v.engine_on,
                "engine_reported": v.status.engine_on,
                "engine_reported_at": v.engine_reported_at,
                "status_reported": v.status.reported,
                "property_dates": v.property_dates,
                "positions": [
                    {"source": p.source, "time": p.time} for p in v.positions
                ],
                "last_trip_times": [v.last_trip.start, v.last_trip.stop]
                if v.last_trip
                else None,
                "vehicle_battery": v.status.vehicle_battery,
                "backup_battery": v.status.backup_battery,
                "mileage_raw": v.status.mileage,
                "gsm_signal": v.status.gsm_signal,
                "updated": v.status.updated,
                "has_position": v.position is not None,
                "position_source": v.position.source if v.position else None,
                "position_time": v.position.time if v.position else None,
                "alert_codes": None
                if v.alerts is None
                else [a.reason for a in v.alerts],
                "has_trip": v.last_trip is not None,
            }
            for v in coordinator.data.values()
        ],
    }
