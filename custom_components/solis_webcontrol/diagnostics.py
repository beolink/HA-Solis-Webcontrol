"""Diagnostics download: what the driver last read, without the login and
without the fields that name or locate the owner."""

from __future__ import annotations

import dataclasses
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import SolisConfigEntry
from .const import CONF_INVERTER_ID, CONF_INVERTER_SN, CONF_PASSWORD, CONF_STATION_ID, CONF_USERNAME

TO_REDACT = {
    CONF_PASSWORD, CONF_USERNAME, CONF_INVERTER_SN, CONF_INVERTER_ID, CONF_STATION_ID, "token",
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


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: SolisConfigEntry) -> dict[str, Any]:
    coordinator = getattr(entry, "runtime_data", None)
    data = coordinator.data if coordinator else None
    return {
        "entry": async_redact_data(dict(entry.data), TO_REDACT),
        "options": dict(entry.options),
        "telemetry": async_redact_data(dataclasses.asdict(data.telemetry), TO_REDACT) if data else None,
        "control": coordinator.control.as_dict() if coordinator else None,
        "raw_inverter": async_redact_data(data.raw_inverter, TO_REDACT) if data else None,
        "raw_station": async_redact_data(data.raw_station, TO_REDACT) if data else None,
    }
