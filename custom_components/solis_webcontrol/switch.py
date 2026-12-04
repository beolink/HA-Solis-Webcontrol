"""The control switch: the EMS contract's gate. Off (the default), nothing is
built or sent to the inverter; turning it off clears the driver's slot."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import SolisConfigEntry
from .coordinator import SolisCoordinator
from .entity import SolisEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: SolisConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    async_add_entities([ControlSwitch(coordinator)])


class ControlSwitch(SolisEntity, SwitchEntity, RestoreEntity):
    """Restored as it was, but nothing is written on a restart: the next
    setpoint write (EMS's or the owner's) starts control again."""

    def __init__(self, coordinator: SolisCoordinator) -> None:
        super().__init__(coordinator, "switch", "control_enabled")

    @property
    def available(self) -> bool:
        return True

    @property
    def is_on(self) -> bool:
        return self.coordinator.control.enabled

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state == "on":
            self.coordinator.control.restore_on()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_enabled(False)
