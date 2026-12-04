"""Battery control: the EMS inverter contract's setpoint, written as the
portal's Real-time Control.

SolisCloud's EMS window (the plant page's strategies: Solis AI, Peak-Valley
Arbitrage, Manual Schedule, Real-time Control) has a strategy made for this:
Real-time Control (template ST004) takes an action, a power and a number of
hours, and the plant does that for those hours. No disclaimer is involved,
unlike the portal's inverter control, and no command ids of the inverter's
firmware.

Saving the rule does not by itself make Real-time Control the plant's
strategy (seen live 2026-12-04: the rule was stored, Solis AI stayed
chosen). The plant's strategy is therefore read after every save, and the
portal's start switch is used only when Real-time Control is the chosen
one; otherwise the command is a nak and nothing is started. Stopping, on a
setpoint of 0 or the switch going off, likewise happens only while Real-time
Control is chosen, so the owner's own strategy is never stopped.

The contract's setpoint (W: + charge, − discharge, 0 hand back, a small
charge a hold) becomes:

* + W: action A001 Charge at W in kW (0.1 to the plant's limit), up to the
  charge cut-off SoC (100 %, within the plant's limits), grid charging
  allowed;
* below ``HOLD_BELOW_W``, EMS's 100 W token among them: A003 Standby, the
  battery neither charges nor discharges;
* − W: A002 Discharge at |W| in kW, down to the owner's over-discharge SoC
  (within the plant's limits);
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
from .const import DEADBAND_W, DURATION_H, HOLD_BELOW_W, RENEW_S
from .parse import _strategy_field, strategy_running

_LOGGER = logging.getLogger(__name__)

REALTIME = "ST004"
SOLIS_AI = "ST001"
CHARGE, DISCHARGE, STANDBY = "A001", "A002", "A003"
ACTIONS = {"charge": CHARGE, "discharge": DISCHARGE, "hold": STANDBY}
POWER_UNIT_KW = 2               # the window's own value for kW
FULL_SOC = 100

CONTROL_OFF = "control is off"
HANDED_BACK = "control is off; the inverter runs its own mode"
NOT_CHOSEN = ("saved in Real-time Control, but SolisCloud has not made it the plant's strategy (chosen: "
              "{template}); nothing was started. Choose Real-time Control in the portal's EMS window")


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
        low = _limit(limits, "lowerDischargePower", "minDischargePower")
        high = _limit(limits, "upperDischargePower", "maxRatedDischargePower")
        floor = floor_soc if floor_soc is not None else 0.0
        soc = _clamp(floor, _limit(limits, "lowerDischargeSoc"), _limit(limits, "upperDischargeSoc"))
    kw = round(_clamp(abs(setpoint_w) / 1000, low if low is not None else 0.1, high), 1)
    return Target("charge" if charge else "discharge", kw, round(soc), setpoint_w)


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


async def select_strategy(client: SolisTransport, station_id: str, template: str, touscd_version: Any) -> None:
    """Make the strategy from ``template`` the plant's current one again, by
    saving its rule as it stands (Solis AI after Real-time Control)."""
    rule = await strategy_rule(client, station_id, template, touscd_version)
    await client.save_rule(station_id, strategy_body(rule, template, touscd_version=touscd_version))


def rule_body(rule: dict[str, Any], target: Target, *, touscd_version: Any) -> dict[str, Any]:
    """The rule as the window saves it: what the portal gave, the strategy's
    keys, and the real-time form's fields for ``target``. The owner's export
    and import limits are kept as the rule has them."""
    if target.action == "return":
        raise ValueError("a hand-back is not a rule")
    energy = rule.get("noRuleEnergySetting") if isinstance(rule.get("noRuleEnergySetting"), dict) else {}

    def kept(key: str, default: Any = "") -> Any:
        value = rule.get(key)
        if value is None:
            value = energy.get(key, default)
        return value

    body = strategy_body(rule, REALTIME, touscd_version=touscd_version)
    body.update({
        "actions": ACTIONS[target.action],
        "current": "",
        "kiloPower": target.kw if target.kw is not None else "",
        "soc": target.soc if target.soc is not None else "",
        "durationHour": DURATION_H,
        "allowGridCharge": 1 if target.action == "charge" else 0,
        "sendEnergyPowerLimitSwitch": kept("sendEnergyPowerLimitSwitch", 0),
        "sendEnergyKiloPower": kept("sendEnergyKiloPower"),
        "takeEnergyPowerLimitSwitch": kept("takeEnergyPowerLimitSwitch", 0),
        "takeEnergyKiloPower": kept("takeEnergyKiloPower"),
    })
    protect = kept("minDischargeProtectionSoc", None)
    if protect is not None:   # the window asks it only for its A016 action
        body["minDischargeProtectionSoc"] = protect
    return body


def same_command(a: Target | None, b: Target) -> bool:
    """Whether ``b`` asks what the standing ``a`` already does."""
    if a is None or a.action != b.action:
        return False
    if a.kw is None or b.kw is None:
        return True
    return abs(a.kw - b.kw) * 1000 < DEADBAND_W


class Controller:
    """The switch, the setpoint and the saves that make Real-time Control say
    them. One save at a time."""

    def __init__(self, client: SolisTransport, station_id: str) -> None:
        self._client = client
        self._station_id = station_id
        self._lock = asyncio.Lock()
        self._last_save: dt.datetime | None = None
        self._standing: Target | None = None      # what the portal was last told
        self._may_stand = False                    # a command of the driver's may be running
        self._rule: dict[str, Any] | None = None   # Real-time Control's rule, read once per switch-on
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

    def renewal_due(self, now: dt.datetime) -> bool:
        return (self.enabled and self._standing is not None and self._standing.action != "return"
                and self._last_save is not None and now - self._last_save >= dt.timedelta(seconds=RENEW_S))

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
            standing, self._standing = self._may_stand, None
            self._may_stand = False
            if not standing:
                self._set("idle", CONTROL_OFF)
                return
            try:
                template, running = await self._plant_strategy()
                if template != REALTIME or running is False:
                    self._set("idle", CONTROL_OFF)
                    return
                await self._client.set_strategy_running(self._station_id, False)
            except PortalError as err:
                self._may_stand = True
                self._set("nak", f"handing back failed: {err}")
                return
            self._set("idle", HANDED_BACK, {"action": "return", "setpoint_w": 0.0, "at": now.isoformat()})

    async def _plant_strategy(self) -> tuple[str | None, bool | None]:
        """The plant's chosen strategy and whether it runs, read fresh from
        the station detail."""
        station = await self._client.station_detail(self._station_id)
        return _strategy_field(station, "currStrategyTemplateCode"), strategy_running(station)

    async def _command(self, setpoint_w: float, *, telemetry: Any, now: dt.datetime) -> None:
        version = getattr(telemetry, "touscd_version", None)
        rule = await self._realtime_rule(version)
        limits = rule.get("stationBatterySystemValidation") or {}
        target = target_for(setpoint_w, limits=limits, floor_soc=getattr(telemetry, "overdischarge_soc", None))
        if target.action == "return":
            await self._hand_back(now)
            return
        renewal = self._last_save is not None and now - self._last_save >= dt.timedelta(seconds=RENEW_S)
        same = same_command(self._standing, target) and not renewal
        if same and self._may_stand:
            # What runs already does this: nothing to send.
            if self.result != "ack":
                self._set("ack", None)
            return
        self._set("pending", None)
        if not same:
            await self._client.save_rule(self._station_id, rule_body(rule, target, touscd_version=version))
            self._standing = target
            self._last_save = now
        command = {"action": target.action, "setpoint_w": setpoint_w, "kw": target.kw, "soc": target.soc,
                   "hours": DURATION_H, "at": (self._last_save or now).isoformat()}
        # Saving does not choose the strategy: the plant's chosen one is
        # started only when it is Real-time Control, never another.
        template, running = await self._plant_strategy()
        if template != REALTIME:
            self._may_stand = False
            self._set("nak", NOT_CHOSEN.format(template=template or "none"), command)
            return
        if running is not True:
            await self._client.set_strategy_running(self._station_id, True)
        self._may_stand = True
        self._set("ack", None, command)

    async def _hand_back(self, now: dt.datetime) -> None:
        """Setpoint 0: stop Real-time Control if it is the plant's strategy
        and a command of the driver's may run; nothing otherwise."""
        if not self._may_stand:
            self._set("ack", None, {"action": "return", "setpoint_w": 0.0, "sent": False})
            return
        template, running = await self._plant_strategy()
        self._may_stand = False
        self._standing = None
        if template != REALTIME or running is False:
            self._set("ack", None, {"action": "return", "setpoint_w": 0.0, "sent": False})
            return
        self._set("pending", None)
        await self._client.set_strategy_running(self._station_id, False)
        self._set("ack", None, {"action": "return", "setpoint_w": 0.0, "sent": True, "at": now.isoformat()})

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
            "last_save": self._last_save.isoformat() if self._last_save else None,
        }

    def _set(self, result: str, reason: str | None, command: dict[str, Any] | None = None) -> None:
        self.result = result
        self.reason = reason
        if command is not None:
            self.command = command
