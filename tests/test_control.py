"""Battery control through Real-time Control: what is saved, and above all
what is never sent."""

from __future__ import annotations

import datetime as dt
import json
import pathlib
from types import SimpleNamespace

import pytest

from custom_components.solis_webcontrol import control as ctl
from custom_components.solis_webcontrol.client import PortalError
from custom_components.solis_webcontrol.const import DURATION_H, RENEW_S

NOW = dt.datetime(2026, 12, 5, 10, 3, 27)


@pytest.fixture(autouse=True)
def _no_wait(monkeypatch):
    monkeypatch.setattr(ctl, "CONFIRM_WAIT_S", 0)
    monkeypatch.setattr(ctl, "RESTART_WAIT_S", 0)
RULE = json.loads((pathlib.Path(__file__).parent / "fixtures" / "strategy_rule_realtime.json").read_text())["data"]
LIMITS = RULE["stationBatterySystemValidation"]


def telemetry(**kw):
    base = dict(overdischarge_soc=20.0, touscd_version=3, strategy_running=True, strategy_template="ST001")
    base.update(kw)
    return SimpleNamespace(**base)


class FakeClient:
    def __init__(self, *, strategies=None, rule=None, refuse=None, chosen="ST004", running=True,
                 save_takes=True, hidden=False) -> None:
        self.calls: list[tuple] = []
        # hidden: the station detail names no strategy (as from 2026-12-09);
        # the list marks the chosen one and the rule carries its hour.
        self.hidden = hidden
        self.hour = ("2026-12-05 10:03:00", "2026-12-05 11:03:00")
        self.chosen, self.running = chosen, running
        self.save_takes = save_takes
        self._strategies = strategies if strategies is not None else [
            {"strategyTemplateCode": "ST001", "strategyCode": "S001"},
            {"strategyTemplateCode": "ST004", "strategyCode": RULE["strategyCode"]}]
        self._rule = rule if rule is not None else RULE
        self.refuse = refuse

    async def strategies(self, station_id, touscd_version=""):
        self.calls.append(("strategies", station_id, touscd_version))
        if not self.hidden:
            return self._strategies
        return [{**s, "status": 1 if s["strategyTemplateCode"] == self.chosen else 0} for s in self._strategies]

    async def strategy_rule(self, station_id, strategy_code, touscd_version=""):
        self.calls.append(("rule", strategy_code))
        rule = json.loads(json.dumps(self._rule))
        if self.hidden:
            rule["startTime"], rule["endTime"] = self.hour
        return rule

    async def save_rule(self, station_id, body):
        self.calls.append(("save", body))
        if self.refuse:
            raise PortalError(self.refuse)
        if self.save_takes:      # as seen live: the save chooses and starts it
            self.chosen, self.running = body["strategyTemplateCode"], True

    async def set_strategy_running(self, station_id, running):
        self.calls.append(("running", running))
        self.running = running

    async def station_detail(self, station_id):
        if self.hidden:
            return {"smartEnergyConfig": {"strategyStatus": 0}}
        return {"smartEnergyConfig": {"currStrategyTemplateCode": self.chosen,
                                      "strategyStatus": 1 if self.running else 0}}

    def sent(self) -> list[tuple]:
        return [c for c in self.calls if c[0] in ("save", "running")]


def controller(client=None, *, enabled=True) -> tuple[ctl.Controller, FakeClient]:
    client = client or FakeClient()
    c = ctl.Controller(client, "1")
    c.enabled = enabled
    return c, client


# --- the setpoint, mapped ---------------------------------------------------

def test_the_sign_follows_the_contract() -> None:
    charge = ctl.target_for(3000, limits=LIMITS, floor_soc=20)
    discharge = ctl.target_for(-2500, limits=LIMITS, floor_soc=20)
    assert (charge.action, charge.kw, charge.soc) == ("charge", 3.0, 100)
    assert (discharge.action, discharge.kw, discharge.soc) == ("discharge", 2.5, 21)   # 20 is below the window's 21


def test_zero_hands_back_and_the_hold_token_stands_by() -> None:
    assert ctl.target_for(0, limits=LIMITS, floor_soc=20).action == "return"
    assert ctl.target_for(0.4, limits=LIMITS, floor_soc=20).action == "return"
    hold = ctl.target_for(100, limits=LIMITS, floor_soc=20)
    assert (hold.action, hold.kw, hold.soc) == ("hold", None, None)


def test_power_is_kept_within_the_plants_limits() -> None:
    assert ctl.target_for(40000, limits=LIMITS, floor_soc=20).kw == 12.0
    assert ctl.target_for(-40000, limits=LIMITS, floor_soc=20).kw == 12.0
    assert ctl.target_for(-30, limits=LIMITS, floor_soc=20).kw == 0.1
    assert ctl.target_for(-3000, limits=LIMITS, floor_soc=35).soc == 35


def test_the_body_is_the_rule_with_the_forms_fields() -> None:
    body = ctl.rule_body(RULE, ctl.target_for(-2500, limits=LIMITS, floor_soc=30), touscd_version=3)
    assert body["strategyTemplateCode"] == "ST004" and body["strategyCode"] == RULE["strategyCode"]
    assert body["touscdSwitch"] == 1 and body["powerUnit"] == 2 and body["touscdVersion"] == 3
    assert (body["actions"], body["kiloPower"], body["soc"], body["durationHour"]) == ("A002", 2.5, 30, DURATION_H)
    assert body["allowGridCharge"] == 0 and body["current"] == ""
    # the owner's export limit is kept as the rule has it
    assert (body["sendEnergyPowerLimitSwitch"], body["sendEnergyKiloPower"]) == (1, 17.0)
    assert body["stationGridValidation"] == RULE["stationGridValidation"]
    assert "minDischargeProtectionSoc" not in body
    hold = ctl.rule_body(RULE, ctl.target_for(100, limits=LIMITS, floor_soc=30), touscd_version=3)
    assert (hold["actions"], hold["kiloPower"], hold["soc"]) == ("A003", "", "")
    charge = ctl.rule_body(RULE, ctl.target_for(5000, limits=LIMITS, floor_soc=30), touscd_version=3)
    assert (charge["actions"], charge["allowGridCharge"]) == ("A001", 1)
    with pytest.raises(ValueError):
        ctl.rule_body(RULE, ctl.target_for(0, limits=LIMITS, floor_soc=30), touscd_version=3)


def test_the_reserved_soc_goes_with_its_switch_as_read() -> None:
    rule = {**RULE, "minDischargeProtectionSoc": 80,
            "batteryControlProperties": {"minDischargeProtectionSoc": 80, "dischargeProtectionSocRegSwitch": 0}}
    body = ctl.rule_body(rule, ctl.target_for(-1000, limits=LIMITS, floor_soc=20), touscd_version=2)
    assert (body["minDischargeProtectionSoc"], body["dischargeProtectionSocRegSwitch"]) == (80, 0)
    on = ctl.rule_body({**rule, "dischargeProtectionSocRegSwitch": 1},
                       ctl.target_for(-1000, limits=LIMITS, floor_soc=20), touscd_version=2)
    assert on["dischargeProtectionSocRegSwitch"] == 1
    # Neither the rule nor the battery settings say: left out, never sent as off.
    bare = ctl.rule_body({**RULE, "minDischargeProtectionSoc": 80},
                         ctl.target_for(-1000, limits=LIMITS, floor_soc=20), touscd_version=2)
    assert bare["minDischargeProtectionSoc"] == 80 and "dischargeProtectionSocRegSwitch" not in bare


def test_a_limit_the_rule_lacks_is_left_out_and_never_sent_as_off() -> None:
    # The recorded rule has the export limit and no import limit at all.
    assert "takeEnergyPowerLimitSwitch" not in RULE["noRuleEnergySetting"]
    for setpoint in (5000, 100, -2500):
        body = ctl.rule_body(RULE, ctl.target_for(setpoint, limits=LIMITS, floor_soc=30), touscd_version=3)
        assert (body["sendEnergyPowerLimitSwitch"], body["sendEnergyKiloPower"]) == (1, 17.0)
        assert "takeEnergyPowerLimitSwitch" not in body and "takeEnergyKiloPower" not in body
    off = {**RULE, "noRuleEnergySetting": {"sendEnergyPowerLimitSwitch": 0, "takeEnergyPowerLimitSwitch": 0}}
    body = ctl.rule_body(off, ctl.target_for(5000, limits=LIMITS, floor_soc=30), touscd_version=3)
    assert (body["sendEnergyPowerLimitSwitch"], body["takeEnergyPowerLimitSwitch"]) == (0, 0)
    assert "sendEnergyKiloPower" not in body and "takeEnergyKiloPower" not in body


def test_a_limit_that_is_on_without_its_power_refuses_the_command() -> None:
    rule = {**RULE, "noRuleEnergySetting": {"takeEnergyPowerLimitSwitch": 1}}
    with pytest.raises(ctl.ControlRefused, match="import limit is on"):
        ctl.rule_body(rule, ctl.target_for(5000, limits=LIMITS, floor_soc=30), touscd_version=3)


def test_a_discharge_without_the_over_discharge_soc_is_refused() -> None:
    with pytest.raises(ctl.ControlRefused, match="over-discharge SoC could not be read"):
        ctl.target_for(-2500, limits=LIMITS, floor_soc=None)
    # A charge, a hold and a hand-back do not need it.
    assert ctl.target_for(3000, limits=LIMITS, floor_soc=None).action == "charge"
    assert ctl.target_for(100, limits=LIMITS, floor_soc=None).action == "hold"
    assert ctl.target_for(0, limits=LIMITS, floor_soc=None).action == "return"


def test_within_the_rules_hour() -> None:
    rule = {"startTime": "2026-12-09 14:06:00", "endTime": "2026-12-09 15:06:00"}
    assert ctl.within_hour(rule, dt.datetime(2026, 12, 9, 14, 30)) is True
    assert ctl.within_hour(rule, dt.datetime(2026, 12, 9, 15, 6)) is False
    assert ctl.within_hour({}, dt.datetime(2026, 12, 9, 14, 30)) is None


async def test_a_plant_that_no_longer_names_its_strategy_is_read_from_the_list() -> None:
    client = FakeClient(hidden=True, chosen="ST001")
    c, _ = controller(client)
    hidden = telemetry(strategy_template=None, strategy_running=False)
    await c.write(-1000, telemetry=hidden, now=NOW)
    assert c.result == "ack"                     # the list marks ST004, inside its hour
    # the poll's telemetry names nothing either; the list still answers
    await c.settle(hidden, NOW + dt.timedelta(minutes=5))
    assert c.result == "ack"
    # handing back stops it, as it runs
    await c.write(0, telemetry=hidden, now=NOW + dt.timedelta(minutes=10))
    assert client.sent()[-1] == ("running", False)


async def test_past_its_hour_a_listed_real_time_control_does_not_run() -> None:
    client = FakeClient(hidden=True)
    client.hour = ("2026-12-05 08:00:00", "2026-12-05 09:00:00")
    c, _ = controller(client)
    c._may_stand = True
    await c.write(0, telemetry=telemetry(strategy_template=None, strategy_running=False), now=NOW)
    assert ("running", False) not in client.sent()


# --- what is sent, and when -------------------------------------------------

async def test_with_the_switch_off_nothing_is_read_or_sent() -> None:
    c, client = controller(enabled=False)
    await c.write(-3000, telemetry=telemetry(), now=NOW)
    assert client.calls == []
    assert c.result == "idle" and c.reason == ctl.CONTROL_OFF


async def test_a_discharge_without_a_floor_is_a_nak_and_nothing_is_sent() -> None:
    c, client = controller()
    await c.write(-3000, telemetry=telemetry(overdischarge_soc=None), now=NOW)
    assert client.sent() == []
    assert c.result == "nak" and c.reason == ctl.NO_FLOOR


async def test_a_setpoint_is_saved_once_and_not_again_within_the_deadband() -> None:
    c, client = controller()
    await c.write(3000, telemetry=telemetry(), now=NOW)
    assert c.result == "ack"
    saves = [x for x in client.calls if x[0] == "save"]
    assert len(saves) == 1 and saves[0][1]["actions"] == "A001"
    await c.write(3100, telemetry=telemetry(), now=NOW + dt.timedelta(seconds=30))
    assert len([x for x in client.calls if x[0] == "save"]) == 1
    await c.write(3500, telemetry=telemetry(), now=NOW + dt.timedelta(seconds=60))
    saves = [x for x in client.calls if x[0] == "save"]
    assert len(saves) == 2 and saves[1][1]["kiloPower"] == 3.5
    # the rule was read once
    assert len([x for x in client.calls if x[0] == "rule"]) == 1


async def test_a_new_action_is_saved_and_a_standing_one_renewed() -> None:
    c, client = controller()
    await c.write(-2000, telemetry=telemetry(), now=NOW)
    await c.write(100, telemetry=telemetry(), now=NOW + dt.timedelta(seconds=10))
    assert [x[1]["actions"] for x in client.calls if x[0] == "save"] == ["A002", "A003"]
    later = NOW + dt.timedelta(seconds=10 + RENEW_S)
    assert c.renewal_due(later)
    await c.write(100, telemetry=telemetry(), now=later)
    assert [x[1]["actions"] for x in client.calls if x[0] == "save"] == ["A002", "A003", "A003"]
    assert not c.renewal_due(later)


async def test_the_same_action_again_is_stopped_before_it_is_saved() -> None:
    """A save over a running command is held back by SolisCloud (live,
    2026-12-09): a renewal and a new power of the same action stop first."""
    c, client = controller()
    await c.write(3000, telemetry=telemetry(), now=NOW)
    await c.write(3500, telemetry=telemetry(), now=NOW + dt.timedelta(seconds=60))
    assert [x[0] if x[0] == "save" else x for x in client.sent()] == ["save", ("running", False), "save"]
    later = NOW + dt.timedelta(seconds=60 + RENEW_S)
    await c.write(3500, telemetry=telemetry(), now=later)
    assert [x[0] if x[0] == "save" else x for x in client.sent()][-2:] == [("running", False), "save"]
    assert c.result == "ack"


async def test_a_different_action_replaces_the_running_one_without_a_stop() -> None:
    c, client = controller()
    await c.write(-2000, telemetry=telemetry(), now=NOW)
    await c.write(100, telemetry=telemetry(), now=NOW + dt.timedelta(seconds=10))
    assert ("running", False) not in client.sent()


async def test_a_renewal_never_stops_the_owners_own_strategy() -> None:
    c, client = controller()
    await c.write(3000, telemetry=telemetry(), now=NOW)
    client.chosen = "ST001"                       # the owner chose Solis AI meanwhile
    await c.write(3000, telemetry=telemetry(), now=NOW + dt.timedelta(seconds=10 + RENEW_S))
    assert ("running", False) not in client.sent()


def _reading(at, power, soc=50.0):
    return telemetry(measured_at=at, battery_power=power, soc=soc)


async def test_a_held_back_save_that_runs_after_the_hand_back_is_reported() -> None:
    c, client = controller()
    await c.write(1000, telemetry=telemetry(), now=NOW)
    await c.write(0, telemetry=telemetry(), now=NOW + dt.timedelta(minutes=30))
    sent = list(client.sent())
    # self-use right after: nothing to say
    await c.settle(_reading(NOW + dt.timedelta(minutes=33), 1800.0), NOW + dt.timedelta(minutes=34))
    assert c.result == "ack" and not (c.reason or "").startswith("handed back")
    # charging at the last command's power again: reported, nothing sent
    await c.settle(_reading(NOW + dt.timedelta(minutes=38), -950.0), NOW + dt.timedelta(minutes=39))
    assert c.result == "nak" and c.reason.startswith("handed back, but the battery still does")
    assert client.sent() == sent
    # past the rule's hour it is forgotten
    await c.settle(_reading(NOW + dt.timedelta(minutes=61), 1800.0), NOW + dt.timedelta(minutes=61))
    assert c._handed_back is None and not (c.reason or "").startswith("handed back")


async def test_after_switching_off_a_held_back_save_is_reported_as_idle() -> None:
    c, client = controller()
    await c.write(-1000, telemetry=telemetry(), now=NOW)
    c.enabled = False
    await c.release(telemetry=telemetry(), now=NOW + dt.timedelta(minutes=5))
    await c.settle(_reading(NOW + dt.timedelta(minutes=12), 980.0), NOW + dt.timedelta(minutes=13))
    assert c.result == "idle" and c.reason.startswith("handed back, but")


async def test_zero_hands_back_only_what_was_saved() -> None:
    c, client = controller()
    await c.write(0, telemetry=telemetry(), now=NOW)
    assert client.sent() == [] and c.result == "ack"
    await c.write(-2000, telemetry=telemetry(), now=NOW)
    await c.write(0, telemetry=telemetry(), now=NOW + dt.timedelta(seconds=10))
    assert client.sent()[-1] == ("running", False)
    # the next command is only saved: the save starts it by itself
    await c.write(-2000, telemetry=telemetry(), now=NOW + dt.timedelta(seconds=20))
    assert [x[0] for x in client.sent()[-1:]] == ["save"] and c.result == "ack"


async def test_a_save_is_never_followed_by_a_start() -> None:
    """What went wrong live: a start sent right after the save started the
    default strategy, Solis AI."""
    c, client = controller(FakeClient(chosen="ST001", running=False))
    await c.write(100, telemetry=telemetry(strategy_running=False), now=NOW)
    assert [x[0] for x in client.sent()] == ["save"]
    assert c.result == "ack" and client.chosen == "ST004"


async def test_a_save_not_yet_taken_is_pending_then_acked_by_a_poll() -> None:
    client = FakeClient(chosen="ST001", running=False, save_takes=False)
    c, _ = controller(client)
    await c.write(100, telemetry=telemetry(), now=NOW)
    assert c.result == "pending" and c.reason == ctl.SAVED_WAITING
    # the same setpoint asks the plant again, sends nothing
    await c.write(100, telemetry=telemetry(), now=NOW + dt.timedelta(seconds=30))
    assert [x[0] for x in client.sent()] == ["save"] and c.result == "pending"
    await c.settle(telemetry(strategy_template="ST004", strategy_running=True), NOW + dt.timedelta(seconds=60))
    assert c.result == "ack"
    assert [x[0] for x in client.sent()] == ["save"]


async def test_a_save_that_never_takes_is_a_nak_and_nothing_is_started() -> None:
    client = FakeClient(chosen="ST001", running=False, save_takes=False)
    c, _ = controller(client)
    await c.write(100, telemetry=telemetry(), now=NOW)
    later = NOW + dt.timedelta(seconds=ctl.SAVE_SETTLE_S + 1)
    await c.settle(telemetry(strategy_template="ST001", strategy_running=False), later)
    assert c.result == "nak" and "ST001" in c.reason
    # neither a setpoint of 0 nor the switch going off stops the owner's strategy
    await c.write(0, telemetry=telemetry(), now=later)
    c.enabled = False
    await c.release(telemetry=telemetry(), now=later)
    assert [x[0] for x in client.sent()] == ["save"]


async def test_handed_back_before_it_took_it_is_stopped_if_it_starts() -> None:
    client = FakeClient(chosen="ST001", running=False, save_takes=False)
    c, _ = controller(client)
    await c.write(-2000, telemetry=telemetry(), now=NOW)
    await c.write(0, telemetry=telemetry(), now=NOW + dt.timedelta(seconds=5))
    assert [x[0] for x in client.sent()] == ["save"]
    # the portal starts it after all: the next poll stops it
    await c.settle(telemetry(strategy_template="ST004", strategy_running=True), NOW + dt.timedelta(seconds=60))
    assert client.sent()[-1] == ("running", False)
    # and only once
    await c.settle(telemetry(strategy_template="ST004", strategy_running=True), NOW + dt.timedelta(seconds=120))
    assert [x[0] for x in client.sent()] == ["save", "running"]


async def test_switching_off_hands_back_and_nothing_when_nothing_was_saved() -> None:
    c, client = controller()
    c.enabled = False
    await c.release(telemetry=telemetry(), now=NOW)
    assert client.sent() == []
    c.enabled = True
    await c.write(-2000, telemetry=telemetry(), now=NOW)
    c.enabled = False
    await c.release(telemetry=telemetry(), now=NOW)
    assert client.sent()[-1] == ("running", False)
    assert c.reason == ctl.HANDED_BACK


async def test_after_a_restart_switching_off_hands_back_only_real_time_control() -> None:
    c, client = controller(enabled=False)
    c.restore_on()
    c.enabled = False
    await c.release(telemetry=telemetry(), now=NOW)
    assert client.sent() == [("running", False)]
    c, client = controller(FakeClient(chosen="ST001"), enabled=False)
    c.restore_on()
    c.enabled = False
    await c.release(telemetry=telemetry(), now=NOW)
    assert client.sent() == []


async def test_a_plant_without_real_time_control_is_refused_and_nothing_is_sent() -> None:
    c, client = controller(FakeClient(strategies=[{"strategyTemplateCode": "ST001", "strategyCode": "S001"}]))
    await c.write(-2000, telemetry=telemetry(), now=NOW)
    assert client.sent() == [] and c.result == "nak" and "ST004" in c.reason


async def test_a_rule_without_standby_or_in_current_is_refused() -> None:
    rule = dict(RULE, realTimeActions=RULE["realTimeActions"][:2], deviceActionVos=[])
    c, client = controller(FakeClient(rule=rule))
    await c.write(-2000, telemetry=telemetry(), now=NOW)
    assert client.sent() == [] and c.result == "nak"
    c, client = controller(FakeClient(rule=dict(RULE, cdcParamType="current")))
    await c.write(-2000, telemetry=telemetry(), now=NOW)
    assert client.sent() == [] and c.result == "nak"


async def test_a_refusal_is_a_nak_and_the_next_setpoint_tries_again() -> None:
    c, client = controller(FakeClient(refuse="not allowed"))
    await c.write(-2000, telemetry=telemetry(), now=NOW)
    assert c.result == "nak" and "not allowed" in c.reason
    client.refuse = None
    await c.write(-2000, telemetry=telemetry(), now=NOW + dt.timedelta(seconds=10))
    assert c.result == "ack"


# --- the watch over a confirmed command (0.5.0) ------------------------------

def running(**kw):
    """A poll of a plant running Real-time Control."""
    return telemetry(strategy_template="ST004", strategy_running=True, **kw)


def at(minutes: float) -> dt.datetime:
    return NOW + dt.timedelta(minutes=minutes)


async def _charging() -> tuple[ctl.Controller, FakeClient]:
    c, client = controller()
    await c.write(3000, telemetry=telemetry(), now=NOW)
    assert c.result == "ack" and c._standing.action == "charge"
    return c, client


async def test_solis_ai_taking_the_plant_over_is_a_nak_that_says_so_and_sends_nothing() -> None:
    """The owner (or Solis AI's own rule) chose Solis AI after the command
    took: the following sensor says so on the next poll, and the plant is
    not fought over before the command's renewal."""
    c, client = await _charging()
    await c.settle(telemetry(strategy_template="ST001", strategy_running=True), at(5))
    assert c.result == "nak" and "ST001" in c.reason and "took the plant over" in c.reason
    # EMS writing the same setpoint again neither saves nor clears the reason
    await c.write(3000, telemetry=telemetry(strategy_template="ST001"), now=at(6))
    await c.settle(telemetry(strategy_template="ST001", strategy_running=True), at(10))
    assert c.result == "nak" and "took the plant over" in c.reason
    assert [x[0] for x in client.sent()] == ["save"]
    # Real-time Control back (the renewal, or the owner): ack again
    await c.settle(running(), at(12))
    assert c.result == "ack"


async def test_real_time_control_stopped_is_a_nak() -> None:
    c, _ = await _charging()
    await c.settle(telemetry(strategy_template="", strategy_running=False), at(61))
    assert c.result == "nak" and c.reason.startswith("Real-time Control stopped")


async def test_a_battery_standing_still_while_asked_to_charge_is_a_nak_after_fifteen_minutes() -> None:
    """The plant runs Real-time Control but the battery stands by: the
    readings must say so for MISMATCH_S before it is a nak, a reading
    from before the save counts for nothing, and a battery that does it
    again is acked."""
    c, _ = await _charging()
    idle = dict(battery_power=0.0, soc=50.0)
    await c.settle(running(measured_at=at(-3), **idle), at(1))          # before the save
    assert c.result == "ack" and c._mismatch_since is None
    for minute in (2, 7, 12):
        await c.settle(running(measured_at=at(minute), **idle), at(minute + 1))
        assert c.result == "ack"
    await c.settle(running(measured_at=at(17), **idle), at(18))
    assert c.result == "nak"
    assert c.reason == ("Real-time Control runs, but the battery does not do it: asked to charge at "
                        "3 kW, measured standing still for 15 min")
    await c.settle(running(measured_at=at(22), battery_power=-2900.0, soc=52.0), at(23))
    assert c.result == "ack" and c.reason is None


async def test_what_each_command_expects_of_the_battery() -> None:
    charge = ctl.Target("charge", 3.0, 100, 3000)
    discharge = ctl.Target("discharge", 2.0, 20, -2000)
    hold = ctl.Target("hold", None, None, 100)
    reading = lambda p, soc=50.0: SimpleNamespace(battery_power=p, soc=soc)  # noqa: E731
    assert ctl.battery_verdict(charge, reading(-2900)) == "ok"
    assert ctl.battery_verdict(charge, reading(800)) == "discharging at 800 W"
    assert ctl.battery_verdict(charge, reading(0, soc=99)) is None          # full: cannot tell
    assert ctl.battery_verdict(discharge, reading(1900)) == "ok"
    assert ctl.battery_verdict(discharge, reading(-1200)) == "charging at 1200 W"
    assert ctl.battery_verdict(discharge, reading(0, soc=21)) is None       # at its floor
    assert ctl.battery_verdict(hold, reading(150)) == "ok"
    assert ctl.battery_verdict(hold, reading(-2500)) == "charging at 2500 W"
    assert ctl.battery_verdict(hold, reading(None)) is None
    assert ctl.battery_verdict(None, reading(0)) is None


async def test_a_new_command_starts_the_watch_afresh() -> None:
    c, _ = await _charging()
    idle = dict(battery_power=0.0, soc=50.0)
    for minute in (2, 7, 12, 17):
        await c.settle(running(measured_at=at(minute), **idle), at(minute + 1))
    assert c.result == "nak"
    await c.write(-2000, telemetry=telemetry(), now=at(20))
    assert c.result == "ack" and c._mismatch_since is None


# --- offline: nothing is saved that could start later ----------------------

AWARE = dt.datetime(2026, 12, 10, 0, 20, tzinfo=dt.timezone.utc)


def test_offline_reason():
    fresh = AWARE - dt.timedelta(minutes=5)
    assert ctl.offline_reason(None, AWARE) is None
    assert ctl.offline_reason(telemetry(state=1, logger_online=True, measured_at=fresh), AWARE) is None
    assert ctl.offline_reason(telemetry(state=2), AWARE) == "the portal says offline"
    assert ctl.offline_reason(telemetry(logger_online=False), AWARE) == "the data logger is not connected"
    old = AWARE - dt.timedelta(minutes=55)
    assert ctl.offline_reason(telemetry(measured_at=old), AWARE) == "no reading since 23:25"
    # Unknown counts as online, a naive time too.
    assert ctl.offline_reason(telemetry(measured_at=old.replace(tzinfo=None)), AWARE) is None


async def test_an_offline_plant_gets_no_save_and_is_sent_to_once_it_reports():
    client = FakeClient()
    c = ctl.Controller(client, "st")
    c.enabled = True
    dark = telemetry(logger_online=False)
    await c.write(-1000, telemetry=dark, now=NOW)
    assert c.result == "nak" and "offline" in c.reason
    assert not [call for call in client.calls if call[0] == "save"]
    assert c.back_online(dark, NOW) is False
    back = telemetry(logger_online=True)
    assert c.back_online(back, NOW) is True
    await c.write(-1000, telemetry=back, now=NOW)
    assert [call for call in client.calls if call[0] == "save"]
    assert c.back_online(back, NOW) is False


async def test_handing_back_is_still_sent_while_offline():
    client = FakeClient()
    c = ctl.Controller(client, "st")
    c.enabled = True
    await c.write(-1000, telemetry=telemetry(), now=NOW)
    await c.write(0, telemetry=telemetry(state=2), now=NOW)
    assert c.result != "nak"
    assert client.calls[-1] == ("running", False)
