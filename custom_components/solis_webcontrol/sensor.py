"""Telemetry sensors under the names EMS Steward reads.

Signs are EMS's (parse.py): ``battery_power`` + while the battery discharges
(EMS's default "invert battery sign" expects that, as with Ferroamp),
``grid_power`` + for import. The power sensors go unavailable when the
portal's latest sample is older than STALE_AFTER_S.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from . import SolisConfigEntry, parse
from .const import STALE_AFTER_S
from .coordinator import SolisCoordinator
from .entity import SolisEntity


@dataclass(frozen=True, kw_only=True)
class SolisSensorDescription(SensorEntityDescription):
    value: Callable[[parse.Telemetry], Any]
    attributes: Callable[[parse.Telemetry], dict[str, Any] | None] = lambda _: None
    live: bool = False   # unavailable while the sample is stale


def _power(key: str, attr: str) -> SolisSensorDescription:
    return SolisSensorDescription(
        key=key, device_class=SensorDeviceClass.POWER, state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT, suggested_display_precision=0,
        value=lambda t: getattr(t, attr),
        attributes=lambda t: {"measured_at": t.measured_at.isoformat() if t.measured_at else None},
        live=True,
    )


def _kwh(key: str, attr: str) -> SolisSensorDescription:
    return SolisSensorDescription(
        key=key, device_class=SensorDeviceClass.ENERGY, state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR, suggested_display_precision=2,
        value=lambda t: getattr(t, attr),
    )


def _storage_mode_attributes(t: parse.Telemetry) -> dict[str, Any] | None:
    if t.storage_mode is None:
        return None
    return {"code": t.storage_mode, "bits": parse.storage_mode_bits(t.storage_mode),
            "grid_charging_allowed": bool(t.storage_mode >> 5 & 1)}


SENSORS: tuple[SolisSensorDescription, ...] = (
    SolisSensorDescription(
        key="soc", device_class=SensorDeviceClass.BATTERY, state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE, suggested_display_precision=0, value=lambda t: t.soc, live=True),
    _power("battery_power", "battery_power"),
    _power("grid_power", "grid_power"),
    _power("solar_power", "solar_power"),
    _power("consumption_power", "consumption_power"),
    _power("backup_load_power", "backup_load_power"),
    _power("inverter_ac_power", "inverter_ac_power"),
    SolisSensorDescription(
        key="battery_capacity", device_class=SensorDeviceClass.ENERGY_STORAGE,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR, value=lambda t: t.battery_capacity_kwh),
    SolisSensorDescription(
        key="max_charge_power", device_class=SensorDeviceClass.POWER, native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0, value=lambda t: t.max_charge_power,
        attributes=lambda t: {"current_limit_a": t.max_charge_current}),
    SolisSensorDescription(
        key="max_discharge_power", device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT, suggested_display_precision=0,
        value=lambda t: t.max_discharge_power, attributes=lambda t: {"current_limit_a": t.max_discharge_current}),
    SolisSensorDescription(
        key="battery_voltage", device_class=SensorDeviceClass.VOLTAGE, state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT, suggested_display_precision=1,
        value=lambda t: t.battery_voltage, entity_category=EntityCategory.DIAGNOSTIC),
    SolisSensorDescription(
        key="battery_current", device_class=SensorDeviceClass.CURRENT, state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE, suggested_display_precision=1,
        value=lambda t: t.battery_current, entity_category=EntityCategory.DIAGNOSTIC),
    SolisSensorDescription(
        key="battery_soh", state_class=SensorStateClass.MEASUREMENT, native_unit_of_measurement=PERCENTAGE,
        value=lambda t: t.soh, entity_category=EntityCategory.DIAGNOSTIC),
    SolisSensorDescription(
        key="battery_state", device_class=SensorDeviceClass.ENUM,
        options=list(parse.DIRECTION_NAMES.values()),
        value=lambda t: parse.DIRECTION_NAMES.get(t.battery_direction)),
    SolisSensorDescription(
        key="overdischarge_soc", native_unit_of_measurement=PERCENTAGE, value=lambda t: t.overdischarge_soc,
        entity_category=EntityCategory.DIAGNOSTIC),
    SolisSensorDescription(
        key="storage_mode", value=lambda t: parse.storage_mode_name(t.storage_mode),
        attributes=_storage_mode_attributes, entity_category=EntityCategory.DIAGNOSTIC),
    SolisSensorDescription(
        key="inverter_temperature", device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT, native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value=lambda t: t.temperature, entity_category=EntityCategory.DIAGNOSTIC),
    SolisSensorDescription(
        key="last_update", device_class=SensorDeviceClass.TIMESTAMP, value=lambda t: t.measured_at,
        entity_category=EntityCategory.DIAGNOSTIC),
    _kwh("solar_energy_today", "solar_today"),
    _kwh("grid_import_today", "grid_import_today"),
    _kwh("grid_export_today", "grid_export_today"),
    _kwh("battery_charge_today", "battery_charge_today"),
    _kwh("battery_discharge_today", "battery_discharge_today"),
    _kwh("consumption_today", "consumption_today"),
    _kwh("solar_energy_total", "solar_total"),
    _kwh("grid_import_total", "grid_import_total"),
    _kwh("grid_export_total", "grid_export_total"),
    _kwh("battery_charge_total", "battery_charge_total"),
    _kwh("battery_discharge_total", "battery_discharge_total"),
    _kwh("consumption_total", "consumption_total"),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: SolisConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    async_add_entities([SolisSensor(coordinator, d) for d in SENSORS] + [LastCommandSensor(coordinator)])


def is_stale(t: parse.Telemetry, now=None) -> bool:
    if t.measured_at is None:
        return True
    now = now or dt_util.utcnow()
    return (now - t.measured_at).total_seconds() > STALE_AFTER_S


class SolisSensor(SolisEntity, SensorEntity):
    entity_description: SolisSensorDescription

    def __init__(self, coordinator: SolisCoordinator, description: SolisSensorDescription) -> None:
        super().__init__(coordinator, "sensor", description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        if not super().available or self.coordinator.data is None:
            return False
        if self.entity_description.live and is_stale(self.coordinator.data.telemetry):
            return False
        return True

    @property
    def native_value(self) -> Any:
        return self.entity_description.value(self.coordinator.data.telemetry)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        return self.entity_description.attributes(self.coordinator.data.telemetry)


class LastCommandSensor(SolisEntity, SensorEntity):
    """The contract's verdict on the last command: idle, pending, ack or nak,
    with the reason and what was written."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["idle", "pending", "ack", "nak"]

    def __init__(self, coordinator: SolisCoordinator) -> None:
        super().__init__(coordinator, "sensor", "last_command")

    @property
    def available(self) -> bool:
        return True

    @property
    def native_value(self) -> str:
        return self.coordinator.control.result

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        control = self.coordinator.control
        return {
            "reason": control.reason,
            "last_command": control.command or None,
            "last_ack": control.command if control.result == "ack" else None,
            "last_nak": control.reason if control.result == "nak" else None,
            "cid_map": control.cid_map,
            "grid_limit_w": control.grid_limit_w,
        }
