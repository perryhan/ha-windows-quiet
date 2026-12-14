"""Diagnostics support for the Windows Quiet Mode integration."""
from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data
    data = coordinator.data
    return {
        "entry": {"data": dict(entry.data), "options": dict(entry.options)},
        "bridge": {"base_url": coordinator.bridge.base_url},
        "state": {
            "quiet": data.quiet if data else None,
            "raw": data.raw if data else None,
            "metrics": data.metrics if data else None,
            "last_update_success": coordinator.last_update_success,
        },
    }
