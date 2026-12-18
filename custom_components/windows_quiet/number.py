"""Number entity for the return-reminder away threshold."""
from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import QuietConfigEntry
from .const import MAX_GUARD_IDLE_SECONDS, MIN_GUARD_IDLE_SECONDS
from .coordinator import QuietBridgeError, QuietCoordinator
from .entity import QuietEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: QuietConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the return-reminder away threshold."""
    async_add_entities([QuietIdleNumber(entry.runtime_data)])


class QuietIdleNumber(QuietEntity, NumberEntity):
    """How long the user must be away before a return can trigger a reminder."""

    _attr_translation_key = "guard_idle_seconds"
    _attr_icon = "mdi:timer-sand"
    _attr_mode = NumberMode.BOX
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS
    _attr_native_min_value = MIN_GUARD_IDLE_SECONDS
    _attr_native_max_value = MAX_GUARD_IDLE_SECONDS
    _attr_native_step = 1

    def __init__(self, coordinator: QuietCoordinator) -> None:
        """Initialise the idle threshold entity."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.bridge.endpoint_key}_guard_idle_seconds"

    def _metrics(self) -> dict:
        data = self.coordinator.data
        if not data or not data.metrics:
            return {}
        return data.metrics

    @property
    def available(self) -> bool:
        """Return False when the connected bridge has no activity guard."""
        return super().available and self._metrics().get("activity_guard_idle_seconds") is not None

    @property
    def native_value(self) -> float | None:
        """Return the current idle threshold in seconds."""
        value = self._metrics().get("activity_guard_idle_seconds")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return float(value)

    @property
    def extra_state_attributes(self) -> dict:
        """Expose whether the guard process is alive and the user is active."""
        metrics = self._metrics()
        attrs = {}
        for key in ("activity_guard_alive", "activity_guard_active", "user_idle_seconds"):
            value = metrics.get(key)
            if value is not None:
                attrs[key] = value
        return attrs

    async def async_set_native_value(self, value: float) -> None:
        """Persist a new away threshold on the bridge."""
        seconds = int(round(value))
        if not MIN_GUARD_IDLE_SECONDS <= seconds <= MAX_GUARD_IDLE_SECONDS:
            raise HomeAssistantError(
                f"离开判定时间必须在 {MIN_GUARD_IDLE_SECONDS}–{MAX_GUARD_IDLE_SECONDS} 秒之间"
            )
        try:
            await self.coordinator.bridge.async_set_guard(idle_seconds=seconds)
        except QuietBridgeError as err:
            raise HomeAssistantError(f"Windows quiet return reminder: {err}") from err
        await self.coordinator.async_request_refresh()
