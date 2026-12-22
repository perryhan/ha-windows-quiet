"""Switch platform for the Windows Quiet Mode integration."""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import QuietConfigEntry
from .coordinator import QuietBridgeError, QuietCoordinator
from .entity import QuietEntity

_METRIC_ATTRIBUTES = (
    "cpu_percent",
    "cpu_cap_percent",
    "memory_percent",
    "memory_total_mb",
    "memory_used_mb",
    "volume_percent",
    "audio_muted",
    "fan_rpm",
    "fan_available",
)

_GUARD_ATTRIBUTES = (
    "quiet_requested",
    "quiet_applied",
    "user_idle_seconds",
    "activity_guard_enabled",
    "activity_guard_idle_seconds",
    "activity_guard_alive",
    "activity_guard_active",
    "activity_suspended",
    "suspended_reason",
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: QuietConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the quiet-mode switch and its activity guard switch."""
    coordinator = entry.runtime_data
    async_add_entities([QuietSwitch(coordinator), QuietGuardSwitch(coordinator)])


class QuietSwitch(QuietEntity, SwitchEntity):
    """Switch that turns the Windows quiet profile on or off."""

    _attr_translation_key = "quiet"
    _attr_icon = "mdi:fan"

    def __init__(self, coordinator: QuietCoordinator) -> None:
        """Initialise the switch."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.bridge.endpoint_key}_quiet"

    @property
    def is_on(self) -> bool:
        """Return True when quiet mode is active."""
        return bool(self.coordinator.data and self.coordinator.data.quiet)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose the raw bridge answer plus the latest metrics for the card."""
        data = self.coordinator.data
        attrs: dict[str, Any] = {
            "status_text": data.raw if data else "",
            "scheduled_on_pending": bool(self.coordinator.scheduled_on_pending),
        }
        metrics = data.metrics if data else None
        if metrics:
            for key in _METRIC_ATTRIBUTES:
                value = metrics.get(key)
                if value is not None:
                    attrs[key] = value
            for key in _GUARD_ATTRIBUTES:
                value = metrics.get(key)
                if value is not None:
                    attrs[key] = value
        return attrs

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable quiet mode."""
        await self._async_apply(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable quiet mode."""
        await self._async_apply(False)

    async def _async_apply(self, enable: bool) -> None:
        """Ask the bridge to switch, then refresh the state right away."""
        # Share the lock with the delayed schedule so a manual off cannot race
        # with a retry that has already read idle metrics.
        async with self.coordinator.schedule_lock:
            try:
                await self.coordinator.bridge.async_set_quiet(enable)
            except QuietBridgeError as err:
                raise HomeAssistantError(f"Windows quiet bridge: {err}") from err
            self.coordinator.cancel_scheduled_start()
            await self.coordinator.async_request_refresh()


class QuietGuardSwitch(QuietEntity, SwitchEntity):
    """Enable or disable the return-to-desk reminder."""

    _attr_translation_key = "activity_guard"
    _attr_icon = "mdi:account-clock"

    def __init__(self, coordinator: QuietCoordinator) -> None:
        """Initialise the guard switch."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.bridge.endpoint_key}_activity_guard"

    def _metrics(self) -> dict[str, Any]:
        data = self.coordinator.data
        if not data or not data.metrics:
            return {}
        return data.metrics

    @property
    def available(self) -> bool:
        """Return False when the connected bridge has no activity guard."""
        return super().available and self._metrics().get("activity_guard_enabled") is not None

    @property
    def is_on(self) -> bool:
        """Return True when the activity guard is enabled."""
        return self._metrics().get("activity_guard_enabled") is True

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose the guard heartbeat and the requested/applied quiet state."""
        metrics = self._metrics()
        attrs: dict[str, Any] = {}
        for key in _GUARD_ATTRIBUTES:
            value = metrics.get(key)
            if value is not None:
                attrs[key] = value
        return attrs

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable the activity guard."""
        await self._async_set_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable return reminders; quiet mode itself is unchanged."""
        await self._async_set_enabled(False)

    async def _async_set_enabled(self, enabled: bool) -> None:
        try:
            await self.coordinator.bridge.async_set_guard(enabled=enabled)
        except QuietBridgeError as err:
            raise HomeAssistantError(f"Windows quiet return reminder: {err}") from err
        await self.coordinator.async_request_refresh()
