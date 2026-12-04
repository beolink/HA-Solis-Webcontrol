"""From the portal's answers to telemetry in EMS Steward's units and signs.

Pure: no Home Assistant import, so every rule here is tested on its own.

Units: the portal sends a value with its unit beside it (``psum`` and
``psumStr`` = "kW"), and the unit can change with the size of the value, so
every value goes through its own unit. Power ends in W, energy in kWh.

Signs, as EMS Steward reads them (and as the Ferroamp drivers publish them):

* ``grid_power``: + import, − export. The portal's ``psum`` is + export,
  − import (seen live: −5.2 kW with the house drawing 5.1 kW, no sun and an
  idle battery), so the sign is turned.
* ``battery_power``: + discharge, − charge. The portal gives the size in
  ``batteryPower`` and the direction in ``batteryDirection`` (1 charging,
  2 discharging, 3 standby, 4 offline, as the portal's own page reads it).
  Without a direction the raw value is taken as the official API's
  (+ charge) and turned.
* ``solar_power``, ``consumption_power``: never negative.

The inverter detail is the source; the station detail fills in what the
inverter detail lacks. The station's lifetime battery totals read 0 where the
inverter's do not, so totals come from the inverter.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any

POWER_TO_W = {"w": 1.0, "kw": 1e3, "mw": 1e6, "gw": 1e9}
ENERGY_TO_KWH = {"wh": 1e-3, "kwh": 1.0, "mwh": 1e3, "gwh": 1e6}

DIRECTION_CHARGE = 1
DIRECTION_DISCHARGE = 2
DIRECTION_STANDBY = 3
DIRECTION_OFFLINE = 4

STATE_NAMES = {1: "online", 2: "offline", 3: "alarm"}
DIRECTION_NAMES = {1: "charging", 2: "discharging", 3: "standby", 4: "offline"}

# Storage modes (energyStorageControl, cid 636) as hultenvp/solis-sensor names
# them for HMI 4B00 and later. Unverified on other HMI families: the
# S6-EH3P seen live (HMI 2204) reported 21, which is in neither table.
STORAGE_MODES_4B00 = {
    1: "Self-use, no grid charging",
    17: "Self-use, no grid charging, backup on",
    33: "Self-use, grid charging allowed",
    49: "Self-use, grid charging allowed, backup on",
    64: "Feed-in priority, no grid charging",
    80: "Feed-in priority, no grid charging, backup on",
    96: "Feed-in priority, grid charging allowed",
    112: "Feed-in priority, grid charging allowed, backup on",
    5: "Off-grid",
}


def number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if out == out else None   # NaN is no value


def _scaled(data: dict[str, Any], key: str, table: dict[str, float], default_unit: str) -> float | None:
    value = number(data.get(key))
    if value is None:
        return None
    unit = str(data.get(f"{key}Str") or default_unit).strip().lower()
    factor = table.get(unit)
    if factor is None:
        return None   # a unit we do not know is no value, not a wrong one
    return value * factor


def power_w(data: dict[str, Any], key: str) -> float | None:
    """A power in W; the portal's default unit is kW."""
    return _scaled(data, key, POWER_TO_W, "kw")


def energy_kwh(data: dict[str, Any], key: str) -> float | None:
    return _scaled(data, key, ENERGY_TO_KWH, "kwh")


def timestamp(value: Any) -> dt.datetime | None:
    ms = number(value)
    if ms is None or ms <= 0:
        return None
    return dt.datetime.fromtimestamp(ms / 1000, tz=dt.UTC)


def _int(value: Any) -> int | None:
    n = number(value)
    return int(n) if n is not None else None


def _first(*values: float | None) -> float | None:
    for value in values:
        if value is not None:
            return value
    return None


def battery_power_ems(magnitude_w: float | None, direction: int | None) -> float | None:
    """The portal's battery power in EMS's sign: + discharge, − charge."""
    if magnitude_w is None:
        return None
    size = abs(magnitude_w)
    if direction == DIRECTION_CHARGE:
        return -size
    if direction == DIRECTION_DISCHARGE:
        return size
    if direction == DIRECTION_OFFLINE:
        return 0.0
    # Standby or no direction: the official API's sign (+ charge), turned.
    return -magnitude_w if magnitude_w else 0.0


def grid_power_ems(psum_w: float | None) -> float | None:
    """The portal's psum (+ export) in EMS's sign: + import."""
    if psum_w is None:
        return None
    return -psum_w if psum_w else 0.0


def storage_mode_name(code: int | None) -> str | None:
    if code is None:
        return None
    return STORAGE_MODES_4B00.get(code, f"code {code}")


def storage_mode_bits(code: int | None) -> list[int]:
    if code is None or code < 0:
        return []
    return [bit for bit in range(16) if code >> bit & 1]


@dataclass(frozen=True)
class Telemetry:
    measured_at: dt.datetime | None = None
    state: int | None = None
    # Power, W, EMS signs
    soc: float | None = None
    battery_power: float | None = None
    grid_power: float | None = None
    solar_power: float | None = None
    consumption_power: float | None = None
    backup_load_power: float | None = None
    inverter_ac_power: float | None = None
    battery_direction: int | None = None
    # Battery
    soh: float | None = None
    battery_voltage: float | None = None
    battery_current: float | None = None
    battery_capacity_kwh: float | None = None
    max_charge_current: float | None = None
    max_discharge_current: float | None = None
    overdischarge_soc: float | None = None
    force_charge_soc: float | None = None
    storage_mode: int | None = None
    # Energy today and in total, kWh
    solar_today: float | None = None
    grid_import_today: float | None = None
    grid_export_today: float | None = None
    battery_charge_today: float | None = None
    battery_discharge_today: float | None = None
    consumption_today: float | None = None
    solar_total: float | None = None
    grid_import_total: float | None = None
    grid_export_total: float | None = None
    battery_charge_total: float | None = None
    battery_discharge_total: float | None = None
    consumption_total: float | None = None
    # The inverter
    temperature: float | None = None
    model: str | None = None
    hmi_version: str | None = None
    dsp_version: str | None = None
    rated_power_w: float | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def max_charge_power(self) -> float | None:
        """W: the battery's charge current limit at its present voltage."""
        if self.max_charge_current is None or not self.battery_voltage:
            return None
        return self.max_charge_current * self.battery_voltage

    @property
    def max_discharge_power(self) -> float | None:
        if self.max_discharge_current is None or not self.battery_voltage:
            return None
        return self.max_discharge_current * self.battery_voltage


def parse(inverter: dict[str, Any] | None, station: dict[str, Any] | None) -> Telemetry:
    """Telemetry from the inverter detail, with the station detail as fallback."""
    inv = inverter or {}
    sta = station or {}
    direction = _int(inv.get("batteryDirection"))
    if direction is None:
        direction = _int(sta.get("batteryDirection"))
    magnitude = _first(power_w(inv, "batteryPower"), power_w(sta, "batteryPower"))
    capacity = energy_kwh(sta, "batteryCapacityEnergy")
    return Telemetry(
        measured_at=timestamp(inv.get("dataTimestamp")) or timestamp(sta.get("dataTimestamp")),
        state=_int(inv.get("state")) if inv.get("state") is not None else _int(sta.get("state")),
        soc=_first(number(inv.get("batteryCapacitySoc")), number(sta.get("batteryPercent"))),
        battery_power=battery_power_ems(magnitude, direction),
        grid_power=grid_power_ems(_first(power_w(inv, "psum"), power_w(sta, "psum"))),
        solar_power=_first(power_w(inv, "dcPac"), power_w(sta, "power")),
        consumption_power=_first(power_w(inv, "familyLoadPower"), power_w(sta, "familyLoadPower")),
        backup_load_power=power_w(inv, "bypassLoadPower"),
        inverter_ac_power=power_w(inv, "pac"),
        battery_direction=direction,
        soh=number(inv.get("batteryHealthSoh")),
        battery_voltage=_first(number(inv.get("storageBatteryVoltage")), number(sta.get("storageBatteryVoltage"))),
        battery_current=number(inv.get("storageBatteryCurrent")),
        battery_capacity_kwh=capacity if capacity else None,   # 0 means "not entered" in the portal
        max_charge_current=number(inv.get("batteryCMaxiSet")),
        max_discharge_current=number(inv.get("batteryDMaxiSet")),
        overdischarge_soc=number(inv.get("socDischargeSet")),
        force_charge_soc=number(inv.get("socChargingSet")),
        storage_mode=_int(inv.get("energyStorageControl")),
        solar_today=_first(energy_kwh(inv, "eToday"), energy_kwh(sta, "dayEnergy")),
        grid_import_today=_first(energy_kwh(inv, "gridPurchasedTodayEnergy"),
                                 energy_kwh(sta, "gridPurchasedDayEnergy")),
        grid_export_today=_first(energy_kwh(inv, "gridSellTodayEnergy"), energy_kwh(sta, "gridSellDayEnergy")),
        battery_charge_today=_first(energy_kwh(inv, "batteryTodayChargeEnergy"),
                                    energy_kwh(sta, "batteryChargeEnergy")),
        battery_discharge_today=_first(energy_kwh(inv, "batteryTodayDischargeEnergy"),
                                       energy_kwh(sta, "batteryDischargeEnergy")),
        consumption_today=_first(energy_kwh(inv, "homeLoadTodayEnergy"), energy_kwh(sta, "homeLoadEnergy")),
        solar_total=_first(energy_kwh(inv, "eTotal"), energy_kwh(sta, "allEnergy")),
        grid_import_total=_first(energy_kwh(inv, "gridPurchasedTotalEnergy"),
                                 energy_kwh(sta, "gridPurchasedTotalEnergy")),
        grid_export_total=_first(energy_kwh(inv, "gridSellTotalEnergy"), energy_kwh(sta, "gridSellTotalEnergy")),
        battery_charge_total=energy_kwh(inv, "batteryTotalChargeEnergy"),
        battery_discharge_total=energy_kwh(inv, "batteryTotalDischargeEnergy"),
        consumption_total=_first(energy_kwh(inv, "homeLoadTotalEnergy"), energy_kwh(sta, "homeLoadTotalEnergy")),
        temperature=number(inv.get("inverterTemperature")),
        model=str(inv.get("machine") or inv.get("model") or "") or None,
        hmi_version=str(inv.get("hmiVersionAll") or "") or None,
        dsp_version=str(inv.get("dspmVersionAll") or "") or None,
        rated_power_w=power_w(inv, "power"),
        extra={
            "grid_frequency": number(inv.get("fac")),
            "grid_voltage_l1": number(inv.get("uAc1")),
            "grid_voltage_l2": number(inv.get("uAc2")),
            "grid_voltage_l3": number(inv.get("uAc3")),
        },
    )


def station_option(record: dict[str, Any]) -> dict[str, str]:
    """A station as the config flow lists it."""
    sid = str(record.get("id") or "")
    name = str(record.get("stationName") or record.get("sno") or sid)
    capacity = number(record.get("capacity"))
    unit = record.get("capacityStr") or "kWp"
    label = f"{name} ({capacity:g} {unit})" if capacity is not None else name
    return {"value": sid, "label": label}


def inverter_option(record: dict[str, Any]) -> dict[str, str]:
    iid = str(record.get("id") or "")
    model = record.get("machine") or record.get("model") or "inverter"
    return {"value": iid, "label": f"{model} {record.get('sn') or iid}"}
