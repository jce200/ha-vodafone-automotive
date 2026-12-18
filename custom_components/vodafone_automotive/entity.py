"""Shared entity code."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import Vehicle, VodafoneCoordinator


class VodafoneEntity(CoordinatorEntity[VodafoneCoordinator]):
    """An entity belonging to one vehicle."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: VodafoneCoordinator, contract_id: str, key: str
    ) -> None:
        """Initialise."""
        super().__init__(coordinator)
        self._contract_id = contract_id
        self._attr_unique_id = f"{contract_id}_{key}"
        self._attr_translation_key = key
        contract = coordinator.data[contract_id].contract
        name = " ".join(part for part in (contract.maker, contract.model) if part)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, contract_id)},
            manufacturer=contract.maker or "Vodafone Automotive",
            model=contract.model,
            name=name or "Connected vehicle",
        )

    @property
    def vehicle(self) -> Vehicle:
        """Current data."""
        return self.coordinator.data[self._contract_id]

    @property
    def available(self) -> bool:
        """The vehicle can disappear when a contract ends."""
        return super().available and self._contract_id in self.coordinator.data
