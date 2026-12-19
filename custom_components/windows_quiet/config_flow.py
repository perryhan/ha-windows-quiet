"""Config and options flow for the Windows Quiet Mode integration."""
from __future__ import annotations

import logging

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers import selector

from .const import (
    CONF_HOST,
    CONF_PORT,
    CONF_SCAN_INTERVAL,
    CONF_SCHEDULE_ENABLED,
    CONF_SCHEDULE_START,
    CONF_SCHEDULE_END,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_SCHEDULE_ENABLED,
    DEFAULT_SCHEDULE_START,
    DEFAULT_SCHEDULE_END,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)
from .coordinator import QuietBridge, QuietBridgeError
from .schedule import normalize_schedule

_LOGGER = logging.getLogger(__name__)


class WindowsQuietConfigFlow(ConfigFlow, domain=DOMAIN):
    """Ask for the bridge address and verify it answers."""

    VERSION = 1

    async def async_step_user(self, user_input=None) -> ConfigFlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            port = int(user_input[CONF_PORT])
            await self.async_set_unique_id(f"{host}:{port}")
            self._abort_if_unique_id_configured()

            bridge = QuietBridge(async_get_clientsession(self.hass), host, port)
            try:
                await bridge.async_get_status()
            except QuietBridgeError as err:
                _LOGGER.debug("Connection test failed: %s", err)
                errors["base"] = "cannot_connect"
            else:
                return self.async_create_entry(
                    title=f"Windows Quiet ({host})",
                    data={CONF_HOST: host, CONF_PORT: port},
                )

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_HOST): str,
                    vol.Required(CONF_PORT, default=DEFAULT_PORT): vol.All(
                        vol.Coerce(int), vol.Range(min=1, max=65535)
                    ),
                }
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> WindowsQuietOptionsFlow:
        """Return the options flow."""
        return WindowsQuietOptionsFlow()


class WindowsQuietOptionsFlow(OptionsFlow):
    """Set polling and the built-in daily quiet schedule without YAML."""

    async def async_step_init(self, user_input=None) -> ConfigFlowResult:
        """Handle the options step."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                start, end = normalize_schedule(
                    user_input[CONF_SCHEDULE_START], user_input[CONF_SCHEDULE_END]
                )
            except (KeyError, TypeError, ValueError):
                errors["base"] = "invalid_schedule"
            else:
                data = dict(user_input)
                data[CONF_SCHEDULE_START] = start
                data[CONF_SCHEDULE_END] = end
                return self.async_create_entry(title="", data=data)

        options = self.config_entry.options
        current = options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        current_enabled = options.get(
            CONF_SCHEDULE_ENABLED, DEFAULT_SCHEDULE_ENABLED
        )
        current_start = options.get(CONF_SCHEDULE_START, DEFAULT_SCHEDULE_START)
        current_end = options.get(CONF_SCHEDULE_END, DEFAULT_SCHEDULE_END)
        return self.async_show_form(
            step_id="init",
            errors=errors,
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_SCAN_INTERVAL, default=current): vol.All(
                        vol.Coerce(int),
                        vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL),
                    ),
                    vol.Required(
                        CONF_SCHEDULE_ENABLED, default=current_enabled
                    ): bool,
                    vol.Required(
                        CONF_SCHEDULE_START, default=current_start
                    ): selector.TimeSelector(),
                    vol.Required(
                        CONF_SCHEDULE_END, default=current_end
                    ): selector.TimeSelector(),
                }
            ),
        )
