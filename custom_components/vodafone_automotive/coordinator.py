"""Polling of the Vodafone Automotive cloud."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
import logging
from time import monotonic
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    Alert,
    Contract,
    DeviceStatus,
    Position,
    Trip,
    VodafoneAuthError,
    VodafoneAutomotiveClient,
    VodafoneError,
)
from .const import CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL, DOMAIN

_LOGGER = logging.getLogger(__name__)

SLOW_INTERVAL = 3600  # seconds between refreshes of contracts and trips
ENGINE_TRIP_INTERVAL = 600  # trips are read this often while the engine looks on
# The server keeps the last report of the car; it is not a live state. Without
# a newer trip to settle it, a running engine is believed for this long.
ENGINE_REPORT_VALID = timedelta(hours=2)
TRIP_MARGIN = timedelta(minutes=2)

type VodafoneConfigEntry = ConfigEntry[VodafoneCoordinator]


@dataclass(slots=True)
class Vehicle:
    """Everything known about one vehicle."""

    contract: Contract
    status: DeviceStatus = field(default_factory=DeviceStatus)
    position: Position | None = None
    alerts: list[Alert] | None = None  # None until read successfully
    last_trip: Trip | None = None
    # For diagnostics: every position read, and when each property changed.
    positions: list[Position] = field(default_factory=list)
    property_dates: dict[str, Any] = field(default_factory=dict)

    @property
    def engine_reported_at(self) -> datetime | None:
        """When the car last reported its engine state."""
        return self.status.engine_time or self.status.updated

    @property
    def engine_on(self) -> bool | None:
        """Engine running, as far as an old report can tell.

        The car reports now and then, and not always when it is switched off.
        A trip that ended after the report proves the engine is off; a report
        that is simply old proves nothing.
        """
        if not self.status.engine_on:
            return self.status.engine_on
        reported = self.engine_reported_at
        if reported is None:
            return True
        trip = self.last_trip
        if trip and trip.stop and trip.stop >= reported - TRIP_MARGIN:
            return False
        if dt_util.utcnow() - reported > ENGINE_REPORT_VALID:
            return None
        return True

    @property
    def under_theft(self) -> bool:
        """Theft procedure in progress."""
        if self.status.under_theft is not None:
            return self.status.under_theft
        return self.contract.under_theft


class VodafoneCoordinator(DataUpdateCoordinator[dict[str, Vehicle]]):
    """Fetches all vehicles of an account."""

    config_entry: VodafoneConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: VodafoneConfigEntry,
        client: VodafoneAutomotiveClient,
    ) -> None:
        """Initialise."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(
                minutes=entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
            ),
        )
        self.client = client
        self.platforms: list[Platform] = []
        self._contracts: list[Contract] = []
        self._contracts_at: float | None = None
        self._trips_at: dict[str, float] = {}

    async def _async_update_data(self) -> dict[str, Vehicle]:
        try:
            if (
                self._contracts_at is None
                or monotonic() - self._contracts_at > SLOW_INTERVAL
            ):
                self._contracts = await self.client.contracts()
                self._contracts_at = monotonic()
            return {c.id: await self._vehicle(c) for c in self._contracts}
        except VodafoneAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except VodafoneError as err:
            raise UpdateFailed(str(err)) from err

    async def _vehicle(self, contract: Contract) -> Vehicle:
        previous = (self.data or {}).get(contract.id)
        vehicle = Vehicle(contract)
        if previous:
            vehicle.alerts = previous.alerts
            vehicle.last_trip = previous.last_trip

        try:
            vehicle.status = await self.client.status(contract)
        except VodafoneError as err:
            # During a theft procedure the server withholds the details. That
            # must not make the theft sensor itself unavailable.
            if getattr(err, "code", None) != "error.theft.in.progress":
                raise
            vehicle.status.under_theft = True
            return vehicle

        # The remainder depends on the subscription, so it may fail on its own.
        try:
            (
                vehicle.positions,
                vehicle.property_dates,
            ) = await self.client.positions(contract)
        except VodafoneAuthError:
            raise
        except VodafoneError as err:
            _LOGGER.debug("No separate position: %s", err)
        if vehicle.status.position:
            vehicle.positions = [*vehicle.positions, vehicle.status.position]
        vehicle.position = newest(*vehicle.positions)

        try:
            vehicle.alerts = await self.client.alerts(contract)
        except VodafoneAuthError:
            raise
        except VodafoneError as err:
            _LOGGER.debug("No events: %s", err)

        if contract.allows("MOB_TRIP_REPORT") and self._trips_due(vehicle, previous):
            try:
                trips = await self.client.trips(contract)
            except VodafoneAuthError:
                raise
            except VodafoneError as err:
                _LOGGER.debug("No trips: %s", err)
            else:
                vehicle.last_trip = max(
                    (t for t in trips if t.stop), key=lambda t: t.stop, default=None
                )
            self._trips_at[contract.id] = monotonic()
        return vehicle

    def _trips_due(self, vehicle: Vehicle, previous: Vehicle | None) -> bool:
        """Hourly, more often while driving, and when the engine goes off.

        A finished trip is what tells that a reported running engine is off.
        """
        last = self._trips_at.get(vehicle.contract.id)
        interval = ENGINE_TRIP_INTERVAL if vehicle.status.engine_on else SLOW_INTERVAL
        if last is None or monotonic() - last > interval:
            return True
        return bool(
            previous and previous.status.engine_on and not vehicle.status.engine_on
        )

    async def async_finish_command(self, command_id: str | None) -> None:
        """Wait for the car in the background, then read the new state."""
        try:
            if command_id:
                await self.client.wait_for_command(command_id)
        except VodafoneError as err:
            _LOGGER.warning("The car did not confirm the command: %s", err)
        await self.async_refresh()


def newest(*positions: Position | None) -> Position | None:
    """The fix with the latest time; without a time it counts as oldest.

    On a tie the first one given wins.
    """
    oldest = datetime.min.replace(tzinfo=UTC)
    return max(
        (p for p in positions if p is not None),
        key=lambda p: p.time or oldest,
        default=None,
    )


def command_error(err: VodafoneError) -> HomeAssistantError:
    """Make a failed command readable."""
    key = {"gsm_off": "car_offline", "quota_exceeded": "quota_exceeded"}.get(
        getattr(err, "code", ""), "command_failed"
    )
    return HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key=key,
        translation_placeholders={"error": str(err)},
    )
