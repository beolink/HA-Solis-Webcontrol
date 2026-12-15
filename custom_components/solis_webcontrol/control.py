"""Battery control: the EMS inverter contract's setpoint, written as the
portal's Real-time Control.

SolisCloud's EMS window (the plant page's strategies: Solis AI, Peak-Valley
Arbitrage, Manual Schedule, Real-time Control) has a strategy made for this:
Real-time Control (template ST004) takes an action, a power and a number of
hours, and the plant does that for those hours. No disclaimer is involved,
unlike the portal's inverter control, and no command ids of the inverter's
firmware.

A save chooses Real-time Control and starts it by itself, a few seconds
after the portal's answer, as the portal's own EMS window does (verified
2026-12-04). The driver never sends a start: on the first live step a start
sent right after the save started the default strategy, Solis AI, and the
real-time rule was left disabled. After a save the plant is read again; the
command is an ack once it reports Real-time Control running, pending until
then, and a nak if that has not happened within ``SAVE_SETTLE_S``. Stopping,
on a setpoint of 0 or the switch going off, happens only while Real-time
Control is the plant's strategy, so the owner's own strategy is never
stopped; a save that had not yet taken is stopped by the next poll if it
starts after all.

The contract's setpoint (W: + charge, − discharge, 0 hand back, a small
charge a hold) becomes:

* + W: action A001 Charge at W in kW (0.1 to the plant's limit), up to the
  charge cut-off SoC (100 %, within the plant's limits), grid charging
  allowed;
* below ``HOLD_BELOW_W``, EMS's 100 W token among them: A003 Standby, the
  battery neither charges nor discharges;
* − W: A002 Discharge at |W| in kW, down to the owner's over-discharge SoC
  (within the plant's limits); refused while that SoC has not been read;
* 0: the portal's smart control is switched off, and the inverter runs its
  own mode (self-consumption) again.

Every command stands ``DURATION_H`` hours. It is saved again when the action
changes, when the power moves by ``DEADBAND_W`` or more, and after
``RENEW_S``, so a command never runs out while EMS still wants it; when the
renewals stop (Home Assistant down, the link gone) the portal's hour runs out
by itself. What the inverter does when it runs out has not been seen yet
(README).

Gates before anything is saved: the switch (off by default; off, nothing is
built or sent) and a plant whose EMS window offers Real-time Control. The
rule is read from the portal and saved back with the form's fields set, as
the window's OK button does (PROTOCOL.md).
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from dataclasses import dataclass
from typing import Any

from .client import PortalError, SolisTransport
from .const import DEADBAND_W, DURATION_H, HOLD_BELOW_W, RENEW_S, STALE_AFTER_S
from .parse import _strategy_field, strategy_running

_LOGGER = logging.getLogger(__name__)

REALTIME = "ST004"
SOLIS_AI = "ST001"
CHARGE, DISCHARGE, STANDBY = "A001", "A002", "A003"
ACTIONS = {"charge": CHARGE, "discharge": DISCHARGE, "hold": STANDBY}
POWER_UNIT_KW = 2               # the window's own value for kW
FULL_SOC = 100

CONTROL_OFF = "control is off"
HELD_BACK = ("handed back, but the battery still does the last command ({action}) at {measured}: SolisCloud may "
             "have delivered a save it held back; it runs out by {end} at the latest")
HANDED_BACK = "control is off; the inverter runs its own mode"
OFFLINE = ("nothing sent: the inverter is offline in SolisCloud ({why}); a command saved now would wait there "
           "and could start once it is back. It is sent when the plant reports again")
NOT_CHOSEN = ("saved in Real-time Control, but SolisCloud has not made it the plant's running strategy "
              "(chosen: {template}); nothing was started")
SAVED_WAITING = "saved in Real-time Control; waiting for SolisCloud to choose and start it"
TAKEN_OVER = ("SolisCloud's strategy is now {template}, not Real-time Control: something else took the "
              "plant over (the owner in the app, Solis AI); the command is saved again at its renewal")
STOPPED = ("Real-time Control stopped (chosen: {template}): the command ran out or was stopped in "
           "SolisCloud; it is saved again at its renewal")
NO_FLOOR = ("the over-discharge SoC could not be read, so there is no SoC to discharge down to; "
            "nothing was sent")
NO_LIMIT_POWER = ("the plant's {which} limit is on, but the rule does not carry its power, so the limit cannot "
                  "be saved back as it is; nothing was sent")
NOT_DOING = ("Real-time Control runs, but the battery does not do it: asked to {action}, measured {measured} "
             "for {minutes} min")
#: How long after a save the plant is first asked, and how long it has to
#: report Real-time Control running before the command counts as refused.
CONFIRM_WAIT_S = 4
#: A save over a command that still runs is held back by SolisCloud: the
#: inverter goes on with the running one to its own end, and gets the held
#: one only when the strategy is touched again (seen 2026-12-09: a renewal
#: at 18.01 did nothing, the first command ended at 18.20, and the renewal
#: ran from 18.40 after the hand-back at 18.33). So the same action again
#: (a renewal, a new power) is stopped first and saved after a pause; a
#: different action replaces the running one (Standby over a discharge,
#: 14.52 the same day).
RESTART_WAIT_S = 20
#: After a hand-back the battery is watched until the last rule's end for a
#: held-back save that runs after all, from this long after the hand-back.
HELD_SETTLE_S = 300
HELD_TOLERANCE = 0.25
SAVE_SETTLE_S = 180
#: The watch over a confirmed command (0.5.0): the plant's strategy on every
#: poll, and what the battery does against what it was asked. The portal's
#: readings come every five minutes or so, so the battery must have done
#: something else for MISMATCH_S, on readings of their own, before it counts:
#: longer than a ramp, a reading taken just before the command took, and
#: two readings of the portal's own period.
MISMATCH_S = 900
#: The battery stands still below IDLE_W either way; a standby may move up to
#: HOLD_TOLERANCE_W (the inverter's own trim); a charge or a discharge is
#: not expected of a battery within SOC_MARGIN of the cut-off it was given.
IDLE_W = 100
HOLD_TOLERANCE_W = 300
SOC_MARGIN = 2


def offline_reason(telemetry: Any, now: dt.datetime) -> str | None:
    """Why the plant cannot take a command now, or None. On 2026-12-09 the
    logger fell silent at 23.25; saves at 00.20 and 00.46 were stored by the
    portal and answered "Command execute fail". A save stored like that may
    still reach the inverter when the logger is back, after its owner moved
    on, so none is made while the plant is offline. Unknown counts as online."""
    if telemetry is None:
        return None
    if getattr(telemetry, "state", None) == 2:
        return "the portal says offline"
    if getattr(telemetry, "logger_online", None) is False:
        return "the data logger is not connected"
    measured = getattr(telemetry, "measured_at", None)
    if measured is not None:
        try:
            age = (now - measured).total_seconds()
        except TypeError:   # one of them without a time zone
            return None
        if age > STALE_AFTER_S:
            stamp = measured.astimezone(now.tzinfo) if now.tzinfo else measured
            return f"no reading since {stamp:%H:%M}"
    return None


class ControlRefused(Exception):
    """Nothing was sent, or the portal refused it. The message is what the
    entities show."""


def is_hand_back(setpoint_w: float) -> bool:
    return round(setpoint_w) == 0


@dataclass(frozen=True)
class Target:
    action: str           # charge, hold, discharge or return
    kw: float | None
    soc: int | None
    setpoint_w: float


def _limit(limits: dict[str, Any], *keys: str) -> float | None:
    for key in keys:
        try:
            value = float(limits[key])
        except (KeyError, TypeError, ValueError):
            continue
        return value
    return None


def _clamp(value: float, low: float | None, high: float | None) -> float:
    if high is not None:
        value = min(value, high)
    if low is not None:
        value = max(value, low)
    return value


def target_for(setpoint_w: float, *, limits: dict[str, Any], floor_soc: float | None) -> Target:
    """What the setpoint asks of Real-time Control, within the plant's limits
    (the rule's ``stationBatterySystemValidation``)."""
    if is_hand_back(setpoint_w):
        return Target("return", None, None, 0.0)
    if 0 < setpoint_w < HOLD_BELOW_W:
        return Target("hold", None, None, setpoint_w)
    charge = setpoint_w > 0
    if charge:
        low = _limit(limits, "lowerChargePower", "minChargePower")
        high = _limit(limits, "upperChargePower", "maxRatedChargePower")
        soc = _clamp(FULL_SOC, _limit(limits, "lowerChargeSoc"), _limit(limits, "upperChargeSoc"))
    else:
        if floor_soc is None:
            # Never a made-up floor: a discharge needs the owner's own.
            raise ControlRefused(NO_FLOOR)
        low = _limit(limits, "lowerDischargePower", "minDischargePower")
        high = _limit(limits, "upperDischargePower", "maxRatedDischargePower")
        soc = _clamp(floor_soc, _limit(limits, "lowerDischargeSoc"), _limit(limits, "upperDischargeSoc"))
    kw = round(_clamp(abs(setpoint_w) / 1000, low if low is not None else 0.1, high), 1)
    return Target("charge" if charge else "discharge", kw, round(soc), setpoint_w)


def within_hour(rule: dict[str, Any], now: dt.datetime) -> bool | None:
    """Whether ``now`` falls inside a real-time rule's start and end, given
    in the plant's local time ("2026-12-09 14:06:00"); None when the rule
    carries no hour."""
    try:
        start = dt.datetime.strptime(str(rule.get("startTime")), "%Y-%m-%d %H:%M:%S")
        end = dt.datetime.strptime(str(rule.get("endTime")), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None
    # Home Assistant's clock in its own zone, as the plant's (Stockholm here).
    local = now.replace(tzinfo=None)
    return start <= local < end


def strategy_body(rule: dict[str, Any], template: str, *, touscd_version: Any) -> dict[str, Any]:
    """A strategy's rule with the keys the window adds when it saves one."""
    body = dict(rule)
    body.update({
        "touscdSwitch": 1,
        "powerUnit": POWER_UNIT_KW,
        "strategyCode": rule.get("strategyCode"),
        "strategyTemplateCode": template,
        "touscdVersion": touscd_version if touscd_version is not None else "",
        "stationGridValidation": rule.get("stationGridValidation") or {},
    })
    return body


async def strategy_rule(client: SolisTransport, station_id: str, template: str, touscd_version: Any) -> dict[str, Any]:
    """The plant's rule for the strategy made from ``template``, with its
    code; ControlRefused when the plant's EMS window does not offer it."""
    version = touscd_version if touscd_version is not None else ""
    listed = await client.strategies(station_id, version)
    found = next((s for s in listed if s.get("strategyTemplateCode") == template and s.get("strategyCode")), None)
    if found is None:
        raise ControlRefused(f"this plant's EMS window does not offer {template}; nothing was sent")
    rule = await client.strategy_rule(station_id, found["strategyCode"], version)
    rule.setdefault("strategyCode", found["strategyCode"])
    return rule


def rule_body(rule: dict[str, Any], target: Target, *, touscd_version: Any) -> dict[str, Any]:
    """The rule as the window saves it: what the portal gave, the strategy's
    keys, and the real-time form's fields for ``target``.

    The owner's own settings in the rule (the export and import limits, the
    reserved SoC and its switch) go back exactly as they were read. One the
    rule does not carry is left out, never filled in, so a save cannot turn
    off a limit or a reserve the owner has on. Raises ControlRefused when a
    limit is on but its power is missing: it could not be saved back as it
    is."""
    if target.action == "return":
        raise ValueError("a hand-back is not a rule")
    energy = rule.get("noRuleEnergySetting") if isinstance(rule.get("noRuleEnergySetting"), dict) else {}

    def kept(key: str) -> Any:
        value = rule.get(key)
        if value is None:
            value = energy.get(key)
        return value

    body = strategy_body(rule, REALTIME, touscd_version=touscd_version)
    body.update({
        "actions": ACTIONS[target.action],
        "current": "",
        "kiloPower": target.kw if target.kw is not None else "",
        "soc": target.soc if target.soc is not None else "",
        "durationHour": DURATION_H,
        "allowGridCharge": 1 if target.action == "charge" else 0,
    })
    for which, switch_key, power_key in (("export", "sendEnergyPowerLimitSwitch", "sendEnergyKiloPower"),
                                         ("import", "takeEnergyPowerLimitSwitch", "takeEnergyKiloPower")):
        switch, power = kept(switch_key), kept(power_key)
        if switch is not None:
            body[switch_key] = switch
        if power is not None:
            body[power_key] = power
        if switch == 1 and power is None:
            raise ControlRefused(NO_LIMIT_POWER.format(which=which))
    protect = kept("minDischargeProtectionSoc")
    if protect is not None:   # the window asks it only for its A016 action
        body["minDischargeProtectionSoc"] = protect
        # The reserved SoC holds only while its switch is on. The real-time
        # rule can carry the level without the switch, so the switch is
        # taken from the battery settings where the rule lacks it, and left
        # out where neither has it: SolisCloud keeps it as the owner set it.
        battery = rule.get("batteryControlProperties") if isinstance(rule.get("batteryControlProperties"), dict) else {}
        switch = rule.get("dischargeProtectionSocRegSwitch")
        if switch is None:
            switch = battery.get("dischargeProtectionSocRegSwitch")
        if switch is not None:
            body["dischargeProtectionSocRegSwitch"] = switch
    return body


def same_command(a: Target | None, b: Target) -> bool:
    """Whether ``b`` asks what the standing ``a`` already does."""
    if a is None or a.action != b.action:
        return False
    if a.kw is None or b.kw is None:
        return True
    return abs(a.kw - b.kw) * 1000 < DEADBAND_W


def _asked(target: Target) -> str:
    if target.action == "hold":
        return "stand by"
    return f"{target.action} at {target.kw:g} kW" if target.kw is not None else target.action


def battery_verdict(target: Target | None, telemetry: Any) -> str | None:
    """Whether the battery does what ``target`` asked, from the portal's
    reading: "ok", what it does instead ("standing still", "charging at
    1200 W", "discharging at 800 W"), or None when it cannot be told (no
    reading, or a charge or discharge near the cut-off it was given)."""
    if target is None or target.action == "return":
        return None
    power = getattr(telemetry, "battery_power", None)     # + discharge, - charge
    if power is None:
        return None
    soc = getattr(telemetry, "soc", None)
    if power <= -IDLE_W:
        doing = f"charging at {-power:.0f} W"
    elif power >= IDLE_W:
        doing = f"discharging at {power:.0f} W"
    else:
        doing = "standing still"
    if target.action == "hold":
        return "ok" if abs(power) <= HOLD_TOLERANCE_W else doing
    if soc is None or target.soc is None:
        return None
    if target.action == "charge":
        if soc >= target.soc - SOC_MARGIN:
            return None
        return "ok" if power <= -IDLE_W else doing
    if soc <= target.soc + SOC_MARGIN:
        return None
    return "ok" if power >= IDLE_W else doing


class Controller:
    """The switch, the setpoint and the saves that make Real-time Control say
    them. One save at a time."""

    method = "realtime"

    def __init__(self, client: SolisTransport, station_id: str) -> None:
        self._client = client
        self._station_id = station_id
        self._lock = asyncio.Lock()
        self._last_save: dt.datetime | None = None
        self._standing: Target | None = None      # what the portal was last told
        self._may_stand = False                    # a command of the driver's may be running
        self._confirmed = False                    # the plant reported the standing command running
        self._stop_until: dt.datetime | None = None  # a handed-back save that may still start
        self._rule: dict[str, Any] | None = None   # Real-time Control's rule, read once per switch-on
        self._mismatch_since: dt.datetime | None = None  # first reading of a battery doing something else
        self._handed_back: tuple[Target, dt.datetime, dt.datetime] | None = None  # last command, when, its end
        self._waiting_online = False               # a command held back here while the plant was offline
        self.enabled = False
        self.setpoint_w = 0.0
        self.grid_limit_w: float | None = None     # kept and reported, never sent
        self.result = "idle"                       # idle, pending, ack or nak
        self.reason: str | None = None
        self.command: dict[str, Any] = {}

    def restore_on(self) -> None:
        """The switch comes back on after a restart. A command saved before
        it may still run, so turning the switch off hands back."""
        self.enabled = True
        self._may_stand = True

    def mark_ready(self) -> None:
        """The platforms are up (slots.SlotController acts on it; nothing to do here)."""

    def renewal_due(self, now: dt.datetime) -> bool:
        return (self.enabled and self._standing is not None and self._standing.action != "return"
                and self._last_save is not None and now - self._last_save >= dt.timedelta(seconds=RENEW_S))

    def back_online(self, telemetry: Any, now: dt.datetime) -> bool:
        """A command was held back here while the plant was offline, and it
        reports again: time to send it."""
        return self.enabled and self._waiting_online and offline_reason(telemetry, now) is None

    async def write(self, setpoint_w: float, *, telemetry: Any, now: dt.datetime) -> None:
        """Make Real-time Control do what ``setpoint_w`` asks, or say why not.
        With the switch off nothing is built or sent."""
        self.setpoint_w = setpoint_w
        if not self.enabled:
            _LOGGER.debug("control disabled — command suppressed")
            if self.result != "nak" and not (self.reason or "").startswith(CONTROL_OFF):
                self._set("idle", CONTROL_OFF)
            return
        async with self._lock:
            try:
                await self._command(setpoint_w, telemetry=telemetry, now=now)
            except ControlRefused as err:
                self._set("nak", str(err))
            except PortalError as err:
                _LOGGER.warning("Battery control failed: %s", err)
                self._set("nak", f"the portal refused or did not answer: {err}")

    async def release(self, *, telemetry: Any, now: dt.datetime) -> None:
        """The switch went off: hand back at once if a command of the
        driver's may run. Nothing is sent when none was ever saved, nor
        when the plant's strategy is not Real-time Control (stopping then
        would stop the owner's own strategy, Solis AI among them)."""
        async with self._lock:
            self._rule = None
            self._waiting_online = False
            self._remember_hand_back(now)
            standing, self._standing = self._may_stand, None
            self._may_stand = False
            if not standing:
                self._set("idle", CONTROL_OFF)
                return
            try:
                template, running = await self._plant_strategy(now)
                if template != REALTIME or running is False:
                    self._stop_if_it_starts(now)
                    self._set("idle", CONTROL_OFF)
                    return
                await self._client.set_strategy_running(self._station_id, False)
            except PortalError as err:
                self._may_stand = True
                self._set("nak", f"handing back failed: {err}")
                return
            self._set("idle", HANDED_BACK, {"action": "return", "setpoint_w": 0.0, "at": now.isoformat()})

    async def _plant_strategy(self, now: dt.datetime) -> tuple[str | None, bool | None]:
        """The plant's chosen strategy and whether it runs, read fresh from
        the station detail, or from the strategy list where the station
        detail no longer names one."""
        station = await self._client.station_detail(self._station_id)
        template = _strategy_field(station, "currStrategyTemplateCode")
        if template is not None:
            return template, strategy_running(station)
        return await self._listed_strategy(station.get("touscdVersion"), now)

    async def _listed_strategy(self, version: Any, now: dt.datetime) -> tuple[str | None, bool | None]:
        """Since 2026-12-09 the station detail of a plant can stop naming its
        strategy (no current code, status 0) while Real-time Control runs:
        a discharge saved at 14.06 held 1 kW until it ran out at 15.06. The
        strategy list still marks the chosen one (``status`` 1), and Real-time
        Control's rule carries its hour, so it runs while now is inside it."""
        listed = await self._client.strategies(self._station_id, version if version is not None else "")
        chosen = next((s for s in listed if str(s.get("status")) == "1" and s.get("strategyTemplateCode")), None)
        if chosen is None:
            return None, False
        template = str(chosen["strategyTemplateCode"])
        if template != REALTIME or not chosen.get("strategyCode"):
            return template, None
        rule = await self._client.strategy_rule(self._station_id, chosen["strategyCode"],
                                                version if version is not None else "")
        return template, within_hour(rule, now)

    async def _command(self, setpoint_w: float, *, telemetry: Any, now: dt.datetime) -> None:
        version = getattr(telemetry, "touscd_version", None)
        rule = await self._realtime_rule(version)
        limits = rule.get("stationBatterySystemValidation") or {}
        target = target_for(setpoint_w, limits=limits, floor_soc=getattr(telemetry, "overdischarge_soc", None))
        if target.action == "return":
            # Handing back is still sent: a stop keeps an earlier save from
            # starting when the plant is back.
            self._waiting_online = False
            await self._hand_back(now)
            return
        why = offline_reason(telemetry, now)
        if why is not None:
            # A renewal is held back too: the standing command runs out by
            # itself within its hour.
            self._waiting_online = True
            raise ControlRefused(OFFLINE.format(why=why))
        self._waiting_online = False
        renewal = self._last_save is not None and now - self._last_save >= dt.timedelta(seconds=RENEW_S)
        if same_command(self._standing, target) and not renewal:
            # Already saved: nothing to send. Unconfirmed, the plant is
            # asked again (cheap, read only).
            if not self._confirmed:
                template, running = await self._plant_strategy(now)
                self._judge(template, running, now)
            elif self.result != "ack" and self._mismatch_since is None:
                self._set("ack", None)
            return
        self._set("pending", SAVED_WAITING)
        if self._may_stand and self._standing is not None and self._standing.action == target.action:
            # The same action again over a command that may still run: a
            # save now would be held back (see RESTART_WAIT_S). Stopped only
            # while Real-time Control is the plant's strategy, so an owner's
            # own strategy is never stopped from here.
            template, running = await self._plant_strategy(now)
            if template == REALTIME and running is not False:
                await self._client.set_strategy_running(self._station_id, False)
                await asyncio.sleep(RESTART_WAIT_S)
        await self._client.save_rule(self._station_id, rule_body(rule, target, touscd_version=version))
        self._handed_back = None
        # A save chooses Real-time Control and starts it by itself, a few
        # seconds after the answer. Nothing is started here: a start sent
        # before the portal has switched starts the default strategy (Solis
        # AI), which is what happened on the first live step.
        self._may_stand = True
        self._confirmed = False
        self._stop_until = None
        self._standing = target
        self._last_save = now
        self._mismatch_since = None
        self.command = {"action": target.action, "setpoint_w": setpoint_w, "kw": target.kw, "soc": target.soc,
                        "hours": DURATION_H, "at": now.isoformat()}
        await asyncio.sleep(CONFIRM_WAIT_S)
        template, running = await self._plant_strategy(now)
        self._judge(template, running, now)

    def _stop_if_it_starts(self, now: dt.datetime) -> None:
        """Handing back before a fresh save has taken: the portal may still
        start it, so a poll that sees it start stops it."""
        unconfirmed = not self._confirmed and self._last_save is not None
        self._stop_until = (self._last_save + dt.timedelta(seconds=SAVE_SETTLE_S)
                            if unconfirmed and now - self._last_save < dt.timedelta(seconds=SAVE_SETTLE_S) else None)
        self._confirmed = False

    async def settle(self, telemetry: Any, now: dt.datetime) -> None:
        """A poll's answer: whether the plant has taken a saved command that
        was still unconfirmed, and whether one handed back before it took
        has started after all (then it is stopped)."""
        template = getattr(telemetry, "strategy_template", None)
        running = getattr(telemetry, "strategy_running", None)
        async with self._lock:
            standing = (self.enabled and self._standing is not None and self._standing.action != "return"
                        and self._last_save is not None)
            if template is None and (standing or self._stop_until is not None):
                # The station detail named no strategy: asked of the list.
                try:
                    template, running = await self._listed_strategy(getattr(telemetry, "touscd_version", None), now)
                except PortalError as err:
                    _LOGGER.warning("Reading the plant's strategy list failed: %s", err)
                    return
            if self._stop_until is not None:
                if now >= self._stop_until:
                    self._stop_until = None
                elif (not self.enabled or self._standing is None) and template == REALTIME and running:
                    try:
                        await self._client.set_strategy_running(self._station_id, False)
                    except PortalError as err:
                        _LOGGER.warning("Stopping a late Real-time Control failed: %s", err)
                        return
                    self._stop_until = None
                    return
            if not (self.enabled and self._standing is not None and self._standing.action != "return"
                    and self._last_save is not None):
                self._check_held_back(telemetry, now)
                return
            if not self._confirmed:
                self._judge(template, running, now)
            else:
                self._watch(telemetry, template, running)

    def _watch(self, telemetry: Any, template: str | None, running: bool | None) -> None:
        """A confirmed command, on a poll: the plant still runs Real-time
        Control, and the battery does what it was asked. Either refused is
        a nak with the reason (the following sensor, and EMS's Repairs
        issue); nothing is sent from here, so an owner who chose another
        strategy is not fought over before the command's renewal."""
        if template != REALTIME or running is False:
            self._confirmed = False
            self._mismatch_since = None
            reason = TAKEN_OVER if template and template != REALTIME else STOPPED
            self._set("nak", reason.format(template=template or "none"))
            return
        verdict = battery_verdict(self._standing, telemetry)
        measured_at = getattr(telemetry, "measured_at", None)
        # A reading taken before the command was saved says nothing of it.
        if verdict is None or measured_at is None or measured_at < self._last_save:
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
            self._set("nak", NOT_DOING.format(action=_asked(self._standing), measured=verdict,
                                              minutes=int(held // 60)))

    def _judge(self, template: str | None, running: bool | None, now: dt.datetime) -> None:
        if template == REALTIME and running:
            self._confirmed = True
            self._set("ack", None)
        elif self._last_save is not None and now - self._last_save < dt.timedelta(seconds=SAVE_SETTLE_S):
            self._set("pending", SAVED_WAITING)
        elif self.result != "nak":
            # A nak that says more (taken over, stopped) keeps its reason.
            self._set("nak", NOT_CHOSEN.format(template=template or "none"))

    async def _hand_back(self, now: dt.datetime) -> None:
        """Setpoint 0: stop Real-time Control if it is the plant's strategy
        and a command of the driver's may run; nothing otherwise."""
        if not self._may_stand:
            self._set("ack", None, {"action": "return", "setpoint_w": 0.0, "sent": False})
            return
        template, running = await self._plant_strategy(now)
        self._remember_hand_back(now)
        self._may_stand = False
        self._standing = None
        if template != REALTIME or running is False:
            self._stop_if_it_starts(now)
            self._set("ack", None, {"action": "return", "setpoint_w": 0.0, "sent": False})
            return
        self._set("pending", None)
        await self._client.set_strategy_running(self._station_id, False)
        self._set("ack", None, {"action": "return", "setpoint_w": 0.0, "sent": True, "at": now.isoformat()})

    def _remember_hand_back(self, now: dt.datetime) -> None:
        """The last charge or discharge, kept to the end of its rule's hour
        so a held-back save that runs after the hand-back is reported."""
        last = self._standing
        if last is None or last.action not in ("charge", "discharge") or self._last_save is None:
            return
        self._handed_back = (last, now, self._last_save + dt.timedelta(hours=DURATION_H))

    def _check_held_back(self, telemetry: Any, now: dt.datetime) -> None:
        """After a hand-back: the battery doing the last command again, at
        its power, is a save SolisCloud held back and delivered late. Nothing
        is sent for it (another stop is what delivered it); it is reported,
        and runs out at its hour's end."""
        if self._handed_back is None:
            return
        last, at, end = self._handed_back
        if now >= end:
            self._handed_back = None
            if (self.reason or "").startswith("handed back, but"):
                self._set("idle" if not self.enabled else "ack", None if self.enabled else CONTROL_OFF)
            return
        measured_at = getattr(telemetry, "measured_at", None)
        power = getattr(telemetry, "battery_power", None)     # + discharge, - charge
        if measured_at is None or power is None or last.kw is None:
            return
        if measured_at < at + dt.timedelta(seconds=HELD_SETTLE_S):
            return
        asked = last.kw * 1000 * (-1 if last.action == "charge" else 1)
        if abs(power - asked) <= HELD_TOLERANCE * abs(asked):
            doing = f"{'charging' if power < 0 else 'discharging'} at {abs(power):.0f} W"
            self._set("nak" if self.enabled else "idle",
                      HELD_BACK.format(action=_asked(last), measured=doing, end=end.strftime("%H:%M")))

    async def _realtime_rule(self, version: Any) -> dict[str, Any]:
        """Real-time Control's rule, read from the portal once per switch-on:
        its code on this plant, its actions and the plant's limits."""
        if self._rule is not None:
            return self._rule
        rule = await strategy_rule(self._client, self._station_id, REALTIME, version)
        actions = {a.get("actionCode") for a in rule.get("realTimeActions") or rule.get("deviceActionVos") or []
                   if isinstance(a, dict)}
        if not {CHARGE, DISCHARGE, STANDBY} <= actions:
            raise ControlRefused(f"Real-time Control here offers {sorted(a for a in actions if a)}, not charge, "
                                 "discharge and standby; nothing was sent")
        cdc = rule.get("cdcParamType")
        if cdc not in (None, "power"):
            raise ControlRefused(f"Real-time Control here is set in {cdc}, not in power; nothing was sent")
        self._rule = rule
        return rule

    def as_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "setpoint_w": self.setpoint_w,
            "grid_limit_w": self.grid_limit_w,
            "result": self.result,
            "reason": self.reason,
            "command": self.command,
            "method": self.method,
            "last_save": self._last_save.isoformat() if self._last_save else None,
        }

    def _set(self, result: str, reason: str | None, command: dict[str, Any] | None = None) -> None:
        self.result = result
        self.reason = reason
        if command is not None:
            self.command = command
