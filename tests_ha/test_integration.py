"""The integration in Home Assistant, against a stand-in for the portal."""

from __future__ import annotations

import json
import pathlib
import time
from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.solis_webcontrol.client import AuthError
from custom_components.solis_webcontrol.const import DOMAIN

FIXTURES = pathlib.Path(__file__).resolve().parents[1] / "tests" / "fixtures"


def fixture(name: str):
    return json.loads((FIXTURES / name).read_text())["data"]


class FakePortal:
    """Stands in for SolisWebClient; records every control call."""

    instances: list["FakePortal"] = []
    refuse_login = False

    def __init__(self, session, username, password, *, utc_offset_h=0.0) -> None:
        self.username, self.password = username, password
        self.reads: list = []
        self.writes: list = []
        FakePortal.instances.append(self)

    async def login(self) -> None:
        if FakePortal.refuse_login:
            raise AuthError("wrong password", "B0001")

    async def stations(self):
        return fixture("station_list.json")["page"]["records"]

    async def inverters(self, station_id):
        return fixture("inverter_list.json")["page"]["records"]

    async def station_detail(self, station_id):
        return dict(fixture("station_detail.json"), dataTimestamp=str(int(time.time() * 1000)))

    async def inverter_detail(self, inverter_id):
        return dict(fixture("inverter_detail.json"), dataTimestamp=str(int(time.time() * 1000)))

    async def read_cids(self, inverter_id, cids):
        self.reads.append(cids)
        return {}

    async def write_cid(self, inverter_id, cid, value, old=None):
        self.writes.append((cid, value))


def _patches():
    return (patch("custom_components.solis_webcontrol.SolisWebClient", FakePortal),
            patch("custom_components.solis_webcontrol.config_flow.SolisWebClient", FakePortal))


async def test_config_flow_creates_the_entry(hass: HomeAssistant) -> None:
    FakePortal.refuse_login = False
    p1, p2 = _patches()
    with p1, p2:
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        assert result["type"] is FlowResultType.FORM
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"username": "owner@example.com", "password": "pw", "prefix": "solis"})
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Test plant"
    assert result["data"]["inverter_id"] == "1000000000000000002"
    assert result["data"]["station_id"] == "1000000000000000001"
    assert result["data"]["prefix"] == "solis"


async def test_config_flow_wrong_password(hass: HomeAssistant) -> None:
    FakePortal.refuse_login = True
    p1, p2 = _patches()
    with p1, p2:
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"username": "owner", "password": "bad", "prefix": "solis"})
    FakePortal.refuse_login = False
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


def _entry() -> MockConfigEntry:
    return MockConfigEntry(domain=DOMAIN, title="Test plant", unique_id="1000000000000000002", data={
        "username": "owner", "password": "pw", "station_id": "1000000000000000001",
        "inverter_id": "1000000000000000002", "inverter_sn": "TESTSN0000000000", "prefix": "solis"})


async def test_entities_carry_ems_names_and_signs(hass: HomeAssistant) -> None:
    entry = _entry()
    entry.add_to_hass(hass)
    p1, p2 = _patches()
    with p1, p2:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert float(hass.states.get("sensor.solis_soc").state) == 20
    assert float(hass.states.get("sensor.solis_grid_power").state) == 5199      # import is +
    assert float(hass.states.get("sensor.solis_battery_power").state) == 0
    assert float(hass.states.get("sensor.solis_solar_power").state) == 0
    assert float(hass.states.get("sensor.solis_consumption_power").state) == 5149
    assert float(hass.states.get("sensor.solis_grid_import_today").state) == 45.8
    assert hass.states.get("sensor.solis_battery_state").state == "standby"
    assert hass.states.get("binary_sensor.solis_online").state == "on"
    assert hass.states.get("switch.solis_control_enabled").state == "off"
    assert hass.states.get("number.solis_battery_power_setpoint") is not None
    assert hass.states.get("sensor.solis_last_command").state == "idle"


async def test_setpoint_with_the_switch_off_sends_nothing(hass: HomeAssistant) -> None:
    FakePortal.instances.clear()
    entry = _entry()
    entry.add_to_hass(hass)
    p1, p2 = _patches()
    with p1, p2:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        await hass.services.async_call("number", "set_value",
                                       {"entity_id": "number.solis_battery_power_setpoint", "value": -3000},
                                       blocking=True)
    portal = FakePortal.instances[-1]
    assert portal.reads == [] and portal.writes == []
    assert float(hass.states.get("number.solis_battery_power_setpoint").state) == -3000
    assert hass.states.get("sensor.solis_last_command").state == "idle"


async def test_switch_on_without_a_map_refuses_and_sends_nothing(hass: HomeAssistant) -> None:
    FakePortal.instances.clear()
    entry = _entry()
    entry.add_to_hass(hass)
    p1, p2 = _patches()
    with p1, p2:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        await hass.services.async_call("switch", "turn_on", {"entity_id": "switch.solis_control_enabled"},
                                       blocking=True)
    portal = FakePortal.instances[-1]
    assert portal.reads == [] and portal.writes == []
    assert hass.states.get("sensor.solis_last_command").state == "nak"
    assert hass.states.get("binary_sensor.solis_following").state == "off"
