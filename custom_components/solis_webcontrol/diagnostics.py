"""Diagnostics download: what the driver last read, without the login and
without the fields that name or locate the owner."""

from __future__ import annotations

import dataclasses
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import SolisConfigEntry
from .const import (
    CONF_API_KEY_ID,
    CONF_API_SECRET,
    CONF_INVERTER_ID,
    CONF_INVERTER_SN,
    CONF_PASSWORD,
    CONF_STATION_ID,
    CONF_USERNAME,
)

TO_REDACT = {
    CONF_PASSWORD, CONF_USERNAME, CONF_INVERTER_SN, CONF_INVERTER_ID, CONF_STATION_ID, "token",
    CONF_API_KEY_ID, CONF_API_SECRET,
    # serial numbers and ids
    "sn", "collectorSn", "collectorsn", "collectorId", "inverterSn", "inverterId", "batterySn", "firstOldBatterySn",
    "machineSn", "sno", "id", "stationId", "refId", "orgCode", "installerOrgCode", "sengRemark", "remarks",
    "serial", "battery_serial", "logger_serial",
    # the owner and the installer
    "userId", "userName", "userEmail", "email", "mobile", "installer", "installerId", "installerEmail",
    "installerMobile", "stationName",
    # where the plant is: the address, the region and the local weather
    "addr", "addrOrigin", "addrDetail", "regionStr", "cityStr", "countyStr", "compatibleCityStr",
    "regionShortName", "region", "city", "county", "longitude", "latitude", "weather", "sr", "ss", "tmpMax",
    "tmpMin", "hum", "pres", "windSpd", "windDir", "condTxtD", "condTxtN", "condCodeD", "condCodeN",
    "stationModuleList", "picUrl", "screenLogoUrl",
}


async def _strategies(coordinator: Any, station: dict[str, Any]) -> Any:
    """The portal's strategies and each one's saved rule, read when the
    diagnostics are downloaded and never otherwise: what control through
    the portal's EMS window has to be built on. Read only."""
    client = coordinator.client
    if not hasattr(client, "strategies"):
        return None
    version = station.get("touscdVersion", "")
    try:
        listed = await client.strategies(coordinator.station_id, version)
        out = []
        for item in listed:
            code = item.get("strategyCode")
            rule: Any = None
            if code:
                try:
                    rule = await client.strategy_rule(coordinator.station_id, code, version)
                except Exception as err:  # noqa: BLE001 - one rule that will not read is noted, not fatal
                    rule = {"error": str(err)}
            out.append({"strategy": item, "rule": rule})
        return out
    except Exception as err:  # noqa: BLE001 - diagnostics must come out whatever the portal says
        return {"error": str(err)}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: SolisConfigEntry) -> dict[str, Any]:
    coordinator = getattr(entry, "runtime_data", None)
    data = coordinator.data if coordinator else None
    strategies = await _strategies(coordinator, data.raw_station if data else {}) if coordinator else None
    return {
        "strategies": async_redact_data(strategies, TO_REDACT) if strategies is not None else None,
        "entry": async_redact_data(dict(entry.data), TO_REDACT),
        "options": async_redact_data(dict(entry.options), TO_REDACT),
        "telemetry": async_redact_data(dataclasses.asdict(data.telemetry), TO_REDACT) if data else None,
        "control": coordinator.control.as_dict() if coordinator else None,
        "raw_inverter": async_redact_data(data.raw_inverter, TO_REDACT) if data else None,
        "raw_station": async_redact_data(data.raw_station, TO_REDACT) if data else None,
    }
