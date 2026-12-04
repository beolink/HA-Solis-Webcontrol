"""Battery control: the EMS inverter contract's setpoint, written as a
time-of-use slot through the portal's remote control.

SolisCloud has no "charge at this power now" command. What it has is the
inverter's time-of-use slots: a charge slot and a discharge slot, each a
time window ("HH:MM-HH:MM") with a battery current in A and a SOC limit. So a
command is slot 1 set to a short window from now:

* + W (charge): the charge slot from now for ``WINDOW_S``, current W / battery
  voltage, up to 100 % SOC; the discharge slot is cleared.
* a hold (a charge below half an ampere, EMS's 100 W token among them): the
  charge slot with 0 A, which keeps the battery from discharging into the
  house while the slot runs.
* − W (discharge): the discharge slot from now, current |W| / voltage, down to
  the owner's over-discharge SOC; the charge slot is cleared.
* 0: slot 1 goes back to what the owner had in it before the first command
  (switches, windows, currents, SOCs), or, when that is not known (after a
  restart), both halves are switched off and cleared ("00:00-00:00", 0 A).

Slot 1 belongs to the driver while control is on. Each half of a slot has its
own on/off cid ("1"/"0"), which the driver sets along with the window.

A window ends by itself, so when the renewals stop (Home Assistant down, the
link gone) the inverter goes back to its own mode within ``WINDOW_S``: the
dead man's grip. But a slot repeats every day at the same time until it is
cleared, which is why every hand-back clears it, and EMS's 0 on every tick
clears whatever is left while control is on. A slot left behind when Home
Assistant stops for good repeats daily until someone clears it (README: risks).

Three gates before anything is written: the switch (off by default; off,
nothing is built or sent), a control map chosen in the options (``none`` by
default) and a read of that map's cids that answers like the map says, which
for the six-slot map includes cid 6798 answering 43605 (0xAA55), the way
mkuthan/solis-cloud-control tells a TOU v2 inverter. The
storage mode (cid 636) is never written: grid charging must be allowed in the
owner's mode, and a charge command is refused while it is not.

None of this has been run against a real inverter (README).
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import re
from dataclasses import dataclass
from typing import Any

from .client import PortalError, SolisTransport
from .const import CID_MAP_TOU_V2, REFRESH_S, WINDOW_S

_LOGGER = logging.getLogger(__name__)

CLEARED = "00:00-00:00"
HOLD_BELOW_A = 0.5
FULL_SOC = 100
STORAGE_MODE_CID = 636
GRID_CHARGE_BIT = 5          # 32 in cid 636: "grid charging allowed" (HMI 4B00 table)

CONTROL_OFF = "control is off"
HANDED_BACK = "control is off; slot 1 is handed back"
ON, OFF = "1", "0"

_TIME_RE = re.compile(r"^\d{1,2}:\d{2}-\d{1,2}:\d{2}$")


class ControlRefused(Exception):
    """Nothing was sent, or the portal refused it. The message is what the
    entities show."""


@dataclass(frozen=True)
class CidMap:
    """The cids of time-of-use slot 1, and the cid that tells the map is the
    inverter's (``check_cid`` must answer ``check_value``)."""

    charge_switch: int
    charge_time: int
    charge_current: int
    charge_soc: int
    discharge_switch: int
    discharge_time: int
    discharge_current: int
    discharge_soc: int
    check_cid: int
    check_value: str

    @property
    def slot(self) -> list[int]:
        return [self.charge_switch, self.charge_time, self.charge_current, self.charge_soc,
                self.discharge_switch, self.discharge_time, self.discharge_current, self.discharge_soc]

    @property
    def all(self) -> list[int]:
        return [*self.slot, self.check_cid]

    @property
    def times(self) -> set[int]:
        return {self.charge_time, self.discharge_time}

    @property
    def switches(self) -> set[int]:
        return {self.charge_switch, self.discharge_switch}


# HMI 4B00 and later: six slots, one cid per value (hultenvp/solis-sensor,
# mkuthan/solis-cloud-control). Slot 1 only.
CID_MAPS: dict[str, CidMap] = {
    CID_MAP_TOU_V2: CidMap(charge_switch=5916, charge_time=5946, charge_current=5948, charge_soc=5928,
                           discharge_switch=5922, discharge_time=5964, discharge_current=5967,
                           discharge_soc=5965, check_cid=6798, check_value="43605"),
}


def is_hand_back(setpoint_w: float) -> bool:
    return round(setpoint_w) == 0


def window(now: dt.datetime) -> str:
    """'HH:MM-HH:MM' from this minute for WINDOW_S, in the inverter's local
    time. A window that would cross midnight ends at 23:59; the next renewal
    starts the new day's."""
    start = now.replace(second=0, microsecond=0)
    end = start + dt.timedelta(seconds=WINDOW_S)
    if end.date() != start.date():
        end = start.replace(hour=23, minute=59)
    return f"{start:%H:%M}-{end:%H:%M}"


def window_bounds(value: str, day: dt.datetime) -> tuple[dt.datetime, dt.datetime] | None:
    """A slot's window on the day of ``day``; None for a cleared or unreadable one."""
    if not _TIME_RE.match(value or "") or value == CLEARED:
        return None
    a, b = value.split("-")
    try:
        h1, m1 = (int(x) for x in a.split(":"))
        h2, m2 = (int(x) for x in b.split(":"))
        start = day.replace(hour=h1, minute=m1, second=0, microsecond=0)
        end = day.replace(hour=h2, minute=m2, second=0, microsecond=0)
    except ValueError:
        return None
    return start, end


@dataclass(frozen=True)
class Target:
    action: str        # charge, hold, discharge or return
    current_a: int
    setpoint_w: float


def target_for(setpoint_w: float, *, voltage: float, max_charge_a: float, max_discharge_a: float) -> Target:
    if is_hand_back(setpoint_w):
        return Target("return", 0, 0.0)
    amps = abs(setpoint_w) / voltage
    if setpoint_w > 0:
        if amps < HOLD_BELOW_A:
            return Target("hold", 0, setpoint_w)
        return Target("charge", int(round(min(amps, max_charge_a))), setpoint_w)
    return Target("discharge", max(1, int(round(min(amps, max_discharge_a)))), setpoint_w)


def desired_values(target: Target, cids: CidMap, *, now: dt.datetime, floor_soc: float,
                   owner: dict[int, str] | None = None) -> dict[int, str]:
    """What every cid of slot 1 should say for ``target``. A hand-back gives
    the owner's slot back when it is known."""
    if target.action == "return" and owner:
        return {cid: owner[cid] for cid in cids.slot if cid in owner}
    slot = window(now)
    charge = target.action in ("charge", "hold")
    discharge = target.action == "discharge"
    return {
        cids.charge_switch: ON if charge else OFF,
        cids.discharge_switch: ON if discharge else OFF,
        cids.charge_time: slot if charge else CLEARED,
        cids.charge_current: str(target.current_a if charge else 0),
        cids.charge_soc: str(FULL_SOC),
        cids.discharge_time: slot if discharge else CLEARED,
        cids.discharge_current: str(target.current_a if discharge else 0),
        cids.discharge_soc: str(int(round(floor_soc))),
    }


def plan_writes(desired: dict[int, str], current: dict[int, str], cids: CidMap) -> list[tuple[int, str, str | None]]:
    """The writes that take ``current`` to ``desired``, as (cid, value, old).
    Switching off goes first, so the two halves never run at the same time;
    then windows that are cleared, currents and SOCs, the new windows, and
    switching on last, so a half never starts with an old current."""
    changes = [(cid, value, current.get(cid)) for cid, value in desired.items() if current.get(cid) != value]

    def order(item: tuple[int, str, str | None]) -> tuple[int, int]:
        cid, value, _old = item
        if cid in cids.switches:
            return (0 if value == OFF else 4, cid)
        if cid in cids.times:
            return (1 if value == CLEARED else 3, cid)
        return (2, cid)

    return sorted(changes, key=order)


def check_answers(current: dict[int, str], cids: CidMap) -> None:
    """The map is the inverter's only if every cid answers in its format."""
    missing = [c for c in cids.all if c not in current]
    if missing:
        raise ControlRefused(f"the inverter does not answer cids {missing}; the control map does not fit it")
    if str(current[cids.check_cid]).strip() != cids.check_value:
        raise ControlRefused(f"cid {cids.check_cid} answered {current[cids.check_cid]!r}, not "
                             f"{cids.check_value}; the control map does not fit this inverter")
    for cid in cids.switches:
        if current[cid] not in (ON, OFF):
            raise ControlRefused(f"cid {cid} answered {current[cid]!r}, not a slot switch")
    for cid in cids.times:
        if not _TIME_RE.match(current[cid] or ""):
            raise ControlRefused(f"cid {cid} answered {current[cid]!r}, not a time window")
    for cid in set(cids.slot) - cids.times - cids.switches:
        try:
            float(current[cid])
        except (TypeError, ValueError) as err:
            raise ControlRefused(f"cid {cid} answered {current[cid]!r}, not a number") from err


def grid_charge_allowed(storage_mode: int | None) -> bool | None:
    if storage_mode is None:
        return None
    return bool(storage_mode >> GRID_CHARGE_BIT & 1)


class Controller:
    """The switch, the setpoint and the writes that make the inverter's slot 1
    say them. One write at a time."""

    def __init__(self, client: SolisTransport, inverter_id: str, cid_map: str) -> None:
        self._client = client
        self._inverter_id = inverter_id
        self.cids = CID_MAPS.get(cid_map)
        self.cid_map = cid_map
        self._lock = asyncio.Lock()
        self._last_write: dt.datetime | None = None
        self._wrote_since_enable = False
        self._owner_slot: dict[int, str] | None = None   # slot 1 before the first command
        self.enabled = False
        self.setpoint_w = 0.0
        self.grid_limit_w: float | None = None   # kept and reported, never sent
        self.result = "idle"                     # idle, pending, ack or nak
        self.reason: str | None = None
        self.command: dict[str, Any] = {}

    def restore_on(self) -> None:
        """The switch comes back on after a restart. A command written before
        it may still stand, so turning the switch off clears the slot."""
        self.enabled = True
        self._wrote_since_enable = True
        self._owner_slot = None

    def renewal_due(self, now: dt.datetime) -> bool:
        return (self.enabled and not is_hand_back(self.setpoint_w) and self._last_write is not None
                and now - self._last_write >= dt.timedelta(seconds=REFRESH_S))

    async def write(self, setpoint_w: float, *, telemetry: Any, now: dt.datetime) -> None:
        """Make slot 1 say what ``setpoint_w`` asks, or say why not. With the
        switch off nothing is built or sent."""
        self.setpoint_w = setpoint_w
        if not self.enabled:
            _LOGGER.debug("control disabled — command suppressed")
            # A failed hand-back stays a nak; a good one keeps its words.
            if self.result != "nak" and not (self.reason or "").startswith(CONTROL_OFF):
                self._set("idle", CONTROL_OFF)
            return
        async with self._lock:
            self._last_write = now
            self._set("pending", None)
            try:
                command = await self._apply(setpoint_w, telemetry=telemetry, now=now)
            except ControlRefused as err:
                self._set("nak", str(err))
            except PortalError as err:
                _LOGGER.warning("Battery control write failed: %s", err)
                self._set("nak", f"the portal refused or did not answer: {err}")
            else:
                self._wrote_since_enable = self._wrote_since_enable or bool(command.get("writes"))
                self._set("ack", None, command)

    async def release(self, *, telemetry: Any, now: dt.datetime) -> None:
        """The switch went off: clear slot 1 at once if a command of the
        driver's may stand. Nothing is sent when none was ever written."""
        async with self._lock:
            if not self._wrote_since_enable:
                self._set("idle", CONTROL_OFF)
                return
            try:
                command = await self._apply(0.0, telemetry=telemetry, now=now)
            except (ControlRefused, PortalError) as err:
                self._set("nak", f"handing back failed: {err}")
                return
            self._wrote_since_enable = False
            self._owner_slot = None
            self._set("idle", HANDED_BACK, command)

    async def _apply(self, setpoint_w: float, *, telemetry: Any, now: dt.datetime) -> dict[str, Any]:
        cids = self._check_map()
        current = await self._client.read_cids(self._inverter_id, cids.all)
        check_answers(current, cids)
        voltage = getattr(telemetry, "battery_voltage", None)
        if not voltage or voltage <= 0:
            raise ControlRefused("the battery voltage is not known yet")
        target = target_for(
            setpoint_w, voltage=voltage,
            max_charge_a=getattr(telemetry, "max_charge_current", None) or 0,
            max_discharge_a=getattr(telemetry, "max_discharge_current", None) or 0)
        if target.action == "charge" and grid_charge_allowed(getattr(telemetry, "storage_mode", None)) is False:
            raise ControlRefused("the storage mode does not allow grid charging; set it in the portal")
        floor = getattr(telemetry, "overdischarge_soc", None)
        if floor is None:
            floor = float(current[cids.discharge_soc])
        if self._owner_slot is None and not self._wrote_since_enable:
            self._owner_slot = {cid: current[cid] for cid in cids.slot}
        desired = desired_values(target, cids, now=now, floor_soc=floor, owner=self._owner_slot)
        writes = plan_writes(desired, current, cids)
        for cid, value, old in writes:
            await self._client.write_cid(self._inverter_id, cid, value, old)
        return {
            "action": target.action,
            "setpoint_w": setpoint_w,
            "current_a": target.current_a,
            "window": desired[cids.charge_time] if target.action in ("charge", "hold")
            else desired[cids.discharge_time] if target.action == "discharge" else None,
            "writes": [{"cid": c, "value": v} for c, v, _o in writes],
        }

    def _check_map(self) -> CidMap:
        if self.cids is None:
            raise ControlRefused("no control map is chosen for this inverter (options); nothing was sent")
        return self.cids

    def as_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "cid_map": self.cid_map,
            "setpoint_w": self.setpoint_w,
            "grid_limit_w": self.grid_limit_w,
            "result": self.result,
            "reason": self.reason,
            "command": self.command,
            "last_write": self._last_write.isoformat() if self._last_write else None,
        }

    def _set(self, result: str, reason: str | None, command: dict[str, Any] | None = None) -> None:
        self.result = result
        self.reason = reason
        if command is not None:
            self.command = command
