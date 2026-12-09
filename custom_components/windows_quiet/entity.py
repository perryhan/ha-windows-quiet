"""Shared entity base for the Windows Quiet Mode integration."""
from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER, MODEL, STATUS_PATH
from .coordinator import QuietCoordinator


class QuietEntity(CoordinatorEntity[QuietCoordinator]):
    """Base entity that owns the device entry for one bridge."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: QuietCoordinator) -> None:
        """Initialise the entity and its device information."""
        super().__init__(coordinator)
        bridge = coordinator.bridge
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, bridge.endpoint_key)},
            name=f"Windows Quiet ({bridge.host})",
            manufacturer=MANUFACTURER,
            model=MODEL,
            configuration_url=f"{bridge.base_url}{STATUS_PATH}",
        )
