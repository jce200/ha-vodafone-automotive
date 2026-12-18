"""Configuration from the user interface."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, UnitOfTime
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
import voluptuous as vol

from . import create_client
from .api import VodafoneAuthError, VodafoneConnectionError, VodafoneError
from .const import (
    CONF_ENABLE_CONTROLS,
    CONF_MODE_DURATION,
    CONF_SCAN_INTERVAL,
    DEFAULT_MODE_DURATION,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MIN_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)

PASSWORD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


def _minutes(minimum: int, maximum: int) -> vol.All:
    return vol.All(
        NumberSelector(
            NumberSelectorConfig(
                min=minimum,
                max=maximum,
                step=1,
                mode=NumberSelectorMode.BOX,
                unit_of_measurement=UnitOfTime.MINUTES,
            )
        ),
        vol.Coerce(int),
    )


class VodafoneConfigFlow(ConfigFlow, domain=DOMAIN):
    """Log in with the account of the app."""

    async def _check(self, username: str, password: str) -> str | None:
        """Return an error key, or None when the login works."""
        client = create_client(self.hass, username, password)
        try:
            await client.login()
            if not await client.contracts():
                return "no_vehicles"
        except VodafoneAuthError as err:
            _LOGGER.warning("Login refused: %s", err)
            return "invalid_auth"
        except VodafoneConnectionError as err:
            _LOGGER.warning("Cannot connect: %s", err)
            return "cannot_connect"
        except VodafoneError as err:
            _LOGGER.warning("Unexpected answer: %s", err)
            return "unknown"
        return None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """First step."""
        errors: dict[str, str] = {}
        if user_input is not None:
            username = user_input[CONF_USERNAME].strip()
            await self.async_set_unique_id(username.lower())
            self._abort_if_unique_id_configured()
            error = await self._check(username, user_input[CONF_PASSWORD])
            if error is None:
                return self.async_create_entry(
                    title="My Connected Vehicle",
                    data={
                        CONF_USERNAME: username,
                        CONF_PASSWORD: user_input[CONF_PASSWORD],
                    },
                )
            errors["base"] = error
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Required(CONF_USERNAME): TextSelector(),
                        vol.Required(CONF_PASSWORD): PASSWORD,
                    }
                ),
                {CONF_USERNAME: (user_input or {}).get(CONF_USERNAME)},
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """The login stopped working."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the new password."""
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            error = await self._check(
                entry.data[CONF_USERNAME], user_input[CONF_PASSWORD]
            )
            if error is None:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_PASSWORD: user_input[CONF_PASSWORD]}
                )
            errors["base"] = error
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): PASSWORD}),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Options."""
        return VodafoneOptionsFlow()


class VodafoneOptionsFlow(OptionsFlowWithReload):
    """Polling and controls."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the options."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        options = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_SCAN_INTERVAL,
                        default=options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                    ): _minutes(MIN_SCAN_INTERVAL, 1440),
                    vol.Required(
                        CONF_ENABLE_CONTROLS,
                        default=options.get(CONF_ENABLE_CONTROLS, False),
                    ): BooleanSelector(),
                    vol.Required(
                        CONF_MODE_DURATION,
                        default=options.get(CONF_MODE_DURATION, DEFAULT_MODE_DURATION),
                    ): _minutes(5, 10080),
                }
            ),
        )
