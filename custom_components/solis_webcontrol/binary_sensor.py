"""Whether the inverter reports in, and the contract's ack/nak verdict."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SolisConfigEntry, parse
from .coordinator import SolisCoordinator
from .entity import BATTERY, LOGGER, SolisEntity
from .sensor import is_stale


async def async_setup_entry(
    hass: HomeAssistant, entry: SolisConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    async_add_entities([OnlineSensor(coordinator), FollowingSensor(coordinator), DispatchSensor(coordinator),
                        LoggerOnlineSensor(coordinator), BatteryAlarmSensor(coordinator)])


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


class DispatchSensor(SolisEntity, BinarySensorEntity):
    """On while the inverter takes part in SolisCloud Dispatch: Solis's own
    scheduling writes the battery's settings then, and fights any other
    controller (EMS included)."""

    def __init__(self, coordinator: SolisCoordinator) -> None:
        super().__init__(coordinator, "binary_sensor", "dispatch")

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.data.telemetry.dispatch

    @property
    def extra_state_attributes(self) -> dict:
        t = self.coordinator.data.telemetry
        return {"strategy": t.strategy, "available": list(t.strategies)}


class LoggerOnlineSensor(SolisEntity, BinarySensorEntity):
    """The data logger's own link to the portal, as the portal sees it."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: SolisCoordinator) -> None:
        super().__init__(coordinator, "binary_sensor", "logger_online", LOGGER)

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.data.telemetry.logger_online


class BatteryAlarmSensor(SolisEntity, BinarySensorEntity):
    """On while the battery reports an alarm or a failure code; the codes
    are in the attributes, as the portal gives them."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: SolisCoordinator) -> None:
        super().__init__(coordinator, "binary_sensor", "battery_alarm", BATTERY)

    @property
    def is_on(self) -> bool | None:
        return bool(self.coordinator.data.telemetry.battery_alarm_codes)

    @property
    def extra_state_attributes(self) -> dict:
        return {"codes": list(self.coordinator.data.telemetry.battery_alarm_codes)}
