"""Qubo outlet switch."""

from typing import Any

from homeassistant.components.switch import SwitchDeviceClass, SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import PlugEntity
from .hub import QuboEntry

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant, entry: QuboEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities(Outlet(plug, "switch") for plug in entry.runtime_data.plugs.values())


class Outlet(PlugEntity, SwitchEntity):
    _attr_name = None
    _attr_device_class = SwitchDeviceClass.OUTLET

    @property
    def is_on(self) -> bool | None:
        power = self.coordinator.data.get("on")
        return power if isinstance(power, bool) else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.set_power(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.set_power(False)
