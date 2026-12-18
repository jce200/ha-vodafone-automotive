"""Vodafone Automotive (My Connected Vehicle) for Home Assistant."""

from __future__ import annotations

from aiohttp import CookieJar
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import VodafoneAutomotiveClient
from .const import CONF_ENABLE_CONTROLS
from .coordinator import VodafoneConfigEntry, VodafoneCoordinator

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.DEVICE_TRACKER,
    Platform.EVENT,
    Platform.SENSOR,
]
CONTROL_PLATFORMS = [Platform.BUTTON, Platform.SWITCH]


def create_client(
    hass: HomeAssistant, username: str, password: str
) -> VodafoneAutomotiveClient:
    """Create a client with its own cookies."""
    session = async_create_clientsession(hass, cookie_jar=CookieJar())
    return VodafoneAutomotiveClient(session, username, password)


async def async_setup_entry(hass: HomeAssistant, entry: VodafoneConfigEntry) -> bool:
    """Set up an account."""
    client = create_client(hass, entry.data[CONF_USERNAME], entry.data[CONF_PASSWORD])
    coordinator = VodafoneCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    # Remembered for unloading: by then the options may have changed.
    coordinator.platforms = list(PLATFORMS)
    if entry.options.get(CONF_ENABLE_CONTROLS, False):
        coordinator.platforms += CONTROL_PLATFORMS
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, coordinator.platforms)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: VodafoneConfigEntry) -> bool:
    """Unload an account."""
    return await hass.config_entries.async_unload_platforms(
        entry, entry.runtime_data.platforms
    )
