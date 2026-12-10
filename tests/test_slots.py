"""Battery control through slot 6: what is written, in what order, and what
is never touched."""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pytest

from custom_components.solis_webcontrol import slots as sl
from custom_components.solis_webcontrol.const import RENEW_S
from custom_components.solis_webcontrol.openapi import InverterOffline

NOW = dt.datetime(2026, 12, 10, 10, 6, 0, tzinfo=dt.timezone(dt.timedelta(hours=1)))
OWNER_SLOTS = (5916, 5917, 5918, 5919, 5920, 5922, 5923, 5924, 5925, 5926,     # switches 1 to 5
               5946, 5948, 5928, 5964, 5967, 5965)                             # slot 1's values


@pytest.fixture(autouse=True)
def _no_wait(monkeypatch):
    monkeypatch.setattr(sl, "READBACK_WAIT_S", 0)


def telemetry(**kw):
    base = dict(battery_voltage=413.0, max_charge_current=None, max_discharge_current=None, overdischarge_soc=20.0,
                strategy_running=False, strategy_template=None, state=1, logger_online=True,
                measured_at=NOW - dt.timedelta(minutes=1), battery_power=0.0, soc=50.0)
    base.update(kw)
    return SimpleNamespace(**base)


class FakeApi:
    """The inverter's registers as the official API reads and writes them."""

    def __init__(self, **regs) -> None:
        self.regs: dict[int, str] = {cid: "0" for cid in sl.SWITCHES}
        self.regs.update({5961: "00:00-00:00", 5963: "50", 5933: "50", 5987: "00:00-00:00", 5986: "50",
                          5984: "20", 636: "1", 56: "2026-12-10 10:06:00", 6798: "43605", 7224: "60",
                          7226: "60", 158: "20", 7963: "100", 5946: "01:00-05:00", 5948: "40", 5928: "90"})
        self.regs.update({int(k[1:]): v for k, v in regs.items()})
        self.writes: list[tuple[int, str, str | None]] = []
        self.reads = 0
        self.offline = False
        self.ignore: set[int] = set()

    async def read_batch(self, cids):
        if self.offline:
            raise InverterOffline("offline", "B0072")
        self.reads += 1
        return {c: self.regs[c] for c in cids if c in self.regs}

    async def control(self, cid, value, old=None):
        if self.offline:
            raise InverterOffline("offline", "B0072")
        self.writes.append((cid, value, old))
        if cid not in self.ignore:
            self.regs[cid] = value


def controller(api, **kw):
    saved: list[dict] = []

    async def save(data):
        saved.append(dict(data))

    c = sl.SlotController(api, save=save, **kw)
    c.enabled = True
    return c, saved


def test_amperes_and_window() -> None:
    assert sl.amperes(2000, 413, 60) == 5
    assert sl.amperes(-1000, 413, 60) == 2
    assert sl.amperes(150, 413, 60) == 1           # never 0 for a charge
    assert sl.amperes(50000, 413, 60) == 60        # the battery's limit
    assert sl.slot_window(dt.datetime(2026, 12, 10, 10, 6, 0)) == "10:05-11:06"
    assert sl.slot_window(dt.datetime(2026, 12, 10, 23, 40, 0)) == "23:39-00:40"
    assert sl.slot_window(dt.datetime(2026, 12, 11, 0, 0, 30)) == "23:59-01:00"


def test_grid_bit_touches_bit_5_only() -> None:
    assert sl.with_grid_bit("1", True) == "33"
    assert sl.with_grid_bit("35", False) == "3"
    assert sl.with_grid_bit("2083", True) == "2083"
    assert sl.grid_bit("33") == 1 and sl.grid_bit("1") == 0 and sl.grid_bit(None) is None


async def test_a_charge_writes_slot_6_in_order_and_reads_it_back() -> None:
    api = FakeApi()
    c, saved = controller(api)
    await c.write(2000, telemetry=telemetry(), now=NOW)
    assert c.result == "ack", c.reason
    assert [(cid, v) for cid, v, _ in api.writes] == [
        (5963, "5"), (5933, "100"), (5961, "10:05-11:06"), (636, "33"), (5921, "1")]
    # The switch carries the whole switch register's old value.
    assert api.writes[-1][2] == "0"
    assert saved[0] == {"owned": True, "grid_bit": 0}
    assert c.command["amps"] == 5 and c.command["slot"] == "10:05-11:06"
    assert api.reads == 2                                       # the state, then the read-back
    assert not any(cid in OWNER_SLOTS for cid, _, _ in api.writes)


async def test_the_switch_old_value_keeps_the_owners_slots() -> None:
    api = FakeApi(c5916="1", c5923="1")                         # owner: charge 1, discharge 2
    c, _ = controller(api)
    await c.write(2000, telemetry=telemetry(), now=NOW)
    assert api.writes[-1] == (5921, "1", str(1 | 1 << 7))


async def test_a_discharge_closes_the_charge_slot_first_and_puts_grid_charging_back() -> None:
    api = FakeApi()
    c, saved = controller(api)
    await c.write(2000, telemetry=telemetry(), now=NOW)
    api.writes.clear()
    await c.write(-1000, telemetry=telemetry(), now=NOW + dt.timedelta(minutes=5))
    assert c.result == "ack", c.reason
    assert [(cid, v) for cid, v, _ in api.writes] == [
        (5921, "0"), (5986, "2"), (5984, "21"), (5987, "10:05-11:06"), (636, "1"), (5927, "1")]
    assert c.command["soc"] == 21              # one above the over-discharge SoC (20), the lowest a slot takes


async def test_a_hold_is_the_charge_slot_at_0_A_with_grid_charging_as_the_owner_had_it() -> None:
    api = FakeApi(c636="33")                                    # the owner allows grid charging
    c, saved = controller(api)
    await c.write(100, telemetry=telemetry(), now=NOW)
    assert c.result == "ack", c.reason
    assert [(cid, v) for cid, v, _ in api.writes] == [(5963, "0"), (5933, "100"), (5961, "10:05-11:06"), (5921, "1")]
    assert saved[0]["grid_bit"] == 1


async def test_the_same_command_is_not_written_again_until_its_renewal() -> None:
    api = FakeApi()
    c, _ = controller(api)
    await c.write(2000, telemetry=telemetry(), now=NOW)
    api.writes.clear()
    await c.write(2100, telemetry=telemetry(), now=NOW + dt.timedelta(minutes=10))    # still 5 A
    assert api.writes == []
    later = NOW + dt.timedelta(seconds=RENEW_S)
    assert c.renewal_due(later)
    api.regs[56] = "2026-12-10 10:46:00"
    await c.write(2000, telemetry=telemetry(measured_at=later - dt.timedelta(minutes=1)), now=later)
    assert [(cid, v) for cid, v, _ in api.writes] == [(5961, "10:45-11:46")]          # only the time moves


async def test_hand_back_switches_slot_6_off_and_restores_the_owners_bit() -> None:
    api = FakeApi()
    c, saved = controller(api)
    await c.write(2000, telemetry=telemetry(), now=NOW)
    api.writes.clear()
    await c.write(0, telemetry=telemetry(), now=NOW + dt.timedelta(minutes=5))
    assert c.result == "ack" and c.command["sent"] is True
    assert [(cid, v) for cid, v, _ in api.writes] == [(5921, "0"), (5961, "00:00-00:00"), (636, "1")]
    assert saved[-1] == {"owned": False, "grid_bit": None}
    api.writes.clear()
    await c.write(0, telemetry=telemetry(), now=NOW + dt.timedelta(minutes=6))
    assert api.writes == [] and c.command["sent"] is False


async def test_slot_6_switched_on_by_the_owner_is_a_nak() -> None:
    api = FakeApi(c5921="1")
    c, saved = controller(api)
    await c.write(2000, telemetry=telemetry(), now=NOW)
    assert c.result == "nak" and "slot 6" in c.reason
    assert api.writes == [] and saved == []


async def test_without_six_slots_nothing_is_sent() -> None:
    api = FakeApi(c6798="0")
    c, _ = controller(api)
    await c.write(2000, telemetry=telemetry(), now=NOW)
    assert c.result == "nak" and "TOU v2" in c.reason and api.writes == []


async def test_a_running_portal_strategy_is_a_nak() -> None:
    api = FakeApi()
    c, _ = controller(api)
    await c.write(2000, telemetry=telemetry(strategy_running=True, strategy_template="ST001"), now=NOW)
    assert c.result == "nak" and "ST001" in c.reason and api.reads == 0


async def test_a_value_that_does_not_read_back_is_a_nak_naming_it() -> None:
    api = FakeApi()
    api.ignore = {5961}
    c, _ = controller(api)
    await c.write(2000, telemetry=telemetry(), now=NOW)
    assert c.result == "nak" and "5961" in c.reason


async def test_offline_nothing_is_written_and_it_is_sent_once_back() -> None:
    api = FakeApi()
    c, _ = controller(api)
    stale = telemetry(measured_at=NOW - dt.timedelta(hours=1))
    await c.write(2000, telemetry=stale, now=NOW)
    assert c.result == "nak" and api.reads == 0
    assert not c.back_online(stale, NOW)
    assert c.back_online(telemetry(), NOW)
    api.offline = True
    await c.write(2000, telemetry=telemetry(), now=NOW)
    assert c.result == "nak" and "offline" in c.reason and c.back_online(telemetry(), NOW)


async def test_no_voltage_no_charge() -> None:
    api = FakeApi()
    c, _ = controller(api)
    await c.write(2000, telemetry=telemetry(battery_voltage=None), now=NOW)
    assert c.result == "nak" and "voltage" in c.reason and api.writes == []


async def test_switch_off_hands_back_and_nothing_is_sent_when_none_was_ours() -> None:
    api = FakeApi()
    c, _ = controller(api)
    c.enabled = False
    await c.release(telemetry=telemetry(), now=NOW)
    assert api.reads == 0 and c.result == "idle"
    c.enabled = True
    await c.write(-2000, telemetry=telemetry(), now=NOW)
    c.enabled = False
    api.writes.clear()
    await c.release(telemetry=telemetry(), now=NOW)
    assert [(cid, v) for cid, v, _ in api.writes] == [(5927, "0"), (5987, "00:00-00:00")]
    assert c.result == "idle"


async def test_a_slot_left_before_a_restart_is_taken_off_or_taken_up() -> None:
    api = FakeApi(c5921="1", c5961="09:30-10:31", c636="33")
    # Switch off after the restart: taken off, grid charging back as it was.
    c, saved = controller(api, saved={"owned": True, "grid_bit": 0})
    c.enabled = False
    await c.settle(telemetry(), NOW)
    assert api.writes == []                                     # not before the platforms are up
    c.mark_ready()
    await c.settle(telemetry(), NOW)
    assert [(cid, v) for cid, v, _ in api.writes] == [(5921, "0"), (5961, "00:00-00:00"), (636, "1")]
    assert saved[-1]["owned"] is False
    # Switch on: written again with the restored setpoint.
    api = FakeApi(c5921="1", c5961="09:30-10:31", c636="33")
    c, _ = controller(api, saved={"owned": True, "grid_bit": 0})
    c.setpoint_w = 2000
    c.mark_ready()
    await c.settle(telemetry(), NOW)
    assert c.result == "ack" and api.regs[5961] == "10:05-11:06"


async def test_the_watch_naks_a_battery_that_does_not_follow() -> None:
    api = FakeApi()
    c, _ = controller(api)
    await c.write(2000, telemetry=telemetry(), now=NOW)
    for minutes in (2, 10, 18):
        await c.settle(telemetry(battery_power=0.0, measured_at=NOW + dt.timedelta(minutes=minutes)),
                       NOW + dt.timedelta(minutes=minutes))
    assert c.result == "nak" and "standing still" in c.reason
    await c.settle(telemetry(battery_power=-2000.0, measured_at=NOW + dt.timedelta(minutes=20)),
                   NOW + dt.timedelta(minutes=20))
    assert c.result == "ack"


async def test_an_unreadable_storage_mode_is_a_nak() -> None:
    api = FakeApi()
    del api.regs[636]
    c, saved = controller(api)
    await c.write(2000, telemetry=telemetry(), now=NOW)
    assert c.result == "nak" and "636" in c.reason and api.writes == [] and saved == []
