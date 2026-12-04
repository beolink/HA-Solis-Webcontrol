"""Layout of the Solis dashboard, built from a plain description of the plants.

Free of Home Assistant on purpose, so the layout is tested without an
installation (tests/test_dashboard.py). dashboard.py looks the entities up
and hands this module one dict per plant:

    {"name": str, "entities": {key: entity_id}, "names": {key: name a person gave}}

The keys are the entities' own (sensor.py, binary_sensor.py, ...: the unique
id is "<inverter id>_<key>"). A key that is missing leaves its card out, so
an entity a person disabled is not drawn, and an inverter without PV inputs
gets no strings.

Six tabs: an overview with the house in cross-section (the integration's own
card, www/solis-house-card.js) and today's figures; energy per day, month,
year and in total; the grid per phase; the PV inputs; the battery; and the
system: model, serial numbers and firmware of the inverter, the battery and
the data logger, the inverter's status and the control.

With the integration's card file in place (www/solis-house-card.js) every
value is shown by its values card, with a blue "i" after the name that opens
what the value means and where it comes from (explanations.py). Without it,
on a YAML-mode dashboard, the same values are Home Assistant's own tiles and
entity rows, without the explanations.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from . import explanations

URL_PATH = "solis-webcontrol"   # Lovelace wants a hyphen in a dashboard's path
TITLE = "Solis"
ICON = "mdi:solar-power-variant"
CARD_TYPE = "custom:solis-house-card"
VALUES_TYPE = "custom:solis-values-card"

OVERVIEW_PATH = "overview"
ENERGY_PATH = "energy"
GRID_PATH = "grid"
SOLAR_PATH = "solar"
BATTERY_PATH = "battery"
SYSTEM_PATH = "system"
#: The tabs this module owns. Building again replaces them and keeps every
#: other tab a person added by hand.
OWN_PATHS = frozenset({OVERVIEW_PATH, ENERGY_PATH, GRID_PATH, SOLAR_PATH, BATTERY_PATH, SYSTEM_PATH})

PHASES = ("l1", "l2", "l3")
PERIODS = ("today", "month", "year", "total")

TEXT = {
    "sv": {
        "lang": "sv", "explain": "Förklaring", "more_info": "Mer info",
        "overview": "Översikt", "energy": "Energi", "grid": "Elnät", "solar": "Solceller", "battery": "Batteri",
        "system": "System", "now": "Just nu", "today": "Idag", "month": "Denna månad", "year": "I år",
        "total": "Totalt", "day": "Senaste dygnet", "daily": "Per dag, 30 dagar", "phases": "Faserna",
        "phase_power": "Effekt per fas", "phase_current": "Ström per fas", "string": "Sträng {n}",
        "strings": "Strängarna", "limits": "Gränser och inställningar", "soc": "Laddning",
        "devices": "Enheterna", "status": "Status", "control": "Styrning",
        "control_note": ("Styrningen är av som standard och inte provad mot en riktig växelriktare. "
                         "Läs README innan den slås på. När EMS ber om något väljs SolisCloud:s "
                         "Realtidsstyrning, och då slutar Solis AI styra."),
        "inverter": "Växelriktare", "battery_dev": "Batteri", "logger": "Datalogger", "model": "Modell",
        "model_id": "Modellkod", "serial": "Serienummer", "firmware": "Firmware", "maker": "Tillverkare",
    },
    "en": {
        "lang": "en", "explain": "Explanation", "more_info": "More info",
        "overview": "Overview", "energy": "Energy", "grid": "Grid", "solar": "Solar", "battery": "Battery",
        "system": "System", "now": "Right now", "today": "Today", "month": "This month", "year": "This year",
        "total": "In total", "day": "The last day", "daily": "Per day, 30 days", "phases": "The phases",
        "phase_power": "Power per phase", "phase_current": "Current per phase", "string": "String {n}",
        "strings": "The strings", "limits": "Limits and settings", "soc": "State of charge",
        "devices": "The devices", "status": "Status", "control": "Control",
        "control_note": ("Control is off by default and not tried on a real inverter. "
                         "Read the README before turning it on. Once EMS asks for something, SolisCloud's "
                         "Real-time Control is chosen, and Solis AI stops controlling."),
        "inverter": "Inverter", "battery_dev": "Battery", "logger": "Data logger", "model": "Model",
        "model_id": "Model code", "serial": "Serial number", "firmware": "Firmware", "maker": "Manufacturer",
    },
}

# What each period's figures are, in the same order everywhere.
_FLOWS = ("solar_energy", "grid_import", "grid_export", "battery_charge", "battery_discharge", "consumption")


def language(lang: str | None) -> str:
    return "sv" if str(lang or "").lower().startswith("sv") else "en"


def _heading(text: str, icon: str | None = None, subtitle: bool = False) -> dict[str, Any]:
    card: dict[str, Any] = {"type": "heading", "heading": text}
    if subtitle:
        card["heading_style"] = "subtitle"
    if icon:
        card["icon"] = icon
    return card


def _tile(entity_id: str, name: str | None, columns: int = 6) -> dict[str, Any]:
    card: dict[str, Any] = {"type": "tile", "entity": entity_id, "grid_options": {"columns": columns}}
    if name:
        card["name"] = name
    return card


def _tiles(plant: Mapping[str, Any], keys: Iterable[str], columns: int = 6) -> list[dict[str, Any]]:
    ents, names = plant["entities"], plant.get("names") or {}
    return [_tile(ents[k], names.get(k), columns) for k in keys if k in ents]


def _list(plant: Mapping[str, Any], keys: Iterable[str]) -> dict[str, Any] | None:
    ents, names = plant["entities"], plant.get("names") or {}
    rows = []
    for k in keys:
        if k in ents:
            rows.append({"entity": ents[k], "name": names[k]} if k in names else ents[k])
    return {"type": "entities", "entities": rows} if rows else None


def _values(plant: Mapping[str, Any], keys: Iterable[str], text: Mapping[str, str], with_card: bool,
            layout: str = "grid", columns: int = 6) -> list[dict[str, Any]]:
    """The values with these keys: one values card, each with its "i", or
    without the card file Home Assistant's tiles (grid) or one entities card
    (list). Keys the plant lacks are left out."""
    keys = [k for k in keys if k in plant["entities"]]
    if not keys:
        return []
    if not with_card:
        if layout == "list":
            card = _list(plant, keys)
            return [card] if card else []
        return _tiles(plant, keys, columns)
    ents, names = plant["entities"], plant.get("names") or {}
    items = []
    for k in keys:
        item: dict[str, Any] = {"entity": ents[k]}
        if k in names:
            item["name"] = names[k]
        if explained := explanations.explain(k, text["lang"]):
            item["explanation"] = explained
            item["source"] = explanations.source(k, text["lang"])
        items.append(item)
    return [{"type": VALUES_TYPE, "layout": layout, "explain": text["explain"], "more_info": text["more_info"],
             "items": items}]


def _graph(plant: Mapping[str, Any], keys: Iterable[str], title: str | None = None,
           hours: int = 24) -> dict[str, Any] | None:
    ents = plant["entities"]
    ids = [ents[k] for k in keys if k in ents]
    if not ids:
        return None
    card: dict[str, Any] = {"type": "history-graph", "hours_to_show": hours, "entities": ids}
    if title:
        card["title"] = title
    return card


def _section(*cards: dict[str, Any] | None, span: int | None = None) -> dict[str, Any] | None:
    body = [c for c in cards if c]
    # a section that only has its heading is left out
    if not [c for c in body if c.get("type") != "heading"]:
        return None
    section: dict[str, Any] = {"type": "grid", "cards": body}
    if span:
        section["column_span"] = span
    return section


def _named(plants: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [p for p in plants or [] if isinstance(p, Mapping) and p.get("entities")]


def _title(base: str, plant: Mapping[str, Any], several: bool) -> str:
    return f"{base}, {plant['name']}" if several else base


def house_card(plant: Mapping[str, Any]) -> dict[str, Any] | None:
    """The cross-section card, with each role's entity given outright."""
    ents = plant["entities"]
    if "grid_power" not in ents:
        return None
    roles = {"solar": "solar_power", "grid": "grid_power", "battery": "battery_power", "house": "consumption_power",
             "soc": "soc", "backup": "backup_load_power", "usable": "battery_usable_energy",
             "capacity": "battery_capacity", "strategy": "strategy", "dispatch": "dispatch", "online": "online",
             "solar_today": "solar_energy_today", "import_today": "grid_import_today",
             "export_today": "grid_export_today"}
    entities = {role: ents[key] for role, key in roles.items() if key in ents}
    strings = []
    n = 1
    while f"pv{n}_power" in ents:
        strings.append(ents[f"pv{n}_power"])
        n += 1
    if strings:
        entities["strings"] = strings
    return {"type": CARD_TYPE, "entities": entities}


def overview_sections(plant: Mapping[str, Any], text: Mapping[str, str], several: bool,
                      with_card: bool) -> list[dict[str, Any]]:
    out = []
    card = house_card(plant) if with_card else None
    if card:
        out.append(_section(_heading(_title(text["overview"], plant, several), "mdi:home-lightning-bolt"), card,
                            span=2))
    out.append(_section(
        _heading(_title(text["now"], plant, several) if not card else text["now"], "mdi:flash"),
        *_values(plant, ("solar_power", "grid_power", "battery_power", "consumption_power", "soc", "battery_state",
                         "battery_usable_energy", "strategy", "solis_ai"), text, with_card)))
    out.append(_section(
        _heading(text["today"], "mdi:calendar-today"),
        *_values(plant, [f"{f}_today" for f in _FLOWS], text, with_card)))
    out.append(_section(
        _heading(text["day"], "mdi:chart-line"),
        _graph(plant, ("solar_power", "grid_power", "battery_power", "consumption_power")),
        _graph(plant, ("soc",))))
    return [s for s in out if s]


def energy_sections(plant: Mapping[str, Any], text: Mapping[str, str], several: bool,
                    with_card: bool = False) -> list[dict[str, Any]]:
    out = []
    for period in PERIODS:
        out.append(_section(
            _heading(_title(text[period], plant, several), "mdi:counter"),
            *_values(plant, [f"{f}_{period}" for f in _FLOWS], text, with_card)))
    ents = plant["entities"]
    totals = [ents[f"{f}_total"] for f in _FLOWS if f"{f}_total" in ents]
    if totals:
        out.append(_section(_heading(text["daily"], "mdi:chart-bar"), {
            "type": "statistics-graph", "entities": totals, "period": "day", "days_to_show": 30,
            "stat_types": ["change"], "chart_type": "bar"}, span=2))
    return [s for s in out if s]


def grid_sections(plant: Mapping[str, Any], text: Mapping[str, str], several: bool,
                  with_card: bool = False) -> list[dict[str, Any]]:
    out = [_section(
        _heading(_title(text["phases"], plant, several), "mdi:transmission-tower"),
        *_values(plant, ("grid_power",), text, with_card, columns=12),
        *_values(plant, [f"grid_power_{p}" for p in PHASES], text, with_card, columns=4),
        *_values(plant, [f"grid_current_{p}" for p in PHASES], text, with_card, columns=4),
        *_values(plant, [f"grid_voltage_{p}" for p in PHASES], text, with_card, columns=4),
        *_values(plant, ("grid_frequency", "grid_power_factor"), text, with_card))]
    out.append(_section(
        _heading(text["day"], "mdi:chart-line"),
        _graph(plant, [f"grid_power_{p}" for p in PHASES], text["phase_power"]),
        _graph(plant, [f"grid_current_{p}" for p in PHASES], text["phase_current"])))
    return [s for s in out if s]


def _string_count(plant: Mapping[str, Any]) -> int:
    n = 0
    while f"pv{n + 1}_power" in plant["entities"]:
        n += 1
    return n


def solar_sections(plant: Mapping[str, Any], text: Mapping[str, str], several: bool,
                   with_card: bool = False) -> list[dict[str, Any]]:
    out = [_section(
        _heading(_title(text["solar"], plant, several), "mdi:solar-panel"),
        *_values(plant, ("solar_power", "solar_energy_today", "pv_capacity", "solar_energy_total"), text, with_card))]
    count = _string_count(plant)
    if count:
        cards: list[dict[str, Any] | None] = [_heading(text["strings"], "mdi:solar-panel-large")]
        for n in range(1, count + 1):
            cards.append(_heading(text["string"].format(n=n), subtitle=True))
            cards += _values(plant, (f"pv{n}_power", f"pv{n}_voltage", f"pv{n}_current"), text, with_card, columns=4)
        out.append(_section(*cards))
        out.append(_section(_heading(text["day"], "mdi:chart-line"),
                            _graph(plant, [f"pv{n}_power" for n in range(1, count + 1)])))
    return [s for s in out if s]


def battery_sections(plant: Mapping[str, Any], text: Mapping[str, str], several: bool,
                     with_card: bool = False) -> list[dict[str, Any]]:
    out = [_section(
        _heading(_title(text["battery"], plant, several), "mdi:home-battery"),
        *_values(plant, ("soc", "battery_state", "battery_power", "battery_usable_energy", "battery_stored_energy",
                         "battery_capacity", "battery_soh", "battery_alarm"), text, with_card))]
    out.append(_section(
        _heading(text["limits"], "mdi:tune-vertical"),
        *_values(plant, ("max_charge_power", "max_discharge_power", "bms_charge_current_limit",
                         "bms_discharge_current_limit", "overdischarge_soc", "force_charge_soc", "offgrid_soc",
                         "battery_voltage", "bms_voltage", "bms_charge_voltage", "battery_current"),
                 text, with_card, "list")))
    out.append(_section(
        _heading(text["day"], "mdi:chart-line"),
        _graph(plant, ("soc",), text["soc"]),
        _graph(plant, ("battery_power",))))
    return [s for s in out if s]


def _device_table(text: Mapping[str, str], entity_id: str, title: str, rows: Iterable[tuple[str, str]]) -> str:
    """A markdown table of a device's facts, read from the device registry by
    the markdown card's template when it is shown."""
    lines = [f"{{% set d = device_id('{entity_id}') %}}", f"### {title}", "", "| | |", "|---|---|"]
    for label, attr in rows:
        lines.append(f"| {text[label]} | {{{{ device_attr(d, '{attr}') or '–' }}}} |")
    return "\n".join(lines)


def system_sections(plant: Mapping[str, Any], text: Mapping[str, str], several: bool,
                    with_card: bool = False) -> list[dict[str, Any]]:
    ents = plant["entities"]
    tables = []
    anchor = ents.get("grid_power") or ents.get("online")
    if anchor:
        tables.append(_device_table(text, anchor, text["inverter"], (
            ("model", "model"), ("model_id", "model_id"), ("serial", "serial_number"), ("firmware", "sw_version"))))
    if "soc" in ents:
        tables.append(_device_table(text, ents["soc"], text["battery_dev"], (
            ("model", "model"), ("maker", "manufacturer"), ("serial", "serial_number"))))
    if "logger_online" in ents:
        tables.append(_device_table(text, ents["logger_online"], text["logger"], (
            ("model", "model"), ("serial", "serial_number"))))
    out = []
    if tables:
        out.append(_section(_heading(_title(text["devices"], plant, several), "mdi:information-outline"),
                            {"type": "markdown", "content": "\n\n".join(tables)}))
    out.append(_section(
        _heading(text["status"], "mdi:list-status"),
        *_values(plant, ("inverter_status", "online", "logger_online", "dispatch", "strategy", "storage_mode",
                         "inverter_temperature", "rated_power", "pv_capacity", "battery_capacity", "export_limit",
                         "power_limit", "commissioned", "warranty_until", "last_update"),
                 text, with_card, "list")))
    out.append(_section(
        _heading(text["control"], "mdi:remote"),
        {"type": "markdown", "content": text["control_note"]} if "control_enabled" in ents else None,
        *_values(plant, ("solis_ai", "control_enabled", "battery_power_setpoint", "last_command", "following",
                         "grid_power_limit"), text, with_card, "list")))
    return [s for s in out if s]


_TABS = (
    (OVERVIEW_PATH, "overview", ICON, 3, overview_sections),
    (ENERGY_PATH, "energy", "mdi:lightning-bolt", 4, energy_sections),
    (GRID_PATH, "grid", "mdi:transmission-tower", 2, grid_sections),
    (SOLAR_PATH, "solar", "mdi:solar-panel", 3, solar_sections),
    (BATTERY_PATH, "battery", "mdi:home-battery", 3, battery_sections),
    (SYSTEM_PATH, "system", "mdi:information-outline", 3, system_sections),
)


def build_dashboard(plants: Iterable[Mapping[str, Any]], lang: str | None,
                    house_card: bool = True) -> dict[str, Any]:
    """The whole dashboard, each tab only when there is something on it."""
    named = _named(plants)
    text = TEXT[language(lang)]
    several = len(named) > 1
    views: list[dict[str, Any]] = []
    for path, key, icon, columns, builder in _TABS:
        sections = [s for plant in named for s in builder(plant, text, several, house_card)]
        if sections:
            views.append({"title": text[key], "path": path, "icon": icon, "type": "sections",
                          "max_columns": columns, "sections": sections})
    return {"title": TITLE, "views": views}


def plants_shown(plants: Iterable[Mapping[str, Any]]) -> int:
    return len(_named(plants))


def merge(existing: Mapping[str, Any] | None, generated: Mapping[str, Any]) -> dict[str, Any]:
    """Put the generated tabs first and keep everything else a person added."""
    config: dict[str, Any] = {}
    kept: list[Any] = []
    if isinstance(existing, Mapping):
        # A strategy would make Lovelace pass over the tabs written here.
        config = {k: v for k, v in existing.items() if k not in ("views", "strategy")}
        old = existing.get("views")
        kept = [v for v in (old if isinstance(old, list) else [])
                if not (isinstance(v, Mapping) and v.get("path") in OWN_PATHS)]
    config.setdefault("title", generated.get("title", TITLE))
    config["views"] = list(generated.get("views") or []) + kept
    return config


def without_own(existing: Mapping[str, Any] | None) -> dict[str, Any]:
    return merge(existing, {"title": TITLE, "views": []})


def notification_text(lang: str | None, plants: int, kept_tabs: int = 0) -> str:
    swedish = language(lang) == "sv"
    if plants:
        if swedish:
            what = "1 anläggning" if plants == 1 else f"{plants} anläggningar"
            return f"Dashboarden {TITLE} visar nu {what}. [Öppna den](/{URL_PATH})"
        what = "1 plant" if plants == 1 else f"{plants} plants"
        return f"The {TITLE} dashboard now shows {what}. [Open it](/{URL_PATH})"
    if kept_tabs:
        if swedish:
            return (f"Anläggningarna är borttagna från dashboarden {TITLE}. Dina egna flikar står kvar. "
                    f"[Öppna den](/{URL_PATH})")
        return f"The plants are off the {TITLE} dashboard. The tabs you added are still there. [Open it](/{URL_PATH})"
    if swedish:
        return f"Dashboarden {TITLE} är borttagen."
    return f"The {TITLE} dashboard is removed."
