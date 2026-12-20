"""The Windows Quiet Mode integration."""
from __future__ import annotations

import logging
from functools import partial
from urllib.parse import urlencode

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_change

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
)
from .coordinator import QuietBridge, QuietBridgeError, QuietCoordinator
from .frontend import async_register_frontend
from .schedule import normalize_schedule, parse_clock, quiet_start_status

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
    _async_register_schedule(hass, entry, coordinator)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    await async_register_frontend(hass)
    await _async_pair_popup(hass, coordinator)
    return True


def _async_register_schedule(
    hass: HomeAssistant, entry: QuietConfigEntry, coordinator: QuietCoordinator
) -> None:
    """Register the two daily boundaries of the built-in quiet schedule."""
    options = entry.options
    if not options.get(CONF_SCHEDULE_ENABLED, DEFAULT_SCHEDULE_ENABLED):
        return
    try:
        start_raw, end_raw = normalize_schedule(
            options.get(CONF_SCHEDULE_START, DEFAULT_SCHEDULE_START),
            options.get(CONF_SCHEDULE_END, DEFAULT_SCHEDULE_END),
        )
        start = parse_clock(start_raw)
        end = parse_clock(end_raw)
    except ValueError as err:
        _LOGGER.warning("Quiet schedule ignored for %s: %s", coordinator.bridge.endpoint_key, err)
        return

    async def _async_apply_scheduled(_now=None, *, enable: bool) -> None:
        if enable:
            try:
                metrics = await coordinator.bridge.async_get_metrics()
            except QuietBridgeError as err:
                _LOGGER.warning(
                    "Scheduled quiet on skipped for %s: cannot verify activity: %s",
                    coordinator.bridge.endpoint_key,
                    err,
                )
                return
            activity = quiet_start_status(metrics)
            if activity != "idle":
                _LOGGER.info(
                    "Scheduled quiet on skipped for %s: activity=%s "
                    "(guard_alive=%r, idle=%r, threshold=%r)",
                    coordinator.bridge.endpoint_key,
                    activity,
                    metrics.get("activity_guard_alive"),
                    metrics.get("user_idle_seconds"),
                    metrics.get("activity_guard_idle_seconds"),
                )
                already_active = (
                    metrics.get("quiet_requested") is True
                    or metrics.get("quiet_applied") is True
                )
                if (
                    activity == "active"
                    and not already_active
                    and metrics.get("activity_guard_enabled") is True
                ):
                    try:
                        await coordinator.bridge.async_notify_busy()
                    except QuietBridgeError as err:
                        # Optional desktop reminder; never turn a skipped start
                        # into a quiet command or a failed scheduled callback.
                        _LOGGER.warning(
                            "In-use reminder not shown for %s: %s",
                            coordinator.bridge.endpoint_key,
                            err,
                        )
                return
        try:
            await coordinator.bridge.async_set_quiet(enable)
        except QuietBridgeError as err:
            _LOGGER.warning(
                "Scheduled quiet %s failed for %s: %s",
                "on" if enable else "off",
                coordinator.bridge.endpoint_key,
                err,
            )
            return
        _LOGGER.info(
            "Scheduled quiet %s at %s for %s",
            "on" if enable else "off",
            _now,
            coordinator.bridge.endpoint_key,
        )
        await coordinator.async_request_refresh()

    for boundary, enable, label in ((start, True, "start"), (end, False, "end")):
        unsub = async_track_time_change(
            hass,
            partial(_async_apply_scheduled, enable=enable),
            hour=boundary.hour,
            minute=boundary.minute,
            second=boundary.second,
        )
        entry.async_on_unload(unsub)
        _LOGGER.debug(
            "Registered quiet schedule %s at %s for %s",
            label,
            boundary.strftime("%H:%M:%S"),
            coordinator.bridge.endpoint_key,
        )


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
