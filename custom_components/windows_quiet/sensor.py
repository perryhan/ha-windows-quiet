"""Read-only diagnostic sensors for the Windows Quiet Mode integration."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import QuietConfigEntry
from .coordinator import QuietCoordinator
from .entity import QuietEntity


@dataclass(frozen=True, kw_only=True)
class QuietSensorEntityDescription(SensorEntityDescription):
    """Describe one metric reported by the bridge."""

    metric_key: str


SENSORS: tuple[QuietSensorEntityDescription, ...] = (
    QuietSensorEntityDescription(
        key="cpu_usage",
        translation_key="cpu_usage",
        metric_key="cpu_percent",
        icon="mdi:cpu-64-bit",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
    ),
    QuietSensorEntityDescription(
        key="memory_usage",
        translation_key="memory_usage",
        metric_key="memory_percent",
        icon="mdi:memory",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
    ),
    QuietSensorEntityDescription(
        key="volume",
        translation_key="volume",
        metric_key="volume_percent",
        icon="mdi:volume-high",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
    ),
    QuietSensorEntityDescription(
        key="fan_speed",
        translation_key="fan_speed",
        metric_key="fan_rpm",
        icon="mdi:fan",
        native_unit_of_measurement="RPM",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: QuietConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the metric sensors for one bridge."""
    coordinator = entry.runtime_data
    async_add_entities(QuietSensor(coordinator, description) for description in SENSORS)


class QuietSensor(QuietEntity, SensorEntity):
    """A read-only metric reported by the quiet bridge."""

    entity_description: QuietSensorEntityDescription

    def __init__(
        self,
        coordinator: QuietCoordinator,
        description: QuietSensorEntityDescription,
    ) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.bridge.endpoint_key}_{description.key}"

    def _metric(self) -> Any:
        data = self.coordinator.data
        metrics = data.metrics if data else None
        if not metrics:
            return None
        return metrics.get(self.entity_description.metric_key)

    @property
    def available(self) -> bool:
        """Return False when the bridge did not report this metric.

        The fan sensor stays unavailable on machines where Windows does not
        expose a fan RPM to a regular (non-admin) process.
        """
        if not super().available:
            return False
        data = self.coordinator.data
        if not data or not data.metrics:
            return False
        if self.entity_description.metric_key == "fan_rpm":
            return self.native_value is not None
        return True

    @property
    def native_value(self) -> float | None:
        """Return the numeric metric value."""
        value = self._metric()
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return float(value)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose a few companion values that describe the reading."""
        attrs: dict[str, Any] = {}
        key = self.entity_description.metric_key
        if key == "volume_percent":
            muted = self._metric_by_key("audio_muted")
            if muted is not None:
                attrs["muted"] = bool(muted)
        elif key == "memory_percent":
            for name in ("memory_total_mb", "memory_used_mb"):
                value = self._metric_by_key(name)
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    attrs[name] = float(value)
        elif key == "fan_rpm":
            attrs["available"] = self.native_value is not None
        return attrs

    def _metric_by_key(self, name: str) -> Any:
        data = self.coordinator.data
        metrics = data.metrics if data else None
        if not metrics:
            return None
        return metrics.get(name)
