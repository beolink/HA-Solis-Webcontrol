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
            result["flow_id"], {"scan_interval": 60, "dashboard": True, "send_statistics": False})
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


async def test_the_dashboard_option_builds_and_removes_it(hass: HomeAssistant) -> None:
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, "http", {})
    assert await async_setup_component(hass, "lovelace", {})
    entry = _entry()
    entry.add_to_hass(hass)
    p1, p2 = _full_patches()
    with p1, p2:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"scan_interval": 60, "dashboard": True})
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    lovelace = hass.data["lovelace"]
    dashboards = lovelace.dashboards if hasattr(lovelace, "dashboards") else lovelace["dashboards"]
    config = await dashboards["solis-webcontrol"].async_load(False)
    paths = [v["path"] for v in config["views"]]
    assert paths == ["overview", "energy", "grid", "solar", "battery", "system"]
    house = config["views"][0]["sections"][0]["cards"][1]
    assert house["type"] == "custom:solis-house-card"
    assert house["entities"]["strings"] == [f"sensor.solis_pv{n}_power" for n in (1, 2, 3, 4)]
    resources = lovelace.resources if hasattr(lovelace, "resources") else lovelace["resources"]
    assert any(r["url"].startswith("/solis_webcontrol/solis-house-card.js") for r in resources.async_items())

    with p1, p2:
        result = await hass.config_entries.options.async_init(entry.entry_id)
        await hass.config_entries.options.async_configure(
            result["flow_id"], {"scan_interval": 60, "dashboard": False})
        await hass.async_block_till_done()
    assert "solis-webcontrol" not in dashboards


async def test_the_dashboard_is_on_by_default_and_stays_off_once_unticked(hass: HomeAssistant) -> None:
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, "http", {})
    assert await async_setup_component(hass, "lovelace", {})
    entry = _entry()
    entry.add_to_hass(hass)
    p1, p2 = _full_patches()
    with p1, p2:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.options["dashboard"] is True
    lovelace = hass.data["lovelace"]
    dashboards = lovelace.dashboards if hasattr(lovelace, "dashboards") else lovelace["dashboards"]
    assert "solis-webcontrol" in dashboards

    with p1, p2:
        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert result["data_schema"]({"scan_interval": 60})["dashboard"] is True
        await hass.config_entries.options.async_configure(
            result["flow_id"], {"scan_interval": 60, "dashboard": False})
        await hass.async_block_till_done()
    assert "solis-webcontrol" not in dashboards

    with p1, p2:
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.options["dashboard"] is False
    assert "solis-webcontrol" not in dashboards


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
    agreement = False

    async def strategy_check(self, station_id):
        return {"status": 0, "popAgreement": StrategyPortal.agreement}

    async def set_strategy_running(self, station_id, running):
        StrategyPortal.switched.append(running)

    async def save_rule(self, station_id, body):
        StrategyPortal.saved.append(body["strategyTemplateCode"])


async def _set_up_with_strategy(hass: HomeAssistant):
    StrategyPortal.switched = []
    StrategyPortal.saved = []
    StrategyPortal.agreement = False
    entry = _entry()
    entry.add_to_hass(hass)
    p1 = patch("custom_components.solis_webcontrol.SolisWebClient", StrategyPortal)
    p2 = patch("custom_components.solis_webcontrol.config_flow.SolisWebClient", StrategyPortal)
    p1.start()
    p2.start()
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return p1, p2


async def test_solis_ai_switch_stops_and_starts_solis_ai(hass: HomeAssistant) -> None:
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

        await hass.services.async_call("switch", "turn_on", {"entity_id": "switch.solis_control_enabled"},
                                       blocking=True)
        assert hass.states.get("switch.solis_control_enabled").state == "on"
        # and Solis AI cannot be started again while the control is on
        with pytest.raises(HomeAssistantError) as err:
            await hass.services.async_call("switch", "turn_on", {"entity_id": "switch.solis_solis_ai"},
                                           blocking=True)
        assert err.value.translation_key == "control_is_on"

        await hass.services.async_call("switch", "turn_off", {"entity_id": "switch.solis_control_enabled"},
                                       blocking=True)
        await hass.services.async_call("switch", "turn_on", {"entity_id": "switch.solis_solis_ai"}, blocking=True)
        assert StrategyPortal.switched == [False, True]
        assert hass.states.get("switch.solis_solis_ai").state == "on"
    finally:
        p1.stop()
        p2.stop()


async def test_solis_ai_needing_the_owners_agreement_is_not_started(hass: HomeAssistant) -> None:
    import pytest
    from homeassistant.exceptions import HomeAssistantError

    p1, p2 = await _set_up_with_strategy(hass)
    try:
        await hass.services.async_call("switch", "turn_off", {"entity_id": "switch.solis_solis_ai"}, blocking=True)
        StrategyPortal.agreement = True
        with pytest.raises(HomeAssistantError) as err:
            await hass.services.async_call("switch", "turn_on", {"entity_id": "switch.solis_solis_ai"},
                                           blocking=True)
        assert err.value.translation_key == "strategy_agreement"
        assert StrategyPortal.switched == [False]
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


class RealtimePortal(StrategyPortal):
    """Real-time Control left as the plant's strategy, stopped. Saving Solis
    AI's rule chooses it only where ``choose_on_save`` says so."""

    choose_on_save = False
    chosen = "ST004"
    status = 0

    async def station_detail(self, station_id):
        sta = await super().station_detail(station_id)
        sta["smartEnergyConfig"] = dict(sta.get("smartEnergyConfig") or {}, strategyStatus=RealtimePortal.status,
                                        currStrategyTemplateCode=RealtimePortal.chosen)
        return sta

    async def strategy_rule(self, station_id, strategy_code, touscd_version=""):
        return {"strategyCode": strategy_code}

    async def save_rule(self, station_id, body):
        await super().save_rule(station_id, body)
        if RealtimePortal.choose_on_save:   # as seen live: chosen and started
            RealtimePortal.chosen = body["strategyTemplateCode"]
            RealtimePortal.status = 1


async def _solis_ai_on_from_real_time_control(hass: HomeAssistant, *, chosen_on_save: bool):
    import pytest
    from homeassistant.exceptions import HomeAssistantError

    from custom_components.solis_webcontrol import control
    control.CONFIRM_WAIT_S = 0

    StrategyPortal.switched = []
    StrategyPortal.saved = []
    StrategyPortal.agreement = False
    RealtimePortal.chosen = "ST004"
    RealtimePortal.status = 0
    RealtimePortal.choose_on_save = chosen_on_save
    entry = _entry()
    entry.add_to_hass(hass)
    with patch("custom_components.solis_webcontrol.SolisWebClient", RealtimePortal), \
            patch("custom_components.solis_webcontrol.config_flow.SolisWebClient", RealtimePortal):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert hass.states.get("switch.solis_solis_ai").state == "off"
        if chosen_on_save:
            await hass.services.async_call("switch", "turn_on", {"entity_id": "switch.solis_solis_ai"},
                                           blocking=True)
        else:
            with pytest.raises(HomeAssistantError) as err:
                await hass.services.async_call("switch", "turn_on", {"entity_id": "switch.solis_solis_ai"},
                                               blocking=True)
            assert err.value.translation_key == "strategy_not_chosen"


async def test_solis_ai_saved_again_starts_by_itself_and_no_start_is_sent(hass: HomeAssistant) -> None:
    await _solis_ai_on_from_real_time_control(hass, chosen_on_save=True)
    assert StrategyPortal.saved == ["ST001"]
    assert StrategyPortal.switched == []


async def test_solis_ai_not_chosen_after_saving_is_not_started(hass: HomeAssistant) -> None:
    await _solis_ai_on_from_real_time_control(hass, chosen_on_save=False)
    assert StrategyPortal.saved == ["ST001"]
    assert StrategyPortal.switched == []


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
            result["flow_id"], {"scan_interval": 60, "dashboard": False, **values})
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


async def test_the_key_is_copied_once_from_solis_cloud_control(hass: HomeAssistant) -> None:
    FakeOpenApi.mode, FakeOpenApi.refuse, FakeOpenApi.made = "43605", False, []
    entry = _entry()
    entry.add_to_hass(hass)
    p1, p2 = _full_patches()
    with p1, p2:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        result = await hass.config_entries.options.async_init(entry.entry_id)
    # No Solis Cloud Control: no box.
    assert "copy_cloud_control_key" not in result["data_schema"]({"scan_interval": 60})
    other = MockConfigEntry(domain="solis_cloud_control", data={
        "api_key": "OTHERKEY", "api_token": "OTHERSECRET", "inverter_sn": "SOMEONEELSE"})
    other.add_to_hass(hass)
    cloud = MockConfigEntry(domain="solis_cloud_control", data={
        "api_key": "CCKEY", "api_token": "CCSECRET", "inverter_sn": "TESTSN0000000000"})
    cloud.add_to_hass(hass)
    with p1, p2:
        result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["data_schema"]({"scan_interval": 60})["copy_cloud_control_key"] is False
    result = await _options(hass, entry, {"copy_cloud_control_key": True})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert (entry.options["api_key_id"], entry.options["api_secret"]) == ("CCKEY", "CCSECRET")
    assert "copy_cloud_control_key" not in entry.options
    assert FakeOpenApi.made[0].secret == "CCSECRET"            # checked before it was kept
    assert entry.runtime_data.control.method == "slots"
    # A copy: Solis Cloud Control gone, the key stays.
    await hass.config_entries.async_remove(cloud.entry_id)
    await hass.config_entries.async_remove(other.entry_id)
    with p1, p2, _api_patch():
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.options["api_secret"] == "CCSECRET" and entry.runtime_data.control.method == "slots"


async def test_the_dashboard_is_built_again_only_when_a_version_builds_it_differently(
        hass: HomeAssistant) -> None:
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, "http", {})
    assert await async_setup_component(hass, "lovelace", {})
    entry = _entry()
    entry.add_to_hass(hass)
    p1, p2 = _full_patches()
    with p1, p2:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    lovelace = hass.data["lovelace"]
    dashboards = lovelace.dashboards if hasattr(lovelace, "dashboards") else lovelace["dashboards"]
    board = dashboards["solis-webcontrol"]
    built = await board.async_load(False)
    # A hand edit on one of its tabs, the same version: kept over a restart.
    edited = {**built, "views": [{**built["views"][0], "title": "Mine"}, *built["views"][1:]]}
    await board.async_save(edited)
    with p1, p2:
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
    assert (await board.async_load(False))["views"][0]["title"] == "Mine"
    # A version that builds it differently: built again.
    from homeassistant.helpers.storage import Store

    store = Store(hass, 1, "solis_webcontrol.dashboard")
    await store.async_save({**(await store.async_load()), "built": "an older version"})
    with p1, p2:
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
    assert (await board.async_load(False))["views"][0]["title"] != "Mine"
