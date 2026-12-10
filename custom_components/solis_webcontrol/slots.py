"""Battery control through the inverter's own time slots, written with the
official SolisCloud API (openapi.py).

Real-time Control (control.py) reached the inverter after 1 to 20 minutes,
or never, with nothing in the portal to tell (PROTOCOL.md, 2026-12-09 and
10). A charge slot written through the official API charged at the first
reading, within 40 seconds, and stopped within 4 minutes when it was
switched off (2026-12-10): the API writes the inverter's registers through
the data logger, and they can be read back at once.

The driver keeps to slot 6 (TOU v2, six charge and six discharge slots): its
charge slot and its discharge slot. Slots 1 to 5 are the owner's and are
never written. Slot 6 switched on by the owner when control first takes
over is a nak, and nothing is sent.

The contract's setpoint (W: + charge, − discharge, 0 hand back, a small
charge a hold) becomes:

* + W: charge slot 6 at W / the battery's voltage in whole amperes (at least
  1, at most the battery's charge limit), up to 100 % (or the inverter's
  max charge SoC), grid charging (storage mode bit 5) on; discharge slot 6
  off;
* below ``HOLD_BELOW_W``, EMS's 100 W token among them: charge slot 6 at
  0 A, grid charging as the owner had it (not yet seen live: README);
* − W: discharge slot 6 at |W| / the voltage, down to one above the
  inverter's over-discharge SoC (the lowest a slot takes); charge slot 6
  off, grid charging as the owner had it;
* 0: both of slot 6 off, their times 00:00-00:00, grid charging as the owner
  had it.

A slot runs from the inverter's clock (cid 56) a minute ago to an hour
ahead. It is written again after ``RENEW_S``, which moves its end, so when
the renewals stop (Home Assistant down) the slot runs out by itself within
the hour. A slot is a daily time, though: one left switched on would run at
the same time the next day. What the driver left on is therefore recorded
in Home Assistant's storage, and taken off again (or taken up with the
current setpoint) once the integration is back.

Order: a slot of the other kind off first, then current and SoC, then time,
then grid charging, the switch last. Everything written is read back; a
value that differs is a nak that names the register.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from .const import HOLD_BELOW_W, RENEW_S
from .control import (
    CONTROL_OFF,
    MISMATCH_S,
    NOT_DOING,
    OFFLINE,
    ControlRefused,
    Target,
    _asked,
    battery_verdict,
    is_hand_back,
    offline_reason,
)
from .openapi import InverterOffline, NoPermission, OpenApiError

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class Slot:
    switch: int
    time: int
    current: int
    soc: int


CHARGE_SLOT = Slot(switch=5921, time=5961, current=5963, soc=5933)        # charge slot 6
DISCHARGE_SLOT = Slot(switch=5927, time=5987, current=5986, soc=5984)     # discharge slot 6
#: The twelve slot switches, in the order of their bits in the inverter's
#: switch register (charge 1 to 6, discharge 1 to 6). A switch is written
#: with the whole register's old value as ``yuanzhi``.
SWITCHES = (5916, 5917, 5918, 5919, 5920, 5921, 5922, 5923, 5924, 5925, 5926, 5927)
STORAGE_MODE = 636
GRID_CHARGE_BIT = 5
CLOCK = 56
TOU_MODE = 6798
TOU_V2 = "43605"            # 0xAA55: six charge and six discharge slots
MAX_CHARGE_A = 7224
MAX_DISCHARGE_A = 7226
OVERDISCHARGE_SOC = 158
MAX_CHARGE_SOC = 7963
READ_CIDS = sorted({*SWITCHES, CHARGE_SLOT.time, CHARGE_SLOT.current, CHARGE_SLOT.soc,
                    DISCHARGE_SLOT.time, DISCHARGE_SLOT.current, DISCHARGE_SLOT.soc,
                    STORAGE_MODE, CLOCK, TOU_MODE, MAX_CHARGE_A, MAX_DISCHARGE_A,
                    OVERDISCHARGE_SOC, MAX_CHARGE_SOC})

IDLE_TIME = "00:00-00:00"
SLOT_MINUTES = 60
LEAD_MINUTES = 1
FULL_SOC = 100
#: How long after the last write the registers are read back.
READBACK_WAIT_S = 2
#: A failed resume after a restart is tried again after this long.
RETRY_S = 300

SLOT_TAKEN = ("slot 6 is switched on, and not by this integration: it is the slot battery control uses. "
              "Switch it off (or move what is in it to slots 1 to 5); nothing was sent")
NO_TOU_V2 = ("the inverter does not report six time slots (TOU v2, cid 6798 = {mode}); time-slot control needs "
             "them. Choose Real-time Control in Configure; nothing was sent")
STRATEGY_RUNS = ("SolisCloud's strategy {template} is running, and it writes the inverter's time slots itself. "
                 "Stop it first (switch Solis AI off); nothing was sent")
NO_VOLTAGE = "the battery's voltage is not known yet, so the current cannot be worked out; nothing was sent"
NO_FLOOR = "the inverter's over-discharge SoC could not be read, so no discharge is set; nothing was sent"
NO_CLOCK = "the inverter's clock (cid 56) could not be read ({value!r}); nothing was sent"
NO_STORAGE_MODE = "the inverter's storage mode (cid 636) could not be read ({value!r}); nothing was sent"
READBACK = "written, but the inverter reads back {cid} = {got!r}, not {want!r}"
API_FAILED = "the official SolisCloud API refused or did not answer: {err}"
NO_PERMISSION = "the API key may not do this ({err}); nothing more was sent"
HANDED_BACK = "control is off; slot 6 is off and the inverter runs its own mode"


def slot_window(clock: dt.datetime) -> str:
    """The slot's time from the inverter's clock: a minute ago to an hour
    ahead, as ``HH:MM-HH:MM``. It crosses midnight as the owner's own night
    slots do (23:30-00:31)."""
    start = clock - dt.timedelta(minutes=LEAD_MINUTES)
    end = clock + dt.timedelta(minutes=SLOT_MINUTES)
    return f"{start:%H:%M}-{end:%H:%M}"


def parse_clock(value: str | None) -> dt.datetime | None:
    try:
        return dt.datetime.strptime(str(value).strip(), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def _number(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def amperes(watts: float, volts: float, limit: float | None) -> int:
    """``watts`` at ``volts`` in whole amperes: at least 1, at most ``limit``."""
    amps = max(1, round(abs(watts) / volts))
    if limit is not None and limit >= 1:
        amps = min(amps, int(limit))
    return amps


def same(a: Any, b: Any) -> bool:
    """Whether two register values say the same ("5" and "5.0" do)."""
    x, y = _number(a), _number(b)
    if x is not None and y is not None:
        return abs(x - y) < 1e-6
    return str(a).strip() == str(b).strip()


def switch_mask(state: dict[int, str]) -> int:
    mask = 0
    for bit, cid in enumerate(SWITCHES):
        if same(state.get(cid), 1):
            mask |= 1 << bit
    return mask


def with_grid_bit(storage: str, on: bool) -> str:
    value = int(float(storage))
    value = value | (1 << GRID_CHARGE_BIT) if on else value & ~(1 << GRID_CHARGE_BIT)
    return str(value)


def grid_bit(storage: str | None) -> int | None:
    value = _number(storage)
    return None if value is None else (int(value) >> GRID_CHARGE_BIT) & 1


@dataclass(frozen=True)
class SlotCommand:
    target: Target
    amps: int


def slot_command(setpoint_w: float, *, volts: float | None, state: dict[int, str], telemetry: Any) -> SlotCommand:
    """What the setpoint asks of slot 6. Raises ControlRefused for what is
    missing to work it out."""
    if 0 < setpoint_w < HOLD_BELOW_W:
        return SlotCommand(Target("hold", 0.0, None, setpoint_w), 0)
    if not volts:
        raise ControlRefused(NO_VOLTAGE)
    if setpoint_w > 0:
        limit = _number(state.get(MAX_CHARGE_A)) or getattr(telemetry, "max_charge_current", None)
        amps = amperes(setpoint_w, volts, limit)
        top = _number(state.get(MAX_CHARGE_SOC))
        soc = int(min(FULL_SOC, top)) if top and top > 0 else FULL_SOC
        return SlotCommand(Target("charge", round(amps * volts / 1000, 1), soc, setpoint_w), amps)
    limit = _number(state.get(MAX_DISCHARGE_A)) or getattr(telemetry, "max_discharge_current", None)
    amps = amperes(setpoint_w, volts, limit)
    floor = _number(state.get(OVERDISCHARGE_SOC))
    if floor is None:
        floor = getattr(telemetry, "overdischarge_soc", None)
    if floor is None:
        raise ControlRefused(NO_FLOOR)
    # A slot's SoC must lie above the over-discharge SoC: 20 was kept at the
    # old 50 with no error (2026-12-10), and solis_cloud_control offers the
    # over-discharge SoC + 1 as the lowest.
    soc = min(FULL_SOC, int(floor) + 1)
    return SlotCommand(Target("discharge", round(amps * volts / 1000, 1), soc, setpoint_w), amps)


class SlotController:
    """The switch, the setpoint and the writes that make slot 6 say them.
    One write at a time. Same face as control.Controller."""

    method = "slots"

    def __init__(self, api: Any, *, saved: dict[str, Any] | None = None,
                 save: Callable[[dict[str, Any]], Awaitable[None]] | None = None) -> None:
        self._api = api
        self._save = save
        saved = saved or {}
        self._owned = bool(saved.get("owned"))            # slot 6 or bit 5 may be ours
        self._owner_grid_bit: int | None = saved.get("grid_bit")
        self._lock = asyncio.Lock()
        self._standing: SlotCommand | None = None
        self._last_write: dt.datetime | None = None
        self._window: str | None = None
        self._confirmed = False
        self._mismatch_since: dt.datetime | None = None
        self._waiting_online = False
        self._ready = False
        self._next_resume: dt.datetime | None = None
        self.enabled = False
        self.setpoint_w = 0.0
        self.grid_limit_w: float | None = None
        self.result = "idle"
        self.reason: str | None = None
        self.command: dict[str, Any] = {}

    # The coordinator's side

    def restore_on(self) -> None:
        self.enabled = True

    def mark_ready(self) -> None:
        """The platforms are up and the switch and setpoint restored: from
        the next poll a slot left from before a restart is dealt with."""
        self._ready = True

    def renewal_due(self, now: dt.datetime) -> bool:
        return (self.enabled and self._standing is not None and self._last_write is not None
                and now - self._last_write >= dt.timedelta(seconds=RENEW_S))

    def back_online(self, telemetry: Any, now: dt.datetime) -> bool:
        return self.enabled and self._waiting_online and offline_reason(telemetry, now) is None

    async def write(self, setpoint_w: float, *, telemetry: Any, now: dt.datetime) -> None:
        self.setpoint_w = setpoint_w
        if not self.enabled:
            if self.result != "nak" and not (self.reason or "").startswith(CONTROL_OFF):
                self._set("idle", CONTROL_OFF)
            return
        async with self._lock:
            await self._guarded(self._command(setpoint_w, telemetry=telemetry, now=now))

    async def release(self, *, telemetry: Any, now: dt.datetime) -> None:
        async with self._lock:
            self._waiting_online = False
            self._standing = None
            if not self._owned:
                self._set("idle", CONTROL_OFF)
                return
            await self._guarded(self._hand_back(now), off=True)

    async def settle(self, telemetry: Any, now: dt.datetime) -> None:
        """A poll: a slot left from before a restart is taken up or taken
        off; a standing command is watched against what the battery does."""
        if self._ready and self._owned and self._standing is None and not self._waiting_online:
            if self._next_resume is None or now >= self._next_resume:
                self._next_resume = now + dt.timedelta(seconds=RETRY_S)
                if self.enabled:
                    await self.write(self.setpoint_w, telemetry=telemetry, now=now)
                else:
                    await self.release(telemetry=telemetry, now=now)
                return
        async with self._lock:
            if self.enabled and self._standing is not None and self._confirmed:
                self._watch(telemetry)

    # The writes

    async def _guarded(self, work: Awaitable[None], *, off: bool = False) -> None:
        try:
            await work
        except ControlRefused as err:
            self._set("nak", str(err))
        except InverterOffline as err:
            self._waiting_online = not off
            self._set("nak", OFFLINE.format(why=f"the official API says so: {err}"))
        except NoPermission as err:
            self._set("nak", NO_PERMISSION.format(err=err))
        except OpenApiError as err:
            _LOGGER.warning("Battery control failed: %s", err)
            self._set("nak", API_FAILED.format(err=err))

    async def _read(self) -> dict[int, str]:
        return await self._api.read_batch(READ_CIDS)

    async def _command(self, setpoint_w: float, *, telemetry: Any, now: dt.datetime) -> None:
        if is_hand_back(setpoint_w):
            self._waiting_online = False
            await self._hand_back(now)
            return
        why = offline_reason(telemetry, now)
        if why is not None:
            self._waiting_online = True
            raise ControlRefused(OFFLINE.format(why=why))
        self._waiting_online = False
        template = getattr(telemetry, "strategy_template", None)
        if getattr(telemetry, "strategy_running", None) is True and template:
            raise ControlRefused(STRATEGY_RUNS.format(template=template))
        state = await self._read()
        if not same(state.get(TOU_MODE), TOU_V2):
            raise ControlRefused(NO_TOU_V2.format(mode=state.get(TOU_MODE)))
        if not self._owned and (same(state.get(CHARGE_SLOT.switch), 1) or same(state.get(DISCHARGE_SLOT.switch), 1)):
            raise ControlRefused(SLOT_TAKEN)
        cmd = slot_command(setpoint_w, volts=getattr(telemetry, "battery_voltage", None), state=state,
                           telemetry=telemetry)
        renewal = self._last_write is not None and now - self._last_write >= dt.timedelta(seconds=RENEW_S)
        standing = self._standing
        if (standing is not None and self._confirmed and not renewal
                and standing.target.action == cmd.target.action and standing.amps == cmd.amps):
            if self.result != "ack" and self._mismatch_since is None:
                self._set("ack", None)
            return
        clock = parse_clock(state.get(CLOCK))
        if clock is None:
            raise ControlRefused(NO_CLOCK.format(value=state.get(CLOCK)))
        if _number(state.get(STORAGE_MODE)) is None:
            raise ControlRefused(NO_STORAGE_MODE.format(value=state.get(STORAGE_MODE)))
        window = slot_window(clock)
        await self._take(state)
        self._set("pending", None)
        on, off = (DISCHARGE_SLOT, CHARGE_SLOT) if cmd.target.action == "discharge" else (CHARGE_SLOT, DISCHARGE_SLOT)
        grid_on = (cmd.target.action == "charge") or bool(self._owner_grid_bit)
        writes: list[tuple[int, str]] = [
            (off.switch, "0"),
            (on.current, str(cmd.amps)),
            (on.soc, str(cmd.target.soc if cmd.target.soc is not None else FULL_SOC)),
            (on.time, window),
            (STORAGE_MODE, with_grid_bit(state[STORAGE_MODE], grid_on)),
            (on.switch, "1"),
        ]
        await self._apply(state, writes)
        self._standing = cmd
        self._window = window
        self._last_write = now
        self._confirmed = True
        self._mismatch_since = None
        self._set("ack", None, {"action": cmd.target.action, "setpoint_w": setpoint_w, "amps": cmd.amps,
                                "kw": cmd.target.kw, "soc": cmd.target.soc, "slot": window,
                                "inverter_clock": clock.isoformat(), "at": now.isoformat()})

    async def _take(self, state: dict[int, str]) -> None:
        """Before the first write: what the owner had for grid charging,
        kept (in Home Assistant's storage) until it is put back."""
        if self._owned:
            return
        self._owner_grid_bit = grid_bit(state.get(STORAGE_MODE))
        self._owned = True
        await self._persist()

    async def _hand_back(self, now: dt.datetime) -> None:
        if not self._owned:
            self._standing = None
            self._set("ack", None, {"action": "return", "setpoint_w": 0.0, "sent": False})
            return
        self._set("pending", None)
        state = await self._read()
        writes: list[tuple[int, str]] = [
            (CHARGE_SLOT.switch, "0"), (DISCHARGE_SLOT.switch, "0"),
            (CHARGE_SLOT.time, IDLE_TIME), (DISCHARGE_SLOT.time, IDLE_TIME),
        ]
        if self._owner_grid_bit is not None and _number(state.get(STORAGE_MODE)) is not None:
            writes.append((STORAGE_MODE, with_grid_bit(state[STORAGE_MODE], bool(self._owner_grid_bit))))
        await self._apply(state, writes)
        self._standing = None
        self._window = None
        self._confirmed = False
        self._owned = False
        self._owner_grid_bit = None
        await self._persist()
        if self.enabled:
            self._set("ack", None, {"action": "return", "setpoint_w": 0.0, "sent": True, "at": now.isoformat()})
        else:
            self._set("idle", HANDED_BACK, {"action": "return", "setpoint_w": 0.0, "sent": True,
                                            "at": now.isoformat()})

    async def _apply(self, state: dict[int, str], writes: list[tuple[int, str]]) -> None:
        """Write what differs from ``state``, in order, then read it back."""
        written: dict[int, str] = {}
        for cid, value in writes:
            if same(state.get(cid), value):
                continue
            old = str(switch_mask(state)) if cid in SWITCHES else None
            await self._api.control(cid, value, old)
            state[cid] = value
            written[cid] = value
        if not written:
            return
        await asyncio.sleep(READBACK_WAIT_S)
        back = await self._api.read_batch(sorted(written))
        for cid, want in written.items():
            if not same(back.get(cid), want):
                raise ControlRefused(READBACK.format(cid=cid, got=back.get(cid), want=want))

    async def _persist(self) -> None:
        if self._save is not None:
            await self._save({"owned": self._owned, "grid_bit": self._owner_grid_bit})

    # The watch

    def _watch(self, telemetry: Any) -> None:
        """What the battery does against what slot 6 asks, on the portal's
        readings: a different thing for MISMATCH_S is a nak."""
        target = self._standing.target if self._standing else None
        verdict = battery_verdict(target, telemetry)
        measured_at = getattr(telemetry, "measured_at", None)
        if verdict is None or measured_at is None or self._last_write is None:
            return
        try:
            if measured_at < self._last_write:
                return
        except TypeError:
            return
        if verdict == "ok":
            self._mismatch_since = None
            if self.result != "ack":
                self._set("ack", None)
            return
        if self._mismatch_since is None or measured_at < self._mismatch_since:
            self._mismatch_since = measured_at
        held = (measured_at - self._mismatch_since).total_seconds()
        if held >= MISMATCH_S:
            self._set("nak", NOT_DOING.format(action=_asked(target), measured=verdict, minutes=int(held // 60)))

    def as_dict(self) -> dict[str, Any]:
        return {
            "method": self.method,
            "enabled": self.enabled,
            "setpoint_w": self.setpoint_w,
            "grid_limit_w": self.grid_limit_w,
            "result": self.result,
            "reason": self.reason,
            "command": self.command,
            "slot": self._window,
            "slot_6_ours": self._owned,
            "last_write": self._last_write.isoformat() if self._last_write else None,
        }

    def _set(self, result: str, reason: str | None, command: dict[str, Any] | None = None) -> None:
        self.result = result
        self.reason = reason
        if command is not None:
            self.command = command
