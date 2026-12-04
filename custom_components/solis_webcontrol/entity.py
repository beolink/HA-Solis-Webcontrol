"""The device and the base entity every platform shares."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_INVERTER_ID, CONF_INVERTER_SN, CONF_PREFIX, DEFAULT_PREFIX, DOMAIN
from .coordinator import SolisCoordinator


class SolisEntity(CoordinatorEntity[SolisCoordinator]):
    """An entity with a fixed entity id under the driver prefix, so EMS finds
    it by name (``sensor.{prefix}_soc`` and so on) whatever the device is
    called."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: SolisCoordinator, platform: str, key: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        prefix = entry.data.get(CONF_PREFIX) or DEFAULT_PREFIX
        inverter_id = str(entry.data[CONF_INVERTER_ID])
        self._attr_unique_id = f"{inverter_id}_{key}"
        self._attr_translation_key = key
        self.entity_id = f"{platform}.{prefix}_{key}"
        t = coordinator.data.telemetry if coordinator.data else None
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, inverter_id)},
            name=entry.title,
            manufacturer="Solis (Ginlong)",
            model=(t.model if t and t.model else "Hybrid inverter") + " (web portal)",
            serial_number=entry.data.get(CONF_INVERTER_SN),
            sw_version=(f"HMI {t.hmi_version}, DSP {t.dsp_version}" if t and t.hmi_version else None),
            configuration_url="https://www.soliscloud.com/",
        )
