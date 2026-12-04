"""Battery control: what is planned, and above all what is never sent."""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pytest

from custom_components.solis_webcontrol import control as ctl
from custom_components.solis_webcontrol.client import PortalError

CIDS = ctl.CID_MAPS["tou_v2"]
NOW = dt.datetime(2026, 12, 5, 10, 3, 27)


def telemetry(**kw):
    base = dict(battery_voltage=400.0, max_charge_current=50.0, max_discharge_current=50.0,
                overdischarge_soc=20.0, storage_mode=33)
    base.update(kw)
    return SimpleNamespace(**base)


def idle_slots() -> dict[int, str]:
    return {CIDS.charge_switch: "0", CIDS.charge_time: "00:00-00:00", CIDS.charge_current: "0",
            CIDS.charge_soc: "100", CIDS.discharge_switch: "0", CIDS.discharge_time: "00:00-00:00",
            CIDS.discharge_current: "0", CIDS.discharge_soc: "20", CIDS.check_cid: "43605"}


class FakeClient:
    def __init__(self, current: dict[int, str] | None = None, fail_write: bool = False) -> None:
        self.current = dict(current if current is not None else idle_slots())
        self.reads = 0
        self.writes: list[tuple[int, str, str | None]] = []
        self.fail_write = fail_write

    async def read_cids(self, inverter_id, cids):
        self.reads += 1
        return {c: self.current[c] for c in cids if c in self.current}

    async def write_cid(self, inverter_id, cid, value, old=None):
        if self.fail_write:
            raise PortalError("refused")
        self.writes.append((cid, value, old))
        self.current[cid] = value


def test_window() -> None:
    assert ctl.window(NOW) == "10:03-10:13"
    assert ctl.window(dt.datetime(2026, 12, 5, 23, 55, 1)) == "23:55-23:59"   # never across midnight
    day = dt.datetime(2026, 12, 5, 12, 0)
    assert ctl.window_bounds("10:03-10:13", day)[0] == day.replace(hour=10, minute=3)
    assert ctl.window_bounds("00:00-00:00", day) is None


@pytest.mark.parametrize(("watts", "action", "amps"), [
    (0, "return", 0),
    (100, "hold", 0),        # EMS's hold token: a charge slot at 0 A
    (4000, "charge", 10),
    (40000, "charge", 50),   # clamped to the battery's limit
    (-2000, "discharge", 5),
    (-50, "discharge", 1),   # a discharge is never 0 A
])
def test_target(watts, action, amps) -> None:
    t = ctl.target_for(watts, voltage=400, max_charge_a=50, max_discharge_a=50)
    assert (t.action, t.current_a) == (action, amps)


def test_plan_clears_first_and_writes_the_window_last() -> None:
    current = idle_slots() | {CIDS.discharge_switch: "1", CIDS.discharge_time: "09:00-09:10",
                              CIDS.discharge_current: "5"}
    target = ctl.target_for(4000, voltage=400, max_charge_a=50, max_discharge_a=50)
    writes = ctl.plan_writes(ctl.desired_values(target, CIDS, now=NOW, floor_soc=20), current, CIDS)
    assert writes == [
        (CIDS.discharge_switch, "0", "1"),
        (CIDS.discharge_time, "00:00-00:00", "09:00-09:10"),
        (CIDS.charge_current, "10", "0"),
        (CIDS.discharge_current, "0", "5"),
        (CIDS.charge_time, "10:03-10:13", "00:00-00:00"),
        (CIDS.charge_switch, "1", "0"),
    ]


def test_answers_must_fit_the_map() -> None:
    ctl.check_answers(idle_slots(), CIDS)
    with pytest.raises(ctl.ControlRefused, match="does not answer"):
        ctl.check_answers({}, CIDS)
    with pytest.raises(ctl.ControlRefused, match="not a time window"):
        ctl.check_answers(idle_slots() | {CIDS.charge_time: "x"}, CIDS)
    with pytest.raises(ctl.ControlRefused, match="not a number"):
        ctl.check_answers(idle_slots() | {CIDS.charge_current: "abc"}, CIDS)
    with pytest.raises(ctl.ControlRefused, match="not 43605"):
        ctl.check_answers(idle_slots() | {CIDS.check_cid: "0"}, CIDS)        # not a TOU v2 inverter
    with pytest.raises(ctl.ControlRefused, match="not a slot switch"):
        ctl.check_answers(idle_slots() | {CIDS.charge_switch: "2"}, CIDS)


async def test_switch_off_sends_nothing() -> None:
    client = FakeClient()
    c = ctl.Controller(client, "1", "tou_v2")
    await c.write(-3000, telemetry=telemetry(), now=NOW)
    assert client.reads == 0 and client.writes == []
    assert c.result == "idle" and c.reason == ctl.CONTROL_OFF and c.setpoint_w == -3000


async def test_no_map_sends_nothing() -> None:
    client = FakeClient()
    c = ctl.Controller(client, "1", "none")
    c.enabled = True
    await c.write(3000, telemetry=telemetry(), now=NOW)
    assert client.reads == 0 and client.writes == []
    assert c.result == "nak" and "no control map" in c.reason


async def test_a_map_the_inverter_does_not_answer_sends_nothing() -> None:
    client = FakeClient(current={})
    c = ctl.Controller(client, "1", "tou_v2")
    c.enabled = True
    await c.write(3000, telemetry=telemetry(), now=NOW)
    assert client.writes == [] and c.result == "nak"


async def test_charge_is_refused_without_grid_charging() -> None:
    client = FakeClient()
    c = ctl.Controller(client, "1", "tou_v2")
    c.enabled = True
    await c.write(3000, telemetry=telemetry(storage_mode=1), now=NOW)
    assert client.writes == [] and "grid charging" in c.reason


async def test_discharge_then_hand_back() -> None:
    client = FakeClient()
    c = ctl.Controller(client, "1", "tou_v2")
    c.enabled = True
    await c.write(-2000, telemetry=telemetry(), now=NOW)
    assert c.result == "ack"
    assert client.current[CIDS.discharge_time] == "10:03-10:13"
    assert client.current[CIDS.discharge_switch] == "1" and client.current[CIDS.charge_switch] == "0"
    assert client.current[CIDS.discharge_current] == "5"
    assert client.current[CIDS.discharge_soc] == "20"
    await c.write(0, telemetry=telemetry(), now=NOW + dt.timedelta(minutes=5))
    assert client.current == idle_slots()
    assert c.command["action"] == "return"


async def test_same_command_twice_writes_only_the_window() -> None:
    client = FakeClient()
    c = ctl.Controller(client, "1", "tou_v2")
    c.enabled = True
    await c.write(-2000, telemetry=telemetry(), now=NOW)
    client.writes.clear()
    later = NOW + dt.timedelta(minutes=5)
    assert c.renewal_due(later)
    await c.write(-2000, telemetry=telemetry(), now=later)
    assert client.writes == [(CIDS.discharge_time, "10:08-10:18", "10:03-10:13")]


async def test_release_clears_only_after_a_write() -> None:
    client = FakeClient()
    c = ctl.Controller(client, "1", "tou_v2")
    c.enabled = True
    c.enabled = False
    await c.release(telemetry=telemetry(), now=NOW)
    assert client.reads == 0 and c.reason == ctl.CONTROL_OFF

    c.enabled = True
    await c.write(-2000, telemetry=telemetry(), now=NOW)
    c.enabled = False
    await c.release(telemetry=telemetry(), now=NOW)
    assert client.current == idle_slots() and c.reason == ctl.HANDED_BACK


async def test_restored_on_clears_when_turned_off() -> None:
    client = FakeClient(current=idle_slots() | {CIDS.charge_switch: "1", CIDS.charge_time: "03:00-03:10",
                                                CIDS.charge_current: "8"})
    c = ctl.Controller(client, "1", "tou_v2")
    c.restore_on()
    c.enabled = False
    await c.release(telemetry=telemetry(), now=NOW)
    assert client.current == idle_slots()


async def test_portal_refusal_is_a_nak_and_off_keeps_it() -> None:
    client = FakeClient(fail_write=True)
    c = ctl.Controller(client, "1", "tou_v2")
    c.enabled = True
    await c.write(-2000, telemetry=telemetry(), now=NOW)
    assert c.result == "nak" and "refused" in c.reason
    c.enabled = False
    await c.write(-2000, telemetry=telemetry(), now=NOW)
    assert c.result == "nak"


async def test_unknown_voltage_is_refused() -> None:
    client = FakeClient()
    c = ctl.Controller(client, "1", "tou_v2")
    c.enabled = True
    await c.write(-2000, telemetry=telemetry(battery_voltage=None), now=NOW)
    assert client.writes == [] and "voltage" in c.reason


async def test_hand_back_restores_the_owners_slot() -> None:
    owner = idle_slots() | {CIDS.charge_switch: "1", CIDS.charge_time: "02:00-05:00", CIDS.charge_current: "20",
                            CIDS.charge_soc: "80"}
    client = FakeClient(current=owner)
    c = ctl.Controller(client, "1", "tou_v2")
    c.enabled = True
    await c.write(-2000, telemetry=telemetry(), now=NOW)
    assert client.current[CIDS.charge_switch] == "0" and client.current[CIDS.discharge_switch] == "1"
    await c.write(0, telemetry=telemetry(), now=NOW + dt.timedelta(minutes=5))
    assert client.current == owner
    # Switching off afterwards changes nothing more.
    client.writes.clear()
    c.enabled = False
    await c.release(telemetry=telemetry(), now=NOW + dt.timedelta(minutes=6))
    assert client.writes == [] and client.current == owner


async def test_not_a_tou_v2_inverter_sends_nothing() -> None:
    client = FakeClient(current=idle_slots() | {CIDS.check_cid: "0"})
    c = ctl.Controller(client, "1", "tou_v2")
    c.enabled = True
    await c.write(-2000, telemetry=telemetry(), now=NOW)
    assert client.writes == [] and c.result == "nak" and "6798" in c.reason
