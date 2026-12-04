"""From the portal's answers to EMS's units and signs."""

from __future__ import annotations

import datetime as dt

import pytest

from custom_components.solis_webcontrol import parse


def test_recorded_night_sample(inverter_detail, station_detail) -> None:
    t = parse.parse(inverter_detail, station_detail)
    # Seen live 2026-12-04 18:14: no sun, battery at its floor, house on the grid.
    assert t.soc == 20
    assert t.grid_power == pytest.approx(5199)        # psum −5.199 kW = importing
    assert t.consumption_power == pytest.approx(5149)
    assert t.solar_power == 0
    assert t.battery_power == 0
    assert t.battery_direction == parse.DIRECTION_STANDBY
    assert t.measured_at == dt.datetime.fromtimestamp(1796404488, tz=dt.UTC)
    assert t.battery_voltage == pytest.approx(412.2)
    # 50 A × 412 V is 20.6 kW; the 12 kW inverter caps it
    assert t.max_charge_power == 12000 and t.max_discharge_power == 12000
    assert t.max_charge_current == 50
    assert t.storage_mode == 21 and parse.storage_mode_bits(21) == [0, 2, 4]
    assert t.rated_power_w == 12000
    assert t.model == "S6-EH3P12K-H-EU(21A)" and t.hmi_version == "2204"
    assert t.battery_capacity_kwh is None              # 0 in the portal means not entered


def test_grid_balance_holds_on_the_recorded_sample(inverter_detail, station_detail) -> None:
    t = parse.parse(inverter_detail, station_detail)
    # Power in: grid + sun + battery discharge; out: the house. Within 5 %.
    supply = t.grid_power + t.solar_power + t.battery_power
    assert supply == pytest.approx(t.consumption_power, rel=0.05)


def test_daily_energy_balance(inverter_detail, station_detail) -> None:
    t = parse.parse(inverter_detail, station_detail)
    into = t.solar_today + t.grid_import_today + t.battery_discharge_today
    out = t.consumption_today + t.grid_export_today + t.battery_charge_today
    assert into == pytest.approx(out, rel=0.05)


@pytest.mark.parametrize(("magnitude", "direction", "expected"), [
    (2000, parse.DIRECTION_CHARGE, -2000),       # charging: EMS −
    (-2000, parse.DIRECTION_CHARGE, -2000),
    (1500, parse.DIRECTION_DISCHARGE, 1500),     # discharging: EMS +
    (-1500, parse.DIRECTION_DISCHARGE, 1500),
    (300, None, -300),                           # no direction: official API's + charge, turned
    (-300, parse.DIRECTION_STANDBY, 300),
    (0, parse.DIRECTION_STANDBY, 0),
    (800, parse.DIRECTION_OFFLINE, 0),
    (None, parse.DIRECTION_CHARGE, None),
])
def test_battery_sign(magnitude, direction, expected) -> None:
    assert parse.battery_power_ems(magnitude, direction) == expected


def test_grid_sign() -> None:
    assert parse.grid_power_ems(-5199) == 5199     # import
    assert parse.grid_power_ems(1200) == -1200     # export
    assert parse.grid_power_ems(0) == 0
    assert parse.grid_power_ems(None) is None


def test_units_follow_the_str_field() -> None:
    assert parse.power_w({"p": 1.5, "pStr": "kW"}, "p") == 1500
    assert parse.power_w({"p": 900, "pStr": "W"}, "p") == 900
    assert parse.power_w({"p": 0.002, "pStr": "MW"}, "p") == 2000
    assert parse.power_w({"p": 2}, "p") == 2000                    # the portal's default is kW
    assert parse.power_w({"p": 2, "pStr": "bananas"}, "p") is None
    assert parse.energy_kwh({"e": 1.2, "eStr": "MWh"}, "e") == 1200
    assert parse.energy_kwh({"e": "x"}, "e") is None


def test_charging_sample_end_to_end(inverter_detail, station_detail) -> None:
    inv = dict(inverter_detail, batteryPower=3.1, batteryDirection=1, dcPac=4.0, psum=0.5,
               familyLoadPower=0.4)
    t = parse.parse(inv, station_detail)
    assert t.battery_power == pytest.approx(-3100)
    assert t.grid_power == pytest.approx(-500)
    assert t.solar_power == pytest.approx(4000)


def test_station_fills_in_for_a_missing_inverter() -> None:
    station = {"batteryPercent": 55, "psum": 1.0, "psumStr": "kW", "power": 2.0, "familyLoadPower": 1.0,
               "batteryPower": 0, "batteryDirection": 3, "dataTimestamp": "1796404488000"}
    t = parse.parse(None, station)
    assert t.soc == 55 and t.grid_power == -1000 and t.solar_power == 2000


def test_storage_mode_names() -> None:
    assert parse.storage_mode_name(33) == "Self-use, grid charging allowed"
    assert parse.storage_mode_name(21) == "code 21"
    assert parse.storage_mode_name(None) is None


def test_options_for_the_flow() -> None:
    assert parse.station_option({"id": "1", "stationName": "Plant", "capacity": 10, "capacityStr": "kWp"}) == \
        {"value": "1", "label": "Plant (10 kWp)"}
    assert parse.inverter_option({"id": "2", "sn": "SN", "machine": "S6"}) == {"value": "2", "label": "S6 SN"}
