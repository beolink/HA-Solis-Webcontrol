"""Telemetry sensors under the names EMS Steward reads, and the rest the
portal tells about the plant.

Signs are EMS's (parse.py): ``battery_power`` + while the battery discharges
(EMS's default "invert battery sign" expects that, as with Ferroamp),
``grid_power`` and the grid's phases + for import. The live sensors go
unavailable when the portal's latest sample is older than STALE_AFTER_S.

The keys are part of the entity ids (``sensor.<prefix>_<key>``) and of the
dashboard (dashboard_views.py): renaming one breaks both.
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
    UnitOfApparentPower,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfFrequency,
    UnitOfPower,
    UnitOfReactivePower,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from . import SolisConfigEntry, parse
from .const import STALE_AFTER_S
from .coordinator import SolisCoordinator
from .entity import BATTERY, INVERTER, SolisEntity

PHASES = ("L1", "L2", "L3")
DIAG = EntityCategory.DIAGNOSTIC


@dataclass(frozen=True, kw_only=True)
class SolisSensorDescription(SensorEntityDescription):
    value: Callable[[parse.Telemetry], Any]
    attributes: Callable[[parse.Telemetry], dict[str, Any] | None] = lambda _: None
    live: bool = False   # unavailable while the sample is stale
    device: str = INVERTER
    placeholders: dict[str, str] | None = None


def _measured(t: parse.Telemetry) -> dict[str, Any]:
    return {"measured_at": t.measured_at.isoformat() if t.measured_at else None}


def _power(key: str, value: Callable[[parse.Telemetry], Any], device: str = INVERTER,
           **kw: Any) -> SolisSensorDescription:
    return SolisSensorDescription(
        key=key, device_class=SensorDeviceClass.POWER, state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT, suggested_display_precision=0,
        value=value, attributes=_measured, live=True, device=device, **kw,
    )


def _kwh(key: str, attr: str, device: str = INVERTER, **kw: Any) -> SolisSensorDescription:
    return SolisSensorDescription(
        key=key, device_class=SensorDeviceClass.ENERGY, state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR, suggested_display_precision=1,
        value=lambda t, a=attr: getattr(t, a), device=device, **kw,
    )


def _volt(key: str, value: Callable[[parse.Telemetry], Any], **kw: Any) -> SolisSensorDescription:
    return SolisSensorDescription(
        key=key, device_class=SensorDeviceClass.VOLTAGE, state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT, suggested_display_precision=1, value=value, **kw)


def _amp(key: str, value: Callable[[parse.Telemetry], Any], **kw: Any) -> SolisSensorDescription:
    return SolisSensorDescription(
        key=key, device_class=SensorDeviceClass.CURRENT, state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE, suggested_display_precision=1, value=value, **kw)


def _pct(key: str, value: Callable[[parse.Telemetry], Any], **kw: Any) -> SolisSensorDescription:
    return SolisSensorDescription(key=key, native_unit_of_measurement=PERCENTAGE, suggested_display_precision=0,
                                  value=value, **kw)


def _storage_mode_attributes(t: parse.Telemetry) -> dict[str, Any] | None:
    if t.storage_mode is None:
        return None
    return {"code": t.storage_mode, "bits": parse.storage_mode_bits(t.storage_mode),
            "grid_charging_allowed": bool(t.storage_mode >> 5 & 1)}


def _phase_sensors() -> list[SolisSensorDescription]:
    out: list[SolisSensorDescription] = []
    for i, phase in enumerate(PHASES):
        n = phase.lower()
        ph = {"phase": phase}
        out += [
            _power(f"grid_power_{n}", lambda t, i=i: t.grid_phase_power[i], translation_key="grid_phase_power",
                   placeholders=ph),
            _amp(f"grid_current_{n}", lambda t, i=i: t.grid_current[i], translation_key="grid_phase_current",
                 placeholders=ph, live=True),
            _volt(f"grid_voltage_{n}", lambda t, i=i: t.grid_voltage[i], translation_key="grid_phase_voltage",
                  placeholders=ph, entity_category=DIAG),
            _volt(f"inverter_voltage_{n}", lambda t, i=i: t.inverter_voltage[i],
                  translation_key="inverter_phase_voltage", placeholders=ph, entity_category=DIAG,
                  entity_registry_enabled_default=False),
            _amp(f"inverter_current_{n}", lambda t, i=i: t.inverter_current[i],
                 translation_key="inverter_phase_current", placeholders=ph, entity_category=DIAG,
                 entity_registry_enabled_default=False),
            _volt(f"backup_voltage_{n}", lambda t, i=i: t.backup_voltage[i],
                  translation_key="backup_phase_voltage", placeholders=ph, entity_category=DIAG,
                  entity_registry_enabled_default=False),
        ]
    return out


def _string(t: parse.Telemetry, n: int, part: int) -> Any:
    for s in t.pv_strings:
        if s[0] == n:
            return s[part]
    return None


def pv_string_sensors(count: int) -> list[SolisSensorDescription]:
    """Voltage, current and power of each PV input the inverter has."""
    out: list[SolisSensorDescription] = []
    for n in range(1, count + 1):
        ph = {"n": str(n)}
        out += [
            _power(f"pv{n}_power", lambda t, n=n: _string(t, n, 3), translation_key="pv_power", placeholders=ph),
            _volt(f"pv{n}_voltage", lambda t, n=n: _string(t, n, 1), translation_key="pv_voltage", placeholders=ph,
                  live=True),
            _amp(f"pv{n}_current", lambda t, n=n: _string(t, n, 2), translation_key="pv_current", placeholders=ph,
                 live=True),
        ]
    return out


SENSORS: tuple[SolisSensorDescription, ...] = (
    # --- EMS's telemetry ---------------------------------------------------
    SolisSensorDescription(
        key="soc", device_class=SensorDeviceClass.BATTERY, state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE, suggested_display_precision=0, value=lambda t: t.soc, live=True,
        device=BATTERY),
    _power("battery_power", lambda t: t.battery_power, device=BATTERY),
    _power("grid_power", lambda t: t.grid_power),
    _power("solar_power", lambda t: t.solar_power),
    _power("consumption_power", lambda t: t.consumption_power),
    _power("backup_load_power", lambda t: t.backup_load_power),
    _power("inverter_ac_power", lambda t: t.inverter_ac_power),
    SolisSensorDescription(
        key="battery_capacity", device_class=SensorDeviceClass.ENERGY_STORAGE,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR, suggested_display_precision=1,
        value=lambda t: t.battery_capacity_kwh, device=BATTERY),
    SolisSensorDescription(
        key="max_charge_power", device_class=SensorDeviceClass.POWER, native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0, value=lambda t: t.max_charge_power, device=BATTERY,
        attributes=lambda t: {"current_limit_a": t.max_charge_current, "rated_power_w": t.rated_power_w}),
    SolisSensorDescription(
        key="max_discharge_power", device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT, suggested_display_precision=0, device=BATTERY,
        value=lambda t: t.max_discharge_power, attributes=lambda t: {"current_limit_a": t.max_discharge_current,
                                                                      "rated_power_w": t.rated_power_w}),
    # --- the battery -------------------------------------------------------
    SolisSensorDescription(
        key="battery_stored_energy", device_class=SensorDeviceClass.ENERGY_STORAGE,
        state_class=SensorStateClass.MEASUREMENT, native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1, value=lambda t: t.stored_energy_kwh, live=True, device=BATTERY),
    SolisSensorDescription(
        key="battery_usable_energy", device_class=SensorDeviceClass.ENERGY_STORAGE,
        state_class=SensorStateClass.MEASUREMENT, native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1, value=lambda t: t.usable_energy_kwh, live=True, device=BATTERY),
    SolisSensorDescription(
        key="battery_state", device_class=SensorDeviceClass.ENUM, options=list(parse.DIRECTION_NAMES.values()),
        value=lambda t: parse.DIRECTION_NAMES.get(t.battery_direction), device=BATTERY),
    _volt("battery_voltage", lambda t: t.battery_voltage, device=BATTERY, entity_category=DIAG),
    _amp("battery_current", lambda t: t.battery_current, device=BATTERY, entity_category=DIAG),
    _pct("battery_soh", lambda t: t.soh, state_class=SensorStateClass.MEASUREMENT, device=BATTERY,
         entity_category=DIAG),
    _pct("overdischarge_soc", lambda t: t.overdischarge_soc, device=BATTERY, entity_category=DIAG),
    _pct("force_charge_soc", lambda t: t.force_charge_soc, device=BATTERY, entity_category=DIAG),
    _pct("offgrid_soc", lambda t: t.offgrid_soc, device=BATTERY, entity_category=DIAG),
    _volt("bms_voltage", lambda t: t.bms_voltage, device=BATTERY, entity_category=DIAG),
    _volt("bms_charge_voltage", lambda t: t.bms_charge_voltage, device=BATTERY, entity_category=DIAG),
    _amp("bms_charge_current_limit", lambda t: t.bms_charge_current_limit, device=BATTERY, entity_category=DIAG),
    _amp("bms_discharge_current_limit", lambda t: t.bms_discharge_current_limit, device=BATTERY,
         entity_category=DIAG),
    # --- the grid at the meter -------------------------------------------------
    SolisSensorDescription(
        key="grid_frequency", device_class=SensorDeviceClass.FREQUENCY, state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfFrequency.HERTZ, suggested_display_precision=2,
        value=lambda t: t.grid_frequency, entity_category=DIAG),
    SolisSensorDescription(
        key="grid_power_factor", device_class=SensorDeviceClass.POWER_FACTOR,
        state_class=SensorStateClass.MEASUREMENT, suggested_display_precision=2,
        value=lambda t: t.grid_power_factor, entity_category=DIAG),
    SolisSensorDescription(
        key="grid_reactive_power", device_class=SensorDeviceClass.REACTIVE_POWER,
        state_class=SensorStateClass.MEASUREMENT, native_unit_of_measurement=UnitOfReactivePower.VOLT_AMPERE_REACTIVE,
        suggested_display_precision=0, value=lambda t: t.grid_reactive_power, entity_category=DIAG,
        entity_registry_enabled_default=False),
    # --- the inverter ----------------------------------------------------------
    SolisSensorDescription(
        key="inverter_status", value=lambda t: t.status, entity_category=DIAG),
    SolisSensorDescription(
        key="storage_mode", value=lambda t: parse.storage_mode_name(t.storage_mode),
        attributes=_storage_mode_attributes, entity_category=DIAG),
    SolisSensorDescription(
        key="strategy", value=lambda t: t.strategy,
        attributes=lambda t: {"available": list(t.strategies), "dispatch": t.dispatch}),
    SolisSensorDescription(
        key="inverter_temperature", device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT, native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=1, value=lambda t: t.temperature, entity_category=DIAG),
    SolisSensorDescription(
        key="inverter_frequency", device_class=SensorDeviceClass.FREQUENCY, state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfFrequency.HERTZ, suggested_display_precision=2,
        value=lambda t: t.inverter_frequency, entity_category=DIAG, entity_registry_enabled_default=False),
    SolisSensorDescription(
        key="inverter_reactive_power", device_class=SensorDeviceClass.REACTIVE_POWER,
        state_class=SensorStateClass.MEASUREMENT, native_unit_of_measurement=UnitOfReactivePower.VOLT_AMPERE_REACTIVE,
        suggested_display_precision=0, value=lambda t: t.inverter_reactive_power, entity_category=DIAG,
        entity_registry_enabled_default=False),
    SolisSensorDescription(
        key="inverter_apparent_power", device_class=SensorDeviceClass.APPARENT_POWER,
        state_class=SensorStateClass.MEASUREMENT, native_unit_of_measurement=UnitOfApparentPower.VOLT_AMPERE,
        suggested_display_precision=0, value=lambda t: t.inverter_apparent_power, entity_category=DIAG,
        entity_registry_enabled_default=False),
    _volt("dc_bus_voltage", lambda t: t.dc_bus_voltage, entity_category=DIAG, entity_registry_enabled_default=False),
    SolisSensorDescription(
        key="rated_power", device_class=SensorDeviceClass.POWER, native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0, value=lambda t: t.rated_power_w, entity_category=DIAG),
    SolisSensorDescription(
        key="pv_capacity", device_class=SensorDeviceClass.POWER, native_unit_of_measurement=UnitOfPower.KILO_WATT,
        suggested_display_precision=2, value=lambda t: t.info.pv_capacity_kwp, entity_category=DIAG),
    SolisSensorDescription(
        key="export_limit", device_class=SensorDeviceClass.POWER, native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0, value=lambda t: t.export_limit_w, entity_category=DIAG),
    _pct("power_limit", lambda t: t.power_limit_pct, entity_category=DIAG),
    SolisSensorDescription(
        key="commissioned", device_class=SensorDeviceClass.DATE, value=lambda t: t.info.commissioned,
        entity_category=DIAG),
    SolisSensorDescription(
        key="warranty_until", device_class=SensorDeviceClass.DATE, value=lambda t: t.info.warranty_until,
        entity_category=DIAG),
    SolisSensorDescription(
        key="last_update", device_class=SensorDeviceClass.TIMESTAMP, value=lambda t: t.measured_at,
        entity_category=DIAG),
    # --- energy ----------------------------------------------------------------
    _kwh("solar_energy_today", "solar_today"),
    _kwh("grid_import_today", "grid_import_today"),
    _kwh("grid_export_today", "grid_export_today"),
    _kwh("battery_charge_today", "battery_charge_today", device=BATTERY),
    _kwh("battery_discharge_today", "battery_discharge_today", device=BATTERY),
    _kwh("consumption_today", "consumption_today"),
    _kwh("solar_energy_month", "solar_month"),
    _kwh("grid_import_month", "grid_import_month"),
    _kwh("grid_export_month", "grid_export_month"),
    _kwh("battery_charge_month", "battery_charge_month", device=BATTERY),
    _kwh("battery_discharge_month", "battery_discharge_month", device=BATTERY),
    _kwh("consumption_month", "consumption_month"),
    _kwh("solar_energy_year", "solar_year"),
    _kwh("grid_import_year", "grid_import_year"),
    _kwh("grid_export_year", "grid_export_year"),
    _kwh("battery_charge_year", "battery_charge_year", device=BATTERY),
    _kwh("battery_discharge_year", "battery_discharge_year", device=BATTERY),
    _kwh("consumption_year", "consumption_year"),
    _kwh("solar_energy_total", "solar_total"),
    _kwh("grid_import_total", "grid_import_total"),
    _kwh("grid_export_total", "grid_export_total"),
    _kwh("battery_charge_total", "battery_charge_total", device=BATTERY),
    _kwh("battery_discharge_total", "battery_discharge_total", device=BATTERY),
    _kwh("consumption_total", "consumption_total"),
    *_phase_sensors(),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: SolisConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    strings = len(coordinator.data.telemetry.pv_strings) if coordinator.data else 0
    descriptions = [*SENSORS, *pv_string_sensors(strings)]
    async_add_entities([SolisSensor(coordinator, d) for d in descriptions] + [LastCommandSensor(coordinator)])


def is_stale(t: parse.Telemetry, now=None) -> bool:
    if t.measured_at is None:
        return True
    now = now or dt_util.utcnow()
    return (now - t.measured_at).total_seconds() > STALE_AFTER_S


class SolisSensor(SolisEntity, SensorEntity):
    entity_description: SolisSensorDescription

    def __init__(self, coordinator: SolisCoordinator, description: SolisSensorDescription) -> None:
        super().__init__(coordinator, "sensor", description.key, description.device)
        self.entity_description = description
        if description.translation_key:
            self._attr_translation_key = description.translation_key
        if description.placeholders:
            self._attr_translation_placeholders = description.placeholders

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
