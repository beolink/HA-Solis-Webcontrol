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

    instances: list[FakePortal] = []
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

    async def strategies(self, station_id, touscd_version=""):
        self.reads.append("strategies")
        return [{"strategyTemplateCode": "ST001", "strategyCode": "S001"},
                {"strategyTemplateCode": "ST004", "strategyCode": "S0040000000000"}]

    async def strategy_rule(self, station_id, strategy_code, touscd_version=""):
        self.reads.append(("rule", strategy_code))
        return json.loads((FIXTURES / "strategy_rule_realtime.json").read_text())["data"]

    async def save_rule(self, station_id, body):
        self.writes.append(("save", body["strategyTemplateCode"], body.get("actions")))

    async def set_strategy_running(self, station_id, running):
        self.writes.append(("running", running))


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
        # The last step asks about the statistics, box unticked.
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "statistics"
        assert result["data_schema"]({})["send_statistics"] is False
        assert result["description_placeholders"]["privacy_url"].startswith("https://")
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Test plant"
    assert result["data"]["inverter_id"] == "1000000000000000002"
    assert result["data"]["station_id"] == "1000000000000000001"
    assert result["data"]["prefix"] == "solis"
    assert result["options"]["send_statistics"] is False


async def test_setup_stores_the_ticked_statistics_box(hass: HomeAssistant) -> None:
    from custom_components.solis_webcontrol.stats import stats_enabled

    FakePortal.refuse_login = False
    p1, p2 = _patches()
    with p1, p2, patch("custom_components.solis_webcontrol.stats.async_forget_install") as forget:
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"username": "owner@example.com", "password": "pw", "prefix": "solis"})
        assert result["step_id"] == "statistics"
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"send_statistics": True})
        await hass.async_block_till_done()
        assert result["type"] is FlowResultType.CREATE_ENTRY
        entry = result["result"]
        assert entry.options["send_statistics"] is True
        assert stats_enabled(entry) is True

        # Configure shows what the setup stored, and unticking it there tells the server.
        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert result["data_schema"]({"scan_interval": 60})["send_statistics"] is True
        await hass.config_entries.options.async_configure(
            result["flow_id"], {"scan_interval": 60, "send_statistics": False})
        await hass.async_block_till_done()
    forget.assert_awaited_once()
    assert stats_enabled(entry) is False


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


class ChosenPortal(FakePortal):
    """Real-time Control is the plant's chosen strategy, running."""

    async def station_detail(self, station_id):
        sta = await super().station_detail(station_id)
        sta["smartEnergyConfig"] = {"strategyStatus": 1, "currStrategyTemplateCode": "ST004"}
        return sta


async def test_switch_on_sends_what_ems_asks_as_real_time_control(hass: HomeAssistant, monkeypatch) -> None:
    from custom_components.solis_webcontrol import control

    monkeypatch.setattr(control, "CONFIRM_WAIT_S", 0)
    FakePortal.instances.clear()
    entry = _entry()
    entry.add_to_hass(hass)
    p1 = patch("custom_components.solis_webcontrol.SolisWebClient", ChosenPortal)
    p2 = patch("custom_components.solis_webcontrol.config_flow.SolisWebClient", ChosenPortal)
    with p1, p2:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        await hass.services.async_call("switch", "turn_on", {"entity_id": "switch.solis_control_enabled"},
                                       blocking=True)
        portal = FakePortal.instances[-1]
        # a setpoint of 0 asks nothing, so nothing is sent
        assert portal.writes == []
        await hass.services.async_call("number", "set_value",
                                       {"entity_id": "number.solis_battery_power_setpoint", "value": -3000},
                                       blocking=True)
        assert portal.writes[0] == ("save", "ST004", "A002")
        assert hass.states.get("sensor.solis_last_command").state == "ack"
        await hass.services.async_call("switch", "turn_off", {"entity_id": "switch.solis_control_enabled"},
                                       blocking=True)
        assert portal.writes[-1] == ("running", False)


class FullPortal(FakePortal):
    """The whole recorded answer (about 800 fields), 2026-12-04 18:54."""

    async def station_detail(self, station_id):
        return dict(fixture("station_detail_full.json"), dataTimestamp=str(int(time.time() * 1000)))

    async def inverter_detail(self, inverter_id):
        return dict(fixture("inverter_detail_full.json"), dataTimestamp=str(int(time.time() * 1000)))


def _full_patches():
    return (patch("custom_components.solis_webcontrol.SolisWebClient", FullPortal),
            patch("custom_components.solis_webcontrol.config_flow.SolisWebClient", FullPortal))


async def test_three_devices_with_models_and_serials(hass: HomeAssistant) -> None:
    from homeassistant.helpers import device_registry as dr

    entry = _entry()
    entry.add_to_hass(hass)
    p1, p2 = _full_patches()
    with p1, p2:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    devices = {d.model: d for d in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)}
    inverter = devices["S6-EH3P12K-H-EU(21A)"]
    assert inverter.serial_number == "TESTSN0000000000" and inverter.model_id == "3319"
    assert inverter.sw_version == "220016-040005 (HMI 2204, DSP 1605)"
    battery = devices["Lithium Battery HV"]
    assert battery.serial_number == "TESTSN0000000000BAT01" and battery.via_device_id == inverter.id
    logger = devices["Data logger (WL)"]
    assert logger.serial_number == "TESTLOGGER000001" and logger.via_device_id == inverter.id


async def test_the_new_sensors(hass: HomeAssistant) -> None:
    entry = _entry()
    entry.add_to_hass(hass)
    p1, p2 = _full_patches()
    with p1, p2:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    state = lambda e: hass.states.get(e).state
    assert float(state("sensor.solis_battery_capacity")) == 20
    assert float(state("sensor.solis_battery_stored_energy")) == 4
    assert float(state("sensor.solis_grid_power_l2")) == 1673
    assert float(state("sensor.solis_grid_current_l1")) == 6.38
    assert float(state("sensor.solis_pv4_voltage")) == 0
    assert hass.states.get("sensor.solis_pv5_power") is None            # four inputs, no more
    assert float(state("sensor.solis_rated_power")) == 12000
    assert float(state("sensor.solis_pv_capacity")) == 10
    assert state("sensor.solis_strategy") == "Solis AI"
    assert state("binary_sensor.solis_dispatch") == "on"
    assert state("binary_sensor.solis_logger_online") == "on"
    assert state("binary_sensor.solis_battery_alarm") == "off"
    assert state("sensor.solis_warranty_until") == "2036-11-11"
    assert float(state("sensor.solis_grid_import_month")) == 52.6
    # off by default: the inverter's own phases
    assert hass.states.get("sensor.solis_inverter_voltage_l1") is None


async def test_diagnostics_hold_no_serials_or_place(hass: HomeAssistant) -> None:
    from custom_components.solis_webcontrol.diagnostics import async_get_config_entry_diagnostics

    entry = _entry()
    entry.add_to_hass(hass)
    p1, p2 = _full_patches()
    with p1, p2:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    text = json.dumps(await async_get_config_entry_diagnostics(hass, entry), default=str)
    for secret in ("TESTSN0000000000", "TESTLOGGER000001", "1000000000000000001", "1000000000000000002",
                   "owner", '"pw"'):
        assert secret not in text, secret


async def test_the_strategy_draws_the_plants_and_nothing_is_written_to_lovelace(
        hass: HomeAssistant, hass_ws_client) -> None:
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, "lovelace", {})
    # The frontend itself needs its package, which the tests do not have: it
    # is marked as loaded, and the public call that adds the card is watched.
    hass.config.components.add("frontend")
    entry = _entry()
    entry.add_to_hass(hass)
    p1, p2 = _full_patches()
    with p1, p2, patch("custom_components.solis_webcontrol.dashboard.frontend.add_extra_js_url") as add_js:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    # The card file is loaded in the frontend, with the version in its address.
    add_js.assert_called_once()
    assert add_js.call_args.args[1].startswith("/solis_webcontrol/solis-house-card.js?v=")
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "solis_webcontrol/dashboard", "language": "sv"})
    msg = await client.receive_json()
    assert msg["success"], msg
    config = msg["result"]
    assert [v["path"] for v in config["views"]] == ["overview", "energy", "grid", "solar", "battery", "system"]
    assert config["views"][0]["title"] == "Översikt"
    house = config["views"][0]["sections"][0]["cards"][1]
    assert house["type"] == "custom:solis-house-card"
    assert house["entities"]["strings"] == [f"sensor.solis_pv{n}_power" for n in (1, 2, 3, 4)]
    # Nothing in Lovelace: no dashboard made, no resource added, nothing stored.
    lovelace = hass.data["lovelace"]
    dashboards = lovelace.dashboards if hasattr(lovelace, "dashboards") else lovelace["dashboards"]
    assert "solis-webcontrol" not in dashboards
    resources = lovelace.resources if hasattr(lovelace, "resources") else lovelace["resources"]
    if not getattr(resources, "loaded", True):
        await resources.async_load()
    assert not any("solis" in str(r.get("url", "")) for r in resources.async_items())
    # Reloaded, the card and the command are not registered twice.
    with p1, p2:
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
    await client.send_json({"id": 2, "type": "solis_webcontrol/dashboard"})
    assert (await client.receive_json())["result"]["views"][0]["title"] == "Overview"


async def test_configure_has_no_dashboard_box_and_drops_the_old_choice(hass: HomeAssistant) -> None:
    entry = _entry()
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, options={**entry.options, "dashboard": True})
    p1, p2 = _full_patches()
    with p1, p2:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        result = await hass.config_entries.options.async_init(entry.entry_id)
    assert "dashboard" not in result["data_schema"]({"scan_interval": 60})
    result = await _options(hass, entry, {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert "dashboard" not in entry.options


async def test_statistics_are_off_until_ticked(hass: HomeAssistant) -> None:
    from custom_components.solis_webcontrol.stats import stats_enabled

    entry = _entry()
    entry.add_to_hass(hass)
    p1, p2 = _full_patches()
    with p1, p2:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert stats_enabled(entry) is False
    with p1, p2:
        result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["data_schema"]({"scan_interval": 60})["send_statistics"] is False
    assert result["description_placeholders"]["privacy_url"].startswith("https://")


class StrategyPortal(FullPortal):
    """The whole answer, Solis AI running, and the portal's strategy switch."""

    switched: list[bool] = []
    saved: list[str] = []

    async def set_strategy_running(self, station_id, running):
        StrategyPortal.switched.append(running)

    async def save_rule(self, station_id, body):
        StrategyPortal.saved.append(body["strategyTemplateCode"])


async def _set_up_with_strategy(hass: HomeAssistant):
    StrategyPortal.switched = []
    StrategyPortal.saved = []
    entry = _entry()
    entry.add_to_hass(hass)
    p1 = patch("custom_components.solis_webcontrol.SolisWebClient", StrategyPortal)
    p2 = patch("custom_components.solis_webcontrol.config_flow.SolisWebClient", StrategyPortal)
    p1.start()
    p2.start()
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return p1, p2


async def test_solis_ai_switch_stops_solis_ai_and_refuses_to_start_it(hass: HomeAssistant) -> None:
    """The portal's start starts the strategy chosen last, which on a real
    plant was the owner's stored Real-time Control: the switch only stops."""
    import pytest
    from homeassistant.exceptions import HomeAssistantError

    p1, p2 = await _set_up_with_strategy(hass)
    try:
        assert hass.states.get("switch.solis_solis_ai").state == "on"
        await hass.services.async_call("switch", "turn_off", {"entity_id": "switch.solis_solis_ai"}, blocking=True)
        await hass.async_block_till_done()
        assert StrategyPortal.switched == [False]
        # the portal's detail still says running; what was asked for shows meanwhile
        assert hass.states.get("switch.solis_solis_ai").state == "off"

        with pytest.raises(HomeAssistantError) as err:
            await hass.services.async_call("switch", "turn_on", {"entity_id": "switch.solis_solis_ai"},
                                           blocking=True)
        assert err.value.translation_key == "solis_ai_start_in_portal"
        assert StrategyPortal.switched == [False] and StrategyPortal.saved == []
        assert hass.states.get("switch.solis_solis_ai").state == "off"
    finally:
        p1.stop()
        p2.stop()


async def test_no_solis_ai_switch_where_the_portal_says_nothing(hass: HomeAssistant) -> None:
    entry = _entry()
    entry.add_to_hass(hass)
    p1, p2 = _patches()
    with p1, p2:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert hass.states.get("switch.solis_solis_ai") is None


class FakeOpenApi:
    """Stands in for the official API: a key, a mode, and the registers."""

    mode = "43605"
    refuse = False
    made: list[FakeOpenApi] = []

    def __init__(self, session, key_id, secret, inverter_sn) -> None:
        self.key_id, self.secret, self.inverter_sn = key_id, secret, inverter_sn
        FakeOpenApi.made.append(self)

    async def read(self, cid):
        from custom_components.solis_webcontrol.openapi import OpenApiError

        if FakeOpenApi.refuse:
            raise OpenApiError("/v2/api/atRead: wrong sign (B0001)", "B0001")
        return FakeOpenApi.mode


def _api_patch():
    return patch("custom_components.solis_webcontrol.openapi.SolisOpenApi", FakeOpenApi)


async def _options(hass: HomeAssistant, entry, values: dict):
    p1, p2 = _full_patches()
    with p1, p2, _api_patch():
        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"scan_interval": 60, **values})
        await hass.async_block_till_done()
    return result


async def test_an_api_key_in_the_options_turns_on_slot_control(hass: HomeAssistant) -> None:
    from custom_components.solis_webcontrol.diagnostics import async_get_config_entry_diagnostics

    FakeOpenApi.mode, FakeOpenApi.refuse, FakeOpenApi.made = "43605", False, []
    entry = _entry()
    entry.add_to_hass(hass)
    p1, p2 = _full_patches()
    with p1, p2:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.runtime_data.control.method == "realtime"
    result = await _options(hass, entry, {"api_key_id": "KEY1", "api_secret": "SECRET1"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert FakeOpenApi.made[0].inverter_sn == "TESTSN0000000000"
    assert entry.options["api_key_id"] == "KEY1" and entry.options["api_secret"] == "SECRET1"
    assert entry.runtime_data.control.method == "slots"
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert "SECRET1" not in json.dumps(diagnostics, default=str)
    # Saved again with the secret left empty: kept, and not checked again.
    FakeOpenApi.made = []
    result = await _options(hass, entry, {"api_key_id": "KEY1"})
    assert result["type"] is FlowResultType.CREATE_ENTRY and entry.options["api_secret"] == "SECRET1"
    assert FakeOpenApi.made == [] or all(a.secret == "SECRET1" for a in FakeOpenApi.made)
    # Real-time Control chosen: the key is kept, the slots are not used.
    await _options(hass, entry, {"api_key_id": "KEY1", "control_method": "realtime"})
    assert entry.runtime_data.control.method == "realtime"
    # The key id emptied: the key is forgotten.
    await _options(hass, entry, {"control_method": "slots"})
    assert "api_secret" not in entry.options and entry.runtime_data.control.method == "realtime"


async def test_a_refused_key_or_an_inverter_without_six_slots_is_not_kept(hass: HomeAssistant) -> None:
    entry = _entry()
    entry.add_to_hass(hass)
    p1, p2 = _full_patches()
    with p1, p2:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    FakeOpenApi.mode, FakeOpenApi.refuse = "43605", True
    result = await _options(hass, entry, {"api_key_id": "KEY1", "api_secret": "BAD"})
    assert result["type"] is FlowResultType.FORM and result["errors"] == {"base": "api_refused"}
    assert "wrong sign" in result["description_placeholders"]["api_message"]
    FakeOpenApi.mode, FakeOpenApi.refuse = "0", False
    result = await _options(hass, entry, {"api_key_id": "KEY1", "api_secret": "S"})
    assert result["errors"] == {"base": "api_no_tou_v2"}
    result = await _options(hass, entry, {"api_key_id": "KEY1"})
    assert result["errors"] == {"api_secret": "api_secret_missing"}
    assert "api_key_id" not in entry.options
    FakeOpenApi.mode = "43605"


async def test_the_key_of_another_integration_is_never_read(hass: HomeAssistant) -> None:
    """The options offer no copy of Solis Cloud Control's key, and saving them
    with one there leaves this entry without a key: it is typed or not
    there at all."""
    FakeOpenApi.mode, FakeOpenApi.refuse, FakeOpenApi.made = "43605", False, []
    entry = _entry()
    entry.add_to_hass(hass)
    MockConfigEntry(domain="solis_cloud_control", data={
        "api_key": "CCKEY", "api_token": "CCSECRET", "inverter_sn": "TESTSN0000000000"}).add_to_hass(hass)
    p1, p2 = _full_patches()
    with p1, p2:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        result = await hass.config_entries.options.async_init(entry.entry_id)
    assert "copy_cloud_control_key" not in result["data_schema"]({"scan_interval": 60})
    result = await _options(hass, entry, {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert "api_key_id" not in entry.options and "api_secret" not in entry.options
    assert FakeOpenApi.made == []
