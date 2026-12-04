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


Phases = tuple[float | None, float | None, float | None]


@dataclass(frozen=True)
class Info:
    """What the device registry and the dashboard show about the hardware:
    names, serial numbers, firmware and sizes. Changes seldom."""

    model: str | None = None              # "S6-EH3P12K-H-EU(21A)"
    model_id: str | None = None           # the portal's model code, "3319"
    serial: str | None = None
    firmware: str | None = None           # "220016-040005"
    hmi_version: str | None = None
    dsp_version: str | None = None
    grid_standard: str | None = None      # "G59/3"
    rated_power_w: float | None = None
    phases: int | None = None
    pv_inputs: int | None = None
    pv_capacity_kwp: float | None = None
    battery_type: str | None = None       # "Lithium Battery HV"
    battery_serial: str | None = None
    battery_maker: str | None = None
    battery_count: int | None = None
    battery_capacity_kwh: float | None = None
    logger_serial: str | None = None
    logger_model: str | None = None
    commissioned: dt.date | None = None
    warranty_until: dt.date | None = None
    price_area: str | None = None         # "SE3"
    price_source: str | None = None       # "Nord Pool"
    currency: str | None = None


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
    # Energy this month and this year, kWh (they start again at 0)
    solar_month: float | None = None
    solar_year: float | None = None
    grid_import_month: float | None = None
    grid_import_year: float | None = None
    grid_export_month: float | None = None
    grid_export_year: float | None = None
    battery_charge_month: float | None = None
    battery_charge_year: float | None = None
    battery_discharge_month: float | None = None
    battery_discharge_year: float | None = None
    consumption_month: float | None = None
    consumption_year: float | None = None
    # The grid at the meter, per phase (L1, L2, L3); power in EMS's sign
    grid_voltage: Phases = (None, None, None)
    grid_current: Phases = (None, None, None)
    grid_phase_power: Phases = (None, None, None)
    grid_frequency: float | None = None
    grid_power_factor: float | None = None
    grid_reactive_power: float | None = None   # var
    # The inverter's own AC side
    inverter_voltage: Phases = (None, None, None)
    inverter_current: Phases = (None, None, None)
    inverter_frequency: float | None = None
    inverter_reactive_power: float | None = None   # var
    inverter_apparent_power: float | None = None   # VA
    dc_bus_voltage: float | None = None
    backup_voltage: Phases = (None, None, None)
    # PV inputs: (number, V, A, W) for each input the inverter has
    pv_strings: tuple[tuple[int, float | None, float | None, float | None], ...] = ()
    # The battery as its BMS reports it
    bms_voltage: float | None = None
    bms_charge_current_limit: float | None = None
    bms_discharge_current_limit: float | None = None
    bms_charge_voltage: float | None = None
    battery_alarm_codes: tuple[str, ...] = ()
    offgrid_soc: float | None = None
    # The inverter
    temperature: float | None = None
    status: str | None = None
    rated_power_w: float | None = None
    power_limit_pct: float | None = None
    export_limit_w: float | None = None
    logger_online: bool | None = None
    # Solis's own scheduling
    strategy: str | None = None
    strategies: tuple[str, ...] = ()
    #: Whether Solis's smart control (Solis AI) is running and so writes
    #: the battery's schedule itself; None when the portal does not say.
    strategy_running: bool | None = None
    #: Whether this account may switch it: the portal's ``control`` is 1 and
    #: the plant is not in a virtual power plant's full control.
    strategy_switchable: bool | None = None
    #: The plant's current strategy: its template (ST001 Solis AI, ST004
    #: Real-time Control ...) and the plant's own code for it.
    strategy_template: str | None = None
    strategy_code: str | None = None
    #: The station's ``touscdVersion``, which the strategy calls carry.
    touscd_version: Any = None
    dispatch: bool | None = None
    info: Info = field(default_factory=lambda: Info())

    # Kept for older callers: the device facts used to sit on the telemetry.
    @property
    def model(self) -> str | None:
        return self.info.model

    @property
    def hmi_version(self) -> str | None:
        return self.info.hmi_version

    @property
    def dsp_version(self) -> str | None:
        return self.info.dsp_version

    @property
    def stored_energy_kwh(self) -> float | None:
        """kWh in the battery now: SoC × capacity."""
        if self.soc is None or not self.battery_capacity_kwh:
            return None
        return self.battery_capacity_kwh * self.soc / 100

    @property
    def usable_energy_kwh(self) -> float | None:
        """kWh above the over-discharge SoC, what the house can still draw."""
        if self.soc is None or not self.battery_capacity_kwh:
            return None
        floor = self.overdischarge_soc or 0.0
        return max(0.0, self.battery_capacity_kwh * (self.soc - floor) / 100)

    def _battery_limit_w(self, amps: float | None) -> float | None:
        """W the battery can take or give: its current limit at its present
        voltage, but never more than the inverter's rated power, which is
        what its battery port can carry (the portal gives the limit in
        ampere only: 50 A × 413 V would be 20.7 kW on a 12 kW inverter)."""
        if amps is None or not self.battery_voltage:
            return None
        watts = amps * self.battery_voltage
        return min(watts, self.rated_power_w) if self.rated_power_w else watts

    @property
    def max_charge_power(self) -> float | None:
        return self._battery_limit_w(self.max_charge_current)

    @property
    def max_discharge_power(self) -> float | None:
        return self._battery_limit_w(self.max_discharge_current)


def _text(value: Any) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text if text and text not in ("--", "0000") else None


def _date(value: Any) -> dt.date | None:
    """A date the portal sends as ms since the epoch, as the plant's own
    calendar reads it (the portal sends midnight in the plant's zone)."""
    when = timestamp(value)
    return (when + dt.timedelta(hours=12)).date() if when else None


def _phases(data: dict[str, Any], keys: tuple[str, str, str], scale=None) -> Phases:
    values = [scale(data, k) if scale else number(data.get(k)) for k in keys]
    return (values[0], values[1], values[2])


def _first_battery(inv: dict[str, Any]) -> dict[str, Any]:
    batteries = inv.get("batteryList")
    if isinstance(batteries, list) and batteries and isinstance(batteries[0], dict):
        return batteries[0]
    return {}


def _jump(inv: dict[str, Any], sta: dict[str, Any]) -> dict[str, Any]:
    for source in (inv, sta):
        jump = source.get("batteryJump")
        if isinstance(jump, dict):
            return jump
    return {}


def pv_strings(inv: dict[str, Any]) -> tuple[tuple[int, float | None, float | None, float | None], ...]:
    """(number, V, A, W) for each PV input. The portal lists 32 whatever the
    model; ``dcInputtype`` is the last input this inverter has, counted from
    0 (the S6-EH3P12K reports 3 and its page shows PV1 to PV4)."""
    last = _int(inv.get("dcInputtype"))
    if last is None or last < 0:
        return ()
    count = min(last + 1, 32)
    return tuple(
        (n, number(inv.get(f"uPv{n}")), number(inv.get(f"iPv{n}")), _scaled(inv, f"pow{n}", POWER_TO_W, "w"))
        for n in range(1, count + 1)
    )


def dispatch_active(inv: dict[str, Any]) -> bool | None:
    """Whether the inverter takes part in SolisCloud Dispatch, Solis's own
    scheduling of the battery (the tag the portal shows on the device)."""
    tags = inv.get("deviceTags")
    if not isinstance(tags, list):
        return None
    return any(isinstance(t, dict) and (t.get("tagCode") == "ST001" or "Dispatch" in str(t.get("tagName")))
               for t in tags)


def _strategy(sta: dict[str, Any]) -> tuple[str | None, tuple[str, ...]]:
    config = sta.get("smartEnergyConfig")
    if not isinstance(config, dict):
        return None, ()
    name = _text(config.get("currStrategyName") or config.get("showStrategyName"))
    supported = tuple(x.strip() for x in str(config.get("supportStrategyNamesStr") or "").split(",") if x.strip())
    return name, supported


def strategy_running(sta: dict[str, Any]) -> bool | None:
    config = sta.get("smartEnergyConfig")
    status = _int(config.get("strategyStatus")) if isinstance(config, dict) else None
    return None if status is None else status == 1


def _strategy_field(sta: dict[str, Any], key: str) -> str | None:
    config = sta.get("smartEnergyConfig")
    return _text(config.get(key)) if isinstance(config, dict) else None


def strategy_switchable(sta: dict[str, Any]) -> bool | None:
    if "control" not in sta:
        return None
    return _int(sta.get("control")) == 1 and not sta.get("isJoined")


def info(inverter: dict[str, Any] | None, station: dict[str, Any] | None) -> Info:
    inv = inverter or {}
    sta = station or {}
    jump = _jump(inv, sta)
    battery = _first_battery(inv)
    capacity = _first(energy_kwh(sta, "batteryCapacity"), energy_kwh(sta, "batteryCapacityEnergy"))
    phases = {1: 1, 3: 3}.get(_int(inv.get("acOutputType")) or 0)
    maker = _text(jump.get("belongCompany"))
    pv_capacity = number(sta.get("capacity"))
    return Info(
        model=_text(inv.get("machine")) or _text(inv.get("model")),
        model_id=_text(inv.get("productModel") or inv.get("model")),
        serial=_text(inv.get("sn")),
        firmware=_text(inv.get("version")),
        hmi_version=_text(inv.get("hmiVersionAll")),
        dsp_version=_text(inv.get("dspmVersionAll")),
        grid_standard=_text(inv.get("nationalStandardstr")),
        rated_power_w=_first(power_w(inv, "power"), power_w(sta, "inverterPower")),
        phases=phases,
        pv_inputs=len(pv_strings(inv)) or None,
        pv_capacity_kwp=pv_capacity if pv_capacity else None,
        battery_type=_text(inv.get("batteryType") or battery.get("batteryTypeName")),
        battery_serial=_text(jump.get("batterySn") or battery.get("batterySn") or sta.get("firstOldBatterySn")),
        battery_maker=None if maker in (None, "OTHER") else maker,
        battery_count=_int(inv.get("batteryNum")) or _int(sta.get("batteryCount")),
        battery_capacity_kwh=capacity if capacity else None,   # 0 means "not entered" in the portal
        logger_serial=_text(inv.get("collectorsn")),
        logger_model=_text(inv.get("collectorModel")),
        commissioned=_date(inv.get("fisGenerateTime")) or _date(sta.get("fisGenerateTime")),
        warranty_until=_date(inv.get("updateShelfEndTime") or inv.get("shelfEndTime")),
        price_area=_text(sta.get("priceGroupId")),
        price_source=_text(sta.get("apiSourceName")),
        currency=_text(sta.get("money") or inv.get("money")),
    )


def parse(inverter: dict[str, Any] | None, station: dict[str, Any] | None) -> Telemetry:
    """Telemetry from the inverter detail, with the station detail as fallback."""
    inv = inverter or {}
    sta = station or {}
    grid = inv.get("gridDetailVo") if isinstance(inv.get("gridDetailVo"), dict) else {}
    battery = _first_battery(inv)
    facts = info(inv, sta)
    direction = _int(inv.get("batteryDirection"))
    if direction is None:
        direction = _int(sta.get("batteryDirection"))
    magnitude = _first(power_w(inv, "batteryPower"), power_w(sta, "batteryPower"))
    # The limit is the lower of the BMS's own and the inverter's setting.
    charge_limits = [x for x in (number(inv.get("batteryChargingCurrent")), number(inv.get("batteryCMaxiSet")))
                     if x is not None]
    discharge_limits = [x for x in (number(inv.get("batteryDischargeLimiting")), number(inv.get("batteryDMaxiSet")))
                        if x is not None]
    grid_phase_w = _phases(grid, ("gridPowerA", "gridPowerB", "gridPowerC"),
                           lambda d, k: _scaled(d, k, POWER_TO_W, "w"))
    alarms = tuple(str(battery.get(k) or inv.get(k) or "0") for k in
                   ("batteryAlarm", "batteryFailureInformation01", "batteryFailureInformation02"))
    strategy, strategies = _strategy(sta)
    collector = _int(inv.get("collectorState"))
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
        battery_capacity_kwh=facts.battery_capacity_kwh,
        max_charge_current=min(charge_limits) if charge_limits else None,
        max_discharge_current=min(discharge_limits) if discharge_limits else None,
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
        solar_month=_first(energy_kwh(inv, "eMonth"), energy_kwh(sta, "monthEnergy")),
        solar_year=_first(energy_kwh(inv, "eYear"), energy_kwh(sta, "yearEnergy")),
        grid_import_month=_first(energy_kwh(inv, "gridPurchasedMonthEnergy"),
                                 energy_kwh(sta, "gridPurchasedMonthEnergy")),
        grid_import_year=_first(energy_kwh(inv, "gridPurchasedYearEnergy"),
                                energy_kwh(sta, "gridPurchasedYearEnergy")),
        grid_export_month=_first(energy_kwh(inv, "gridSellMonthEnergy"), energy_kwh(sta, "gridSellMonthEnergy")),
        grid_export_year=_first(energy_kwh(inv, "gridSellYearEnergy"), energy_kwh(sta, "gridSellYearEnergy")),
        battery_charge_month=_first(energy_kwh(inv, "batteryMonthChargeEnergy"),
                                    energy_kwh(sta, "batteryChargeMonthEnergy")),
        battery_charge_year=_first(energy_kwh(inv, "batteryYearChargeEnergy"),
                                   energy_kwh(sta, "batteryChargeYearEnergy")),
        battery_discharge_month=_first(energy_kwh(inv, "batteryMonthDischargeEnergy"),
                                       energy_kwh(sta, "batteryDischargeMonthEnergy")),
        battery_discharge_year=_first(energy_kwh(inv, "batteryYearDischargeEnergy"),
                                      energy_kwh(sta, "batteryDischargeYearEnergy")),
        consumption_month=_first(energy_kwh(inv, "homeLoadMonthEnergy"), energy_kwh(sta, "homeLoadMonthEnergy")),
        consumption_year=_first(energy_kwh(inv, "homeLoadYearEnergy"), energy_kwh(sta, "homeLoadYearEnergy")),
        grid_voltage=_phases(grid, ("gridVoltageA", "gridVoltageB", "gridVoltageC")),
        grid_current=_phases(grid, ("gridCurrentA", "gridCurrentB", "gridCurrentC")),
        # The meter's phases are − while importing, like psum: turned to + import.
        grid_phase_power=tuple(grid_power_ems(x) for x in grid_phase_w),
        grid_frequency=_first(number(grid.get("gridFac")), number(inv.get("fac"))),
        grid_power_factor=number(grid.get("gridPowerFactor")),
        grid_reactive_power=_scaled(grid, "gridReactivePower", {"var": 1.0, "kvar": 1e3}, "kvar"),
        inverter_voltage=_phases(inv, ("uAc1", "uAc2", "uAc3")),
        inverter_current=_phases(inv, ("iAc1", "iAc2", "iAc3")),
        inverter_frequency=number(inv.get("fac")),
        inverter_reactive_power=_scaled(inv, "reactivePower", {"var": 1.0, "kvar": 1e3}, "var"),
        inverter_apparent_power=_scaled(inv, "apparentPower", {"va": 1.0, "kva": 1e3}, "kva"),
        dc_bus_voltage=number(inv.get("dcBus")),
        backup_voltage=_phases(inv, ("bypassAcVoltage", "bypassAcVoltageB", "bypassAcVoltageC")),
        pv_strings=pv_strings(inv),
        bms_voltage=_first(number(inv.get("batteryVoltage")), number(battery.get("batteryVoltage"))),
        bms_charge_current_limit=number(inv.get("batteryChargingCurrent")),
        bms_discharge_current_limit=number(inv.get("batteryDischargeLimiting")),
        bms_charge_voltage=number(battery.get("batteryChargingVoltage")),
        battery_alarm_codes=tuple(code for code in alarms if code not in ("0", "", "None")),
        offgrid_soc=number(inv.get("offGridDDepth")),
        temperature=number(inv.get("inverterTemperature")),
        status=_text(inv.get("faultCodeDesc")),
        rated_power_w=facts.rated_power_w,
        power_limit_pct=number(inv.get("pLimitSet")),
        export_limit_w=power_w(inv, "pEpmSet"),
        logger_online=None if collector is None else collector == 1,
        strategy=strategy,
        strategies=strategies,
        strategy_running=strategy_running(sta),
        strategy_switchable=strategy_switchable(sta),
        strategy_template=_strategy_field(sta, "currStrategyTemplateCode"),
        strategy_code=_strategy_field(sta, "currStrategyCode"),
        touscd_version=sta.get("touscdVersion"),
        dispatch=dispatch_active(inv),
        info=facts,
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
