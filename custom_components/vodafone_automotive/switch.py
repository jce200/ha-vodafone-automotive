"""Garage and transport mode. Only with controls enabled."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import VodafoneError
from .const import CONF_MODE_DURATION, DEFAULT_MODE_DURATION
from .coordinator import VodafoneConfigEntry, command_error
from .entity import VodafoneEntity

PARALLEL_UPDATES = 1

PRIVILEGES = {"garage": "MOB_GARAGE_MODE", "transport": "MOB_TRANSPORT_MODE"}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VodafoneConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up."""
    coordinator = entry.runtime_data
    async_add_entities(
        ModeSwitch(coordinator, contract_id, mode)
        for contract_id, vehicle in coordinator.data.items()
        for mode, privilege in PRIVILEGES.items()
        if vehicle.contract.allows("MOB_SPECIAL_MODES", privilege)
    )


class ModeSwitch(VodafoneEntity, SwitchEntity):
    """Suspends alarms for a limited time; the server ends it by itself."""

    def __init__(self, coordinator, contract_id, mode) -> None:
        """Initialise."""
        super().__init__(coordinator, contract_id, f"{mode}_mode_switch")
        self._mode = mode
        self._requested: bool | None = None

    @property
    def is_on(self) -> bool:
        """Show the request until the car has answered."""
        if self._requested is not None:
            return self._requested
        return self.vehicle.status.mode_active(self._mode)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Switch on for the configured time."""
        await self._set(
            self.coordinator.config_entry.options.get(
                CONF_MODE_DURATION, DEFAULT_MODE_DURATION
            )
        )

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Switch off."""
        await self._set(None)

    async def _set(self, minutes: int | None) -> None:
        try:
            command = await self.coordinator.client.set_mode(
                self.vehicle.contract, self._mode, minutes
            )
        except VodafoneError as err:
            raise command_error(err) from err
        self._requested = minutes is not None
        self.async_write_ha_state()
        self.coordinator.config_entry.async_create_background_task(
            self.hass, self._finish(command), f"vodafone_automotive {self._mode}"
        )

    async def _finish(self, command: str | None) -> None:
        try:
            await self.coordinator.async_finish_command(command)
        finally:
            self._requested = None
            self.async_write_ha_state()
