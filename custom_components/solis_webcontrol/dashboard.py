"""Build, rebuild and take away the Solis dashboard.

The layout is dashboard_views.py; this file finds the entities, serves the
house card and talks to Lovelace. A plant is on the dashboard when its entry
has the option ticked (Configure), and the dashboard is built when that
dialog is saved. It is also built again when the integration starts and
would now build something else than it last did (a new version, a plant
that gained entities): otherwise an update never reached it, explanations
and notes included. What a person changed on its own tabs by hand stays
until then. Removing the last plant takes the
dashboard away again, unless a person added tabs of their own to it, which
are kept.

Home Assistant has no public call for creating a dashboard, so the storage
collection behind Settings > Dashboards is reached through the websocket
command that lists dashboards, the same collection the frontend writes to
(the Pylontech and CTC integrations do the same). What comes out is an
ordinary dashboard: it is in the sidebar and in Settings, and it can be
edited by hand. A failure only means there is no dashboard; it never touches
the inverter's entities.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store
from homeassistant.loader import async_get_integration

from . import dashboard_views as views
from .const import CARD_FILE, CARD_URL, CONF_DASHBOARD, CONF_INVERTER_ID, DASHBOARD_PENDING, DOMAIN, NAME

_LOGGER = logging.getLogger(__name__)

NOTIFICATION_ID = f"{DOMAIN}_dashboard"
_STORE_KEY = f"{DOMAIN}.dashboard"
_LOCK_KEY = f"{DOMAIN}_dashboard_lock"
_STATIC_KEY = f"{DOMAIN}_card_served"
_LOVELACE = "lovelace"
_WEBSOCKET = "websocket_api"
_COMMANDS = ("lovelace/dashboards/list", "lovelace/dashboards/create")


def _attr(obj: Any, name: str) -> Any:
    """A field of LovelaceData: an attribute today, a key in older cores."""
    if isinstance(obj, dict):
        return obj.get(name)
    return getattr(obj, name, None)


async def async_register_card(hass: HomeAssistant) -> bool:
    """Serve the house card and list it as a module resource on storage-mode
    Lovelace (YAML-mode users list it by hand, README). True when it is in
    place."""
    try:
        if not hass.data.get(_STATIC_KEY):
            from homeassistant.components.http import StaticPathConfig

            path = Path(__file__).parent / "www" / CARD_FILE
            await hass.http.async_register_static_paths([StaticPathConfig(CARD_URL, str(path), False)])
            hass.data[_STATIC_KEY] = True
        lovelace = hass.data.get(_LOVELACE)
        resources = _attr(lovelace, "resources") if lovelace is not None else None
        if resources is None or not hasattr(resources, "async_create_item"):
            _LOGGER.info("Lovelace resources are not writable here: add %s as a module resource by hand", CARD_URL)
            return False
        if not getattr(resources, "loaded", True):
            await resources.async_load()
            resources.loaded = True
        version = (await async_get_integration(hass, DOMAIN)).version
        versioned = f"{CARD_URL}?v={version}"
        existing = next((item for item in resources.async_items()
                         if str(item.get("url", "")).startswith(CARD_URL)), None)
        if existing is None:
            await resources.async_create_item({"res_type": "module", "url": versioned})
        elif existing.get("url") != versioned:
            await resources.async_update_item(existing["id"], {"url": versioned})
        return True
    except Exception as err:  # noqa: BLE001 - the card must never break the integration
        _LOGGER.warning("Could not serve the Solis house card: %s", err)
        return False


def _collect(hass: HomeAssistant, exclude: str | None = None) -> list[dict[str, Any]]:
    """One plain dict per plant that is to be on the dashboard, as
    dashboard_views expects. Read off the registries alone, so a plant whose
    portal is away for the moment keeps its place."""
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    plants: list[dict[str, Any]] = []
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.entry_id == exclude or not entry.options.get(CONF_DASHBOARD):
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
        plants.append({"name": name or entry.title, "entities": entities, "names": names})
    return plants


def _dashboards(hass: HomeAssistant) -> dict | None:
    data = hass.data.get(_LOVELACE)
    found = data.get("dashboards") if isinstance(data, dict) else getattr(data, "dashboards", None)
    return found if isinstance(found, dict) else None


def _collection(hass: HomeAssistant) -> Any:
    """The collection behind Settings > Dashboards, found through its
    websocket commands: the list command is a bound method of the wrapper
    that holds it; create is the same method wrapped by decorators that keep
    __wrapped__."""
    handlers = hass.data.get(_WEBSOCKET)
    if not isinstance(handlers, dict):
        return None
    for command in _COMMANDS:
        registered = handlers.get(command)
        handler = registered[0] if isinstance(registered, tuple) and registered else None
        for _ in range(6):
            if handler is None:
                break
            found = getattr(getattr(handler, "__self__", None), "storage_collection", None)
            if found is not None and hasattr(found, "async_create_item"):
                return found
            handler = getattr(handler, "__wrapped__", None)
    return None


def _item_id(collection: Any) -> str | None:
    try:
        items = collection.async_items()
    except Exception:  # noqa: BLE001 - a collection that changed shape has no item of ours
        return None
    for item in items:
        if isinstance(item, dict) and item.get("url_path") == views.URL_PATH:
            return item.get("id")
    return None


async def _load(dashboard: Any) -> Any:
    try:
        return await dashboard.async_load(False)
    except HomeAssistantError:  # ConfigNotFound: never saved before
        return None


async def _build(hass: HomeAssistant, store: Store, plants: list[dict[str, Any]], lang: str) -> None:
    dashboards = _dashboards(hass)
    if dashboards is None:
        raise HomeAssistantError("Lovelace is not loaded, so no dashboard can be made")
    dashboard = dashboards.get(views.URL_PATH)
    if dashboard is None:
        collection = _collection(hass)
        if collection is None:
            raise HomeAssistantError(
                f"could not create a dashboard; add one at /{views.URL_PATH} by hand "
                "(Settings, Dashboards) and save the integration's options again")
        await collection.async_create_item({
            "url_path": views.URL_PATH, "title": views.TITLE, "icon": views.ICON,
            "show_in_sidebar": True, "require_admin": False})
        await store.async_save({"created": True})
        dashboard = dashboards.get(views.URL_PATH)
    if dashboard is None or getattr(dashboard, "mode", None) != "storage":
        raise HomeAssistantError(f"/{views.URL_PATH} is not a dashboard that can be written to")
    config = await _generated(hass, plants, lang)
    await dashboard.async_save(views.merge(await _load(dashboard), config))
    await store.async_save({**(await store.async_load() or {}), "built": _fingerprint(config)})


async def _generated(hass: HomeAssistant, plants: list[dict[str, Any]], lang: str) -> dict[str, Any]:
    card = await async_register_card(hass)
    return views.build_dashboard(plants, lang, house_card=card)


def _fingerprint(config: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(config, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


async def _take_away(hass: HomeAssistant, store: Store) -> int | None:
    """Take the plants' tabs off, and the dashboard with them when this
    integration made it and nothing else is on it. Returns how many tabs of a
    person's own were kept, or None when there was nothing to change."""
    dashboards = _dashboards(hass)
    dashboard = dashboards.get(views.URL_PATH) if dashboards is not None else None
    if dashboard is None or getattr(dashboard, "mode", None) != "storage":
        return None
    existing = await _load(dashboard)
    if not isinstance(existing, dict):
        existing = None
    if existing is None:
        kept: list[Any] = []
    else:
        stripped = views.without_own(existing)
        kept = stripped["views"]
        if len(kept) == len(existing.get("views") or []) and kept:
            return None  # none of the tabs were ours
    if kept:
        await dashboard.async_save(stripped)
        return len(kept)
    made_here = bool((await store.async_load() or {}).get("created"))
    collection = _collection(hass) if made_here else None
    item_id = _item_id(collection) if collection is not None else None
    if item_id is not None:
        await collection.async_delete_item(item_id)
        await store.async_save({"created": False})
    elif existing is not None:
        await dashboard.async_save(views.without_own(existing))
    return 0


def _notify(hass: HomeAssistant, text: str) -> None:
    from homeassistant.components import persistent_notification

    persistent_notification.async_create(hass, text, title=NAME, notification_id=NOTIFICATION_ID)


async def async_apply(hass: HomeAssistant, exclude: str | None = None) -> int:
    """Make the dashboard show the plants that are to be on it now. Returns
    how many it shows; raises HomeAssistantError when it could not be
    written."""
    lock = hass.data.setdefault(_LOCK_KEY, asyncio.Lock())
    lang = hass.config.language
    async with lock:
        store: Store = Store(hass, 1, _STORE_KEY)
        plants = _collect(hass, exclude)
        shown = views.plants_shown(plants)
        if shown:
            await _build(hass, store, plants, lang)
            _LOGGER.info("Dashboard /%s built with %s plants", views.URL_PATH, shown)
            _notify(hass, views.notification_text(lang, shown))
            return shown
        kept = await _take_away(hass, store)
        if kept is not None:
            _LOGGER.info("The plants are off the dashboard /%s", views.URL_PATH)
            _notify(hass, views.notification_text(lang, 0, kept))
    return 0


async def async_apply_safely(hass: HomeAssistant, exclude: str | None = None) -> None:
    """The same, for where a dashboard must never break what called it."""
    try:
        await async_apply(hass, exclude)
    except HomeAssistantError as err:
        _LOGGER.warning("The dashboard was not built: %s", err)
        _notify(hass, f"{views.TITLE}: {err}")
    except Exception:  # noqa: BLE001 - a dashboard must never break the integration
        _LOGGER.exception("Could not build the dashboard")


async def async_refresh_if_changed(hass: HomeAssistant) -> None:
    """At start: build the dashboard again when the code would now build
    something else than it last did, so an update reaches it. Nothing
    happens when it would come out the same, so hand edits stay."""
    try:
        lock = hass.data.setdefault(_LOCK_KEY, asyncio.Lock())
        async with lock:
            store: Store = Store(hass, 1, _STORE_KEY)
            plants = _collect(hass)
            if not views.plants_shown(plants):
                return
            dashboards = _dashboards(hass)
            if dashboards is None or dashboards.get(views.URL_PATH) is None:
                return   # never built, or taken away by hand: only the options build it
            config = await _generated(hass, plants, hass.config.language)
            if (await store.async_load() or {}).get("built") == _fingerprint(config):
                return
            await _build(hass, store, plants, hass.config.language)
            _LOGGER.info("Dashboard /%s built again: this version builds it differently", views.URL_PATH)
    except Exception:  # noqa: BLE001 - a dashboard must never break the integration
        _LOGGER.exception("Could not bring the dashboard up to date")


def async_request(hass: HomeAssistant, entry_id: str) -> None:
    """Ask for the dashboard to be built once this entry, about to reload,
    has its entities again (async_apply_pending, from its set-up)."""
    hass.data.setdefault(DASHBOARD_PENDING, set()).add(entry_id)


async def async_apply_pending(hass: HomeAssistant, entry_id: str) -> None:
    pending = hass.data.get(DASHBOARD_PENDING)
    if pending and entry_id in pending:
        pending.discard(entry_id)
        await async_apply_safely(hass)
