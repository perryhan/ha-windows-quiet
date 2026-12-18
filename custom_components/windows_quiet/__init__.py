"""The Windows Quiet Mode integration."""
from __future__ import annotations

import logging
from urllib.parse import urlencode

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    CONF_HOST,
    CONF_PORT,
    CONF_SCAN_INTERVAL,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)
from .coordinator import QuietBridge, QuietBridgeError, QuietCoordinator
from .frontend import async_register_frontend

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.SWITCH, Platform.SENSOR, Platform.NUMBER]

QuietConfigEntry = ConfigEntry[QuietCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: QuietConfigEntry) -> bool:
    """Set up a Windows quiet bridge from a config entry."""
    host: str = entry.data[CONF_HOST]
    port: int = int(entry.data.get(CONF_PORT, DEFAULT_PORT))
    scan_interval: int = int(
        entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
    )

    bridge = QuietBridge(async_get_clientsession(hass), host, port)
    coordinator = QuietCoordinator(hass, entry, bridge, scan_interval)
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    await async_register_frontend(hass)
    await _async_pair_popup(hass, coordinator)
    return True


async def _async_pair_popup(
    hass: HomeAssistant, coordinator: QuietCoordinator
) -> None:
    """Teach the Windows bridge which HA settings page its popup should open.

    Pairing is deliberately best-effort: an older bridge without /quiet/pair
    must not prevent the main quiet switch from working. Local overrides in
    quiet-popup.json remain supported by the popup script.
    """
    try:
        from homeassistant.helpers import entity_registry as er
        from homeassistant.helpers.network import get_url

        bridge = coordinator.bridge
        entity_id = er.async_get(hass).async_get_entity_id(
            "switch", DOMAIN, f"{bridge.endpoint_key}_quiet"
        )
        if not entity_id:
            _LOGGER.debug("Popup pairing skipped: quiet switch entity not registered yet")
            return
        base_url = get_url(hass).rstrip("/")
        settings_url = (
            f"{base_url}/config/entities?"
            + urlencode(
                {"more-info-entity-id": entity_id, "more-info-view": "settings"}
            )
        )
        await bridge.async_set_pairing(settings_url)
        _LOGGER.debug("Paired popup settings link for %s", entity_id)
    except Exception as err:  # optional feature; never block the quiet switch
        _LOGGER.debug("Popup pairing skipped for %s: %s", coordinator.bridge.endpoint_key, err)


async def async_unload_entry(hass: HomeAssistant, entry: QuietConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the entry when its options change."""
    await hass.config_entries.async_reload(entry.entry_id)
