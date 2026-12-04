"""Polling: the inverter and the station detail every scan interval, with a
growing pause after failures, and the battery control on top (control.py)."""

from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass, field
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from . import parse
from .client import AuthError, PortalError, SolisTransport
from .const import (
    CONF_CID_MAP,
    CONF_INVERTER_ID,
    CONF_SCAN_INTERVAL,
    CONF_STATION_ID,
    DEFAULT_CID_MAP,
    DEFAULT_SCAN_INTERVAL_S,
    DOMAIN,
    MAX_BACKOFF_S,
)
from .control import Controller

_LOGGER = logging.getLogger(__name__)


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
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: SolisTransport) -> None:
        config = {**entry.data, **entry.options}
        self._base_s = int(config.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_S))
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN,
                         update_interval=dt.timedelta(seconds=self._base_s))
        self.client = client
        self.station_id = str(entry.data[CONF_STATION_ID])
        self.inverter_id = str(entry.data[CONF_INVERTER_ID])
        self.control = Controller(client, self.inverter_id, config.get(CONF_CID_MAP, DEFAULT_CID_MAP))
        self.failures = 0
        # Set by entity.register_inverter before the platforms load.
        self.inverter_device_id: str | None = None

    def _telemetry(self) -> parse.Telemetry | None:
        return self.data.telemetry if self.data else None

    async def async_set_setpoint(self, watts: float) -> None:
        await self.control.write(watts, telemetry=self._telemetry(), now=dt_util.now())
        self.async_update_listeners()

    async def async_set_enabled(self, enabled: bool) -> None:
        now = dt_util.now()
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
        if self.control.renewal_due(now):
            await self.control.write(self.control.setpoint_w, telemetry=telemetry, now=now)
        return SolisData(telemetry=telemetry, raw_inverter=inverter, raw_station=station)
