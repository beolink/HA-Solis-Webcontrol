"""Two switches. The control switch is the EMS contract's gate: off (the
default), nothing is built or sent to the inverter; turning it off clears the
driver's slot. "Solis AI controls the inverter" is Solis's own smart control,
switched through the portal; it has to be off before the control switch can
be turned on, as the two would write the battery's schedule in turn."""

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
    entities: list[SwitchEntity] = [ControlSwitch(coordinator)]
    t = coordinator.data.telemetry if coordinator.data else None
    if t is not None and t.strategy_running is not None:
        entities.append(SolisAISwitch(coordinator))
    async_add_entities(entities)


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


class SolisAISwitch(SolisEntity, SwitchEntity):
    """On while Solis AI (SolisCloud's smart control, also called Dispatch)
    plans and writes the battery's charging. Switched in the portal's own
    way; what it was set to is the portal's to say, so nothing is restored."""

    _attr_icon = "mdi:robot-outline"

    def __init__(self, coordinator: SolisCoordinator) -> None:
        super().__init__(coordinator, "switch", "solis_ai")

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.solis_ai_running

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        t = self.coordinator.data.telemetry if self.coordinator.data else None
        if t is None:
            return {}
        return {"strategy": t.strategy, "strategies": list(t.strategies),
                "switchable": t.strategy_switchable}

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_solis_ai(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_solis_ai(False)
