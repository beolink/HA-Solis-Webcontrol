"""Polling: the inverter and the station detail every scan interval, with a
growing pause after failures, and the battery control on top (control.py)."""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from dataclasses import dataclass, field
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from . import control as ctl
from . import parse
from .client import AuthError, PortalError, SolisTransport
from .const import (
    CONF_INVERTER_ID,
    CONF_SCAN_INTERVAL,
    CONF_STATION_ID,
    DEFAULT_SCAN_INTERVAL_S,
    DOMAIN,
    MAX_BACKOFF_S,
)
from .control import SOLIS_AI, Controller, ControlRefused, select_strategy

_LOGGER = logging.getLogger(__name__)

#: How long a switch of Solis AI is shown as asked for before the portal's
#: own answer has to say so: the station detail lags the switch a little.
STRATEGY_SETTLE = dt.timedelta(minutes=2)


def _error(key: str, **placeholders: str) -> HomeAssistantError:
    return HomeAssistantError(translation_domain=DOMAIN, translation_key=key,
                              translation_placeholders=placeholders or None)


@dataclass(frozen=True)
class SolisData:
    telemetry: parse.Telemetry
    raw_inverter: dict[str, Any] = field(default_factory=dict)
    raw_station: dict[str, Any] = field(default_factory=dict)


def backoff(base_s: int, failures: int) -> int:
    """The pause after ``failures`` failed polls in a row: the scan interval,
    doubled per failure, never above MAX_BACKOFF_S."""
    if failures <= 0:
        return base_s
    return min(MAX_BACKOFF_S, base_s * 2 ** min(failures, 10))


class SolisCoordinator(DataUpdateCoordinator[SolisData]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: SolisTransport,
                 control: Any = None) -> None:
        config = {**entry.data, **entry.options}
        self._base_s = int(config.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_S))
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN,
                         update_interval=dt.timedelta(seconds=self._base_s))
        self.client = client
        self.station_id = str(entry.data[CONF_STATION_ID])
        self.inverter_id = str(entry.data[CONF_INVERTER_ID])
        # Real-time Control unless the owner gave an API key for the time
        # slots (__init__.py builds that one).
        self.control = control if control is not None else Controller(client, self.station_id)
        self.failures = 0
        # Set by entity.register_inverter before the platforms load.
        self.inverter_device_id: str | None = None
        # What the owner last switched Solis AI to, and when.
        self._strategy_asked: tuple[bool, dt.datetime] | None = None

    def _telemetry(self) -> parse.Telemetry | None:
        return self.data.telemetry if self.data else None

    async def async_set_setpoint(self, watts: float) -> None:
        await self.control.write(watts, telemetry=self._telemetry(), now=dt_util.now())
        self.async_update_listeners()

    @property
    def solis_ai_running(self) -> bool | None:
        """Whether Solis AI is running: what the owner just asked for while
        the portal catches up, what the portal says otherwise."""
        asked = self._strategy_asked
        if asked is not None and dt_util.now() - asked[1] < STRATEGY_SETTLE:
            return asked[0]
        t = self._telemetry()
        if t is None or t.strategy_running is None:
            return None
        # Real-time Control running is not Solis AI running.
        return t.strategy_running and t.strategy_template in (None, SOLIS_AI)

    async def async_set_solis_ai(self, running: bool) -> None:
        """Start or stop Solis's smart control through the portal's own
        switch. Starting it is refused while this integration's control is
        on (the two would take the plant from each other) and where the
        portal wants something only the owner can give there. Where this
        Real-time Control is the plant's strategy, Solis AI's rule is saved
        again, which chooses and starts it by itself."""
        t = self._telemetry()
        if t is not None and t.strategy_switchable is False:
            raise _error("strategy_not_allowed")
        try:
            if running:
                if self.control.enabled:
                    raise _error("control_is_on")
                check = await self.client.strategy_check(self.station_id)
                if check.get("popAgreement"):
                    raise _error("strategy_agreement")
                if str(check.get("status", "0")) != "0":
                    raise _error("strategy_unsupported", status=str(check.get("status")))
                if t is not None and t.strategy_template not in (None, SOLIS_AI):
                    # Another strategy (Real-time Control) is chosen: saving
                    # Solis AI's rule chooses it and starts it by itself, a
                    # few seconds later. A start sent before that would start
                    # whatever is still chosen, so none is sent then.
                    await select_strategy(self.client, self.station_id, SOLIS_AI, t.touscd_version)
                    await asyncio.sleep(ctl.CONFIRM_WAIT_S)
                    station = await self.client.station_detail(self.station_id)
                    chosen = parse._strategy_field(station, "currStrategyTemplateCode")
                    if chosen != SOLIS_AI:
                        raise _error("strategy_not_chosen", chosen=str(chosen))
                    if parse.strategy_running(station):
                        running = None   # it runs already: nothing more to send
            if running is not None:
                await self.client.set_strategy_running(self.station_id, running)
            running = True if running is None else running
        except ControlRefused as err:
            raise _error("strategy_failed", reason=str(err)) from err
        except PortalError as err:
            raise _error("strategy_failed", reason=str(err)) from err
        _LOGGER.info("Solis AI %s through the portal", "started" if running else "stopped")
        self._strategy_asked = (running, dt_util.now())
        self.async_update_listeners()
        await self.async_request_refresh()

    async def async_set_enabled(self, enabled: bool) -> None:
        now = dt_util.now()
        # Switching on takes over from Solis AI only once EMS asks for
        # something: saving Real-time Control makes it the plant's strategy.
        if enabled:
            self.control.enabled = True
            await self.control.write(self.control.setpoint_w, telemetry=self._telemetry(), now=now)
        else:
            self.control.enabled = False
            await self.control.release(telemetry=self._telemetry(), now=now)
        self.async_update_listeners()

    def async_set_grid_limit(self, watts: float) -> None:
        """EMS's import cap: kept and reported, never sent. The portal's
        export and peak-shaving settings are the owner's."""
        self.control.grid_limit_w = watts
        self.async_update_listeners()

    async def _async_update_data(self) -> SolisData:
        try:
            inverter = await self.client.inverter_detail(self.inverter_id)
            try:
                station = await self.client.station_detail(self.station_id)
            except PortalError as err:
                # The inverter detail carries what EMS needs; the station is a fallback.
                _LOGGER.debug("Station detail not read: %s", err)
                station = self.data.raw_station if self.data else {}
        except AuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except PortalError as err:
            self.failures += 1
            self.update_interval = dt.timedelta(seconds=backoff(self._base_s, self.failures))
            raise UpdateFailed(f"{err} (next try in {int(self.update_interval.total_seconds())} s)") from err
        if self.failures:
            self.failures = 0
            self.update_interval = dt.timedelta(seconds=self._base_s)
        telemetry = parse.parse(inverter, station)
        now = dt_util.now()
        if self.control.renewal_due(now) or self.control.back_online(telemetry, now):
            await self.control.write(self.control.setpoint_w, telemetry=telemetry, now=now)
        else:
            await self.control.settle(telemetry, now)
        return SolisData(telemetry=telemetry, raw_inverter=inverter, raw_station=station)
