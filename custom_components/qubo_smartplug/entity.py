"""Shared plug identity and availability."""

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .hub import Plug


class PlugEntity(CoordinatorEntity[Plug]):
    _attr_has_entity_name = True

    def __init__(self, plug: Plug, key: str) -> None:
        super().__init__(plug)
        device = plug.device
        self._attr_unique_id = f"{device.device_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device.device_id)},
            manufacturer="Qubo",
            model=device.model,
            name=device.name,
        )

    @property
    def available(self) -> bool:
        return super().available and bool(self.coordinator.data.get("online"))
