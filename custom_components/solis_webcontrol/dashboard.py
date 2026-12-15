"""The Solis dashboard as a dashboard strategy, and the house card.

Nothing is written to Lovelace. The card file (www/solis-house-card.js) is
served by the integration and loaded in the frontend through
``frontend.add_extra_js_url``, the call Home Assistant offers custom
integrations for this. The same file defines a dashboard strategy,
``custom:solis-webcontrol``. A dashboard that a person makes (Settings,
Dashboards) and gives that strategy is drawn from the plants' entities each
time it is opened, from the layout the websocket command below returns
(dashboard_views.py). Nothing is stored, so there is nothing to overwrite.
To change it by hand, Home Assistant's own *Take control* turns it into an
ordinary dashboard that belongs to the person.

A failure here only means there is no card or strategy; it never touches
the inverter's entities.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.components import frontend, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.loader import async_get_integration

from . import dashboard_views as views
from .const import CARD_FILE, CARD_URL, CONF_INVERTER_ID, DOMAIN

_LOGGER = logging.getLogger(__name__)

_READY = f"{DOMAIN}_frontend_ready"
WS_DASHBOARD = f"{DOMAIN}/dashboard"


async def async_setup_frontend(hass: HomeAssistant) -> None:
    """Serve the card file, load it in the frontend and answer the strategy.
    Once per start, whichever plant is set up first."""
    if hass.data.get(_READY):
        return
    hass.data[_READY] = True
    try:
        path = Path(__file__).parent / "www" / CARD_FILE
        await hass.http.async_register_static_paths([StaticPathConfig(CARD_URL, str(path), False)])
        websocket_api.async_register_command(hass, ws_dashboard)
        if "frontend" in hass.config.components:
            version = (await async_get_integration(hass, DOMAIN)).version
            # A new version gets a new address, so no browser keeps the old file.
            frontend.add_extra_js_url(hass, f"{CARD_URL}?v={version}")
    except Exception as err:  # noqa: BLE001 - the card must never break the integration
        _LOGGER.warning("Could not serve the Solis card and dashboard strategy: %s", err)


def plants(hass: HomeAssistant) -> list[dict[str, Any]]:
    """One plain dict per plant, as dashboard_views expects. Read off the
    registries alone, so a plant whose portal is away for the moment keeps
    its place."""
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    found: list[dict[str, Any]] = []
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.disabled_by or CONF_INVERTER_ID not in entry.data:
            continue
        prefix = f"{entry.data[CONF_INVERTER_ID]}_"
        entities: dict[str, str] = {}
        names: dict[str, str] = {}
        for item in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
            # Leave out what a person switched off or hid, as the built-in
            # dashboards do.
            if item.disabled_by or item.hidden_by or not item.unique_id.startswith(prefix):
                continue
            key = item.unique_id[len(prefix):]
            entities[key] = item.entity_id
            if item.name:
                names[key] = item.name
        devices = [d for d in dr.async_entries_for_config_entry(dev_reg, entry.entry_id) if d.via_device_id is None]
        name = (devices[0].name_by_user or devices[0].name) if devices else None
        found.append({"name": name or entry.title, "entities": entities, "names": names})
    return found


@websocket_api.websocket_command({vol.Required("type"): WS_DASHBOARD, vol.Optional("language"): str})
@callback
def ws_dashboard(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The strategy's layout: the plants' tabs in the asker's language. Only
    entity ids and the integration's own texts, so it needs no admin."""
    lang = msg.get("language") or hass.config.language
    connection.send_result(msg["id"], views.build_dashboard(plants(hass), lang))
