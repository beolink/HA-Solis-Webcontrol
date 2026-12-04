"""The whole portal answer: every field the integration reads beyond EMS's five."""

from __future__ import annotations

import datetime as dt

import pytest

from custom_components.solis_webcontrol import parse


def test_the_hardware(full_inverter, full_station) -> None:
    info = parse.parse(full_inverter, full_station).info
    assert info.model == "S6-EH3P12K-H-EU(21A)" and info.model_id == "3319"
    assert info.serial == "TESTSN0000000000"
    assert info.firmware == "220016-040005" and info.hmi_version == "2204" and info.dsp_version == "1605"
    assert info.grid_standard == "G59/3"
    assert info.rated_power_w == 12000 and info.phases == 3 and info.pv_inputs == 4
    assert info.pv_capacity_kwp == 10
    assert info.battery_type == "Lithium Battery HV" and info.battery_serial == "TESTSN0000000000BAT01"
    assert info.battery_maker is None            # the portal says "OTHER"
    assert info.battery_count == 1 and info.battery_capacity_kwh == 20
    assert info.logger_serial == "TESTLOGGER000001" and info.logger_model == "WL"
    assert info.commissioned == dt.date(2026, 12, 4)
    assert info.warranty_until == dt.date(2036, 11, 11)
    assert (info.price_area, info.price_source, info.currency) == ("SE3", "Nord Pool", "SEK")


def test_the_battery(full_inverter, full_station) -> None:
    t = parse.parse(full_inverter, full_station)
    assert t.battery_capacity_kwh == 20
    assert t.stored_energy_kwh == pytest.approx(4.0)       # 20 % of 20 kWh
    assert t.usable_energy_kwh == 0                        # at the over-discharge SoC
    assert t.bms_voltage == pytest.approx(415.6) and t.bms_charge_voltage == pytest.approx(454.4)
    assert t.bms_charge_current_limit == 50 and t.max_charge_current == 50
    assert t.offgrid_soc == 30 and t.force_charge_soc == 10
    assert t.battery_alarm_codes == ()


def test_the_lower_current_limit_wins(full_inverter, full_station) -> None:
    inv = dict(full_inverter, batteryChargingCurrent=25.0, batteryDMaxiSet=40.0)
    t = parse.parse(inv, full_station)
    assert t.max_charge_current == 25 and t.max_discharge_current == 40


def test_the_grid_per_phase(full_inverter, full_station) -> None:
    t = parse.parse(full_inverter, full_station)
    # The meter's phases are − while importing, like psum; EMS's sign is + import.
    assert t.grid_phase_power == (1449, 1673, 1273)
    assert sum(t.grid_phase_power) == pytest.approx(t.grid_power, rel=0.01)
    assert t.grid_current == (6.38, 7.39, 5.6)
    assert t.grid_voltage == (229.6, 229.8, 230.1)
    assert t.grid_frequency == pytest.approx(50.05) and t.grid_power_factor == pytest.approx(-0.99)
    assert t.grid_reactive_power == pytest.approx(254)


def test_the_inverter(full_inverter, full_station) -> None:
    t = parse.parse(full_inverter, full_station)
    assert t.status == "Generating" and t.temperature == pytest.approx(29.5)
    assert t.inverter_voltage == (227.7, 228.3, 228.8) and t.inverter_current == (3.5, 3.4, 3.4)
    assert t.inverter_apparent_power == pytest.approx(2440) and t.inverter_reactive_power == pytest.approx(-810)
    assert t.dc_bus_voltage == pytest.approx(646.7)
    assert t.export_limit_w == 17000 and t.power_limit_pct == 100
    assert t.logger_online is True
    assert t.storage_mode == 1


def test_the_strings(full_inverter, full_station) -> None:
    t = parse.parse(full_inverter, full_station)
    assert [s[0] for s in t.pv_strings] == [1, 2, 3, 4]       # dcInputtype 3: inputs 1 to 4
    sunny = dict(full_inverter, uPv1=410.5, iPv1=5.2, pow1=2134, pow1Str="W", uPv2=398.0, iPv2=4.1, pow2=1.63,
                 pow2Str="kW")
    s = parse.parse(sunny, full_station).pv_strings
    assert s[0] == (1, 410.5, 5.2, 2134) and s[1] == (2, 398.0, 4.1, pytest.approx(1630))


def test_solis_scheduling(full_inverter, full_station) -> None:
    t = parse.parse(full_inverter, full_station)
    assert t.dispatch is True
    assert t.strategy == "Solis AI" and t.strategies == ("Solis AI", "Real-time Control")
    assert parse.parse(dict(full_inverter, deviceTags=[]), full_station).dispatch is False
    assert parse.parse({}, {}).dispatch is None


def test_periods(full_inverter, full_station) -> None:
    t = parse.parse(full_inverter, full_station)
    assert (t.solar_today, t.solar_month, t.solar_year) == (4.3, 4.3, 4.3)
    assert (t.grid_import_today, t.grid_import_month, t.grid_import_year) == (48.6, 52.6, 52.6)
    assert t.battery_discharge_month == 38 and t.consumption_year == 48.8
    # a month and a year hold at least the day
    for flow in ("solar", "grid_import", "grid_export", "battery_charge", "battery_discharge", "consumption"):
        day, month, year = (getattr(t, f"{flow}_{p}") for p in ("today", "month", "year"))
        assert day <= month <= year


def test_empty_answers_give_no_values() -> None:
    t = parse.parse({}, {})
    assert t.info == parse.Info()
    assert t.pv_strings == () and t.grid_phase_power == (None, None, None)
    assert t.stored_energy_kwh is None and t.usable_energy_kwh is None


def test_solis_ai_running_and_switchable(full_inverter, full_station) -> None:
    from custom_components.solis_webcontrol import parse as p

    t = p.parse(full_inverter, full_station)
    assert t.strategy_running is True and t.strategy_switchable is True
    stopped = dict(full_station, smartEnergyConfig=dict(full_station["smartEnergyConfig"], strategyStatus=0))
    assert p.parse(full_inverter, stopped).strategy_running is False
    joined = dict(full_station, isJoined=True)
    assert p.parse(full_inverter, joined).strategy_switchable is False
    assert p.parse(full_inverter, {}).strategy_running is None
