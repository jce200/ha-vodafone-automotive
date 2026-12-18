"""Button that asks the car for its position. Only with controls enabled."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import VodafoneError
from .coordinator import VodafoneConfigEntry, command_error
from .entity import VodafoneEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VodafoneConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up."""
    coordinator = entry.runtime_data
    async_add_entities(
        LocateButton(coordinator, contract_id, "locate")
        for contract_id, vehicle in coordinator.data.items()
        if vehicle.contract.allows("MOB_FIND_MY_CAR_ACCESS", "MOB_CAR_LOCALIZATION")
    )


class LocateButton(VodafoneEntity, ButtonEntity):
    """Request a fresh GPS fix."""

    async def async_press(self) -> None:
        """Send the request; the answer is awaited in the background."""
        try:
            command = await self.coordinator.client.request_position(
                self.vehicle.contract
            )
        except VodafoneError as err:
            raise command_error(err) from err
        self.coordinator.config_entry.async_create_background_task(
            self.hass,
            self.coordinator.async_finish_command(command),
            "vodafone_automotive locate",
        )
