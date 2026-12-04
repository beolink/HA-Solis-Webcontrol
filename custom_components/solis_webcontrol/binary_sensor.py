"""Whether the inverter reports in, and the contract's ack/nak verdict."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SolisConfigEntry, parse
from .coordinator import SolisCoordinator
from .entity import SolisEntity
from .sensor import is_stale


async def async_setup_entry(
    hass: HomeAssistant, entry: SolisConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    async_add_entities([OnlineSensor(coordinator), FollowingSensor(coordinator)])


class OnlineSensor(SolisEntity, BinarySensorEntity):
    """On while the portal says the inverter is online and its sample is fresh."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: SolisCoordinator) -> None:
        super().__init__(coordinator, "binary_sensor", "online")

    @property
    def is_on(self) -> bool | None:
        t = self.coordinator.data.telemetry
        if t.state is None:
            return None
        return t.state != 2 and not is_stale(t)

    @property
    def extra_state_attributes(self) -> dict:
        t = self.coordinator.data.telemetry
        return {"portal_state": parse.STATE_NAMES.get(t.state, t.state),
                "measured_at": t.measured_at.isoformat() if t.measured_at else None}


class FollowingSensor(SolisEntity, BinarySensorEntity):
    """On while the portal took the latest command, off when it refused it,
    unknown until the first write."""

    def __init__(self, coordinator: SolisCoordinator) -> None:
        super().__init__(coordinator, "binary_sensor", "following")

    @property
    def available(self) -> bool:
        return True

    @property
    def is_on(self) -> bool | None:
        return {"ack": True, "nak": False}.get(self.coordinator.control.result)

    @property
    def extra_state_attributes(self) -> dict:
        control = self.coordinator.control
        return {"last_nak": control.reason if control.result == "nak" else None}
