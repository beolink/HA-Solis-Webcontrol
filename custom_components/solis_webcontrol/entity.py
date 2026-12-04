"""The devices and the base entity every platform shares.

Three devices, as the portal shows the plant: the inverter, the battery
behind it and the data logger (the Wi-Fi stick) it reports through. Each
carries its model, serial number and firmware, read from the portal at
set-up; a firmware update shows after the next reload.
"""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import parse
from .const import CONF_INVERTER_ID, CONF_INVERTER_SN, CONF_PREFIX, DEFAULT_PREFIX, DOMAIN
from .coordinator import SolisCoordinator

INVERTER = "inverter"
BATTERY = "battery"
LOGGER = "logger"

# Home Assistant 2026.12 links a device to the one it sits behind by the
# registered device id (via_device_id) and reports the older identifier pair
# (via_device), which stops working in 2027.8. Cores before that only know
# the pair.
_VIA_DEVICE_ID = "via_device_id" in getattr(DeviceInfo, "__annotations__", {})


def _firmware(info: parse.Info) -> str | None:
    parts = [f"HMI {info.hmi_version}" if info.hmi_version else None,
             f"DSP {info.dsp_version}" if info.dsp_version else None]
    versions = ", ".join(p for p in parts if p)
    if info.firmware and versions:
        return f"{info.firmware} ({versions})"
    return info.firmware or versions or None


def _fields(coordinator: SolisCoordinator, device: str) -> dict[str, Any]:
    entry = coordinator.config_entry
    inverter_id = str(entry.data[CONF_INVERTER_ID])
    info = coordinator.data.telemetry.info if coordinator.data else parse.Info()
    title = entry.title
    if device in (BATTERY, LOGGER):
        if device == BATTERY:
            fields: dict[str, Any] = {
                "identifiers": {(DOMAIN, f"{inverter_id}_battery")},
                "name": f"{title} battery",
                "manufacturer": info.battery_maker,
                "model": info.battery_type or "Battery",
                "serial_number": info.battery_serial,
            }
        else:
            fields = {
                "identifiers": {(DOMAIN, f"{inverter_id}_logger")},
                "name": f"{title} data logger",
                "manufacturer": "Solis (Ginlong)",
                "model": f"Data logger ({info.logger_model})" if info.logger_model else "Data logger",
                "serial_number": info.logger_serial,
            }
        parent = getattr(coordinator, "inverter_device_id", None)
        if _VIA_DEVICE_ID and parent:
            fields["via_device_id"] = parent
        else:
            fields["via_device"] = (DOMAIN, inverter_id)
        return fields
    return {
        "identifiers": {(DOMAIN, inverter_id)},
        "name": title,
        "manufacturer": "Solis (Ginlong)",
        "model": info.model or "Hybrid inverter",
        "model_id": info.model_id,
        "serial_number": info.serial or entry.data.get(CONF_INVERTER_SN) or None,
        "sw_version": _firmware(info),
        "configuration_url": "https://www.soliscloud.com/",
    }


def device_info(coordinator: SolisCoordinator, device: str) -> DeviceInfo:
    return DeviceInfo(**_fields(coordinator, device))


def register_inverter(hass: HomeAssistant, coordinator: SolisCoordinator) -> None:
    """Register the inverter before the platforms add their entities, so the
    battery and the logger can name it by its device id."""
    found = dr.async_get(hass).async_get_or_create(
        config_entry_id=coordinator.config_entry.entry_id, **_fields(coordinator, INVERTER))
    coordinator.inverter_device_id = found.id


class SolisEntity(CoordinatorEntity[SolisCoordinator]):
    """An entity with a fixed entity id under the driver prefix, so EMS finds
    it by name (``sensor.{prefix}_soc`` and so on) whatever the device is
    called."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: SolisCoordinator, platform: str, key: str, device: str = INVERTER) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        prefix = entry.data.get(CONF_PREFIX) or DEFAULT_PREFIX
        inverter_id = str(entry.data[CONF_INVERTER_ID])
        self._attr_unique_id = f"{inverter_id}_{key}"
        self._attr_translation_key = key
        self.entity_id = f"{platform}.{prefix}_{key}"
        self._attr_device_info = device_info(coordinator, device)
