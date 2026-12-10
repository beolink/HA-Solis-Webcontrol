"""Solis Webcontrol: a Solis hybrid inverter through the SolisCloud web portal.

A temporary bridge until Solis grants access to the official SolisCloud API.
It logs in to www.soliscloud.com with the plant owner's user name and
password, the way the portal's own page does (client.py, PROTOCOL.md), and
publishes the telemetry EMS Steward reads under its contract names
(``sensor.{prefix}_soc``, ``_battery_power``, ``_grid_power``,
``_solar_power``, ``_consumption_power``).

It also takes the EMS inverter contract's setpoint
(``number.{prefix}_battery_power_setpoint``), only while
``switch.{prefix}_control_enabled`` is on, and writes it to the inverter's
time slot 6 through the official SolisCloud API where the owner gave an API
key (slots.py, openapi.py), or as the portal's Real-time Control otherwise
(control.py).
"""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_create_clientsession, async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util

from .client import SolisWebClient
from .const import (
    CONF_API_KEY_ID,
    CONF_API_SECRET,
    CONF_CONTROL_METHOD,
    CONF_DASHBOARD,
    CONF_INVERTER_SN,
    CONF_PASSWORD,
    CONF_USERNAME,
    DASHBOARD_PENDING,
    DOMAIN,
    METHOD_REALTIME,
)
from .coordinator import SolisCoordinator
from .entity import register_inverter
from .stats import async_setup_stats, async_stop_stats

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.SWITCH, Platform.NUMBER]

type SolisConfigEntry = ConfigEntry[SolisCoordinator]


def _slot_store(hass: HomeAssistant, entry_id: str) -> Store:
    """What slot control left on the inverter (slot 6 ours, the owner's grid
    charging bit), kept across restarts so a slot is never left running."""
    return Store(hass, 1, f"{DOMAIN}.{entry_id}.slots")


async def _slot_control(hass: HomeAssistant, entry: ConfigEntry):
    """Slot control when the owner gave an API key and did not choose
    Real-time Control; None for Real-time Control."""
    config = {**entry.data, **entry.options}
    key_id, secret = config.get(CONF_API_KEY_ID), config.get(CONF_API_SECRET)
    if not key_id or not secret or config.get(CONF_CONTROL_METHOD) == METHOD_REALTIME:
        return None
    # Imported here: a plant without a key never loads them.
    from .openapi import SolisOpenApi
    from .slots import SlotController

    store = _slot_store(hass, entry.entry_id)
    saved = await store.async_load() or {}
    api = SolisOpenApi(async_get_clientsession(hass), key_id, secret, entry.data.get(CONF_INVERTER_SN, ""))
    return SlotController(api, saved=saved, save=store.async_save)


def utc_offset_h() -> float:
    offset = dt_util.now().utcoffset()
    return offset.total_seconds() / 3600 if offset else 0.0


async def async_setup_entry(hass: HomeAssistant, entry: SolisConfigEntry) -> bool:
    # A session of its own: the portal's cookie must not sit in Home
    # Assistant's shared session.
    client = SolisWebClient(async_create_clientsession(hass), entry.data[CONF_USERNAME],
                            entry.data[CONF_PASSWORD], utc_offset_h=utc_offset_h())
    if CONF_DASHBOARD not in entry.options:
        # The dashboard is on until a person unticks it (Configure): a plant
        # that never had the choice saved gets it ticked, and built below.
        # Before the update listener is added, so this does not reload.
        hass.config_entries.async_update_entry(entry, options={**entry.options, CONF_DASHBOARD: True})
        hass.data.setdefault(DASHBOARD_PENDING, set()).add(entry.entry_id)
    # Anonymous daily report, off until the owner ticks it (the last step of
    # setup, or Configure). Armed before the first call that can raise, so a
    # plant whose portal is away still reports; stopped from
    # async_unload_entry. What goes in it: stats.py, and the privacy page the
    # option's text links to.
    integration = await async_get_integration(hass, DOMAIN)
    await async_setup_stats(hass, entry, DOMAIN, str(integration.version))
    coordinator = SolisCoordinator(hass, entry, client, await _slot_control(hass, entry))
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    register_inverter(hass, coordinator)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # The switch and the setpoint are restored: from the next poll a slot
    # left from before the restart is taken up or taken off.
    coordinator.control.mark_ready()
    entry.async_on_unload(entry.add_update_listener(_options_changed))
    if entry.options.get(CONF_DASHBOARD) or entry.entry_id in hass.data.get(DASHBOARD_PENDING, ()):
        # Imported here, so a house without the dashboard never loads it.
        from . import dashboard

        if entry.options.get(CONF_DASHBOARD):
            # The card's file is served on every start; a newer version
            # bumps its resource's cache-busting tag.
            await dashboard.async_register_card(hass)
        # The options were just saved: built (or taken away) now that the
        # entities are what the new options make them.
        await dashboard.async_apply_pending(hass, entry.entry_id)
        if entry.options.get(CONF_DASHBOARD):
            # A new version that builds it differently: built again.
            await dashboard.async_refresh_if_changed(hass)
    return True


async def _options_changed(hass: HomeAssistant, entry: SolisConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: SolisConfigEntry) -> bool:
    await async_stop_stats(hass, entry, DOMAIN)
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: SolisConfigEntry) -> None:
    hass.data.get(DASHBOARD_PENDING, set()).discard(entry.entry_id)
    store = _slot_store(hass, entry.entry_id)
    if ((await store.async_load()) or {}).get("owned"):
        _LOGGER.warning("Removed while battery control had the inverter's time slot 6: check in SolisCloud that "
                        "charge and discharge slot 6 are off, or they run again at the same time every day")
    await store.async_remove()
    if entry.options.get(CONF_DASHBOARD):
        # Off the dashboard with it, and the dashboard too if it was the last.
        from . import dashboard

        await dashboard.async_apply_safely(hass, exclude=entry.entry_id)
