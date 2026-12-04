"""The dashboard's layout, without Home Assistant."""

from __future__ import annotations

from custom_components.solis_webcontrol import dashboard_views as views


def _plant(keys, name="Test plant"):
    return {"name": name, "entities": {k: f"sensor.solis_{k}" for k in keys}, "names": {}}


ALL = ["soc", "battery_power", "grid_power", "solar_power", "consumption_power", "battery_state",
       "battery_usable_energy", "strategy", "dispatch", "online", "logger_online", "battery_capacity",
       "control_enabled", "battery_power_setpoint", "last_command",
       *[f"{f}_{p}" for f in ("solar_energy", "grid_import", "grid_export", "battery_charge", "battery_discharge",
                              "consumption") for p in ("today", "month", "year", "total")],
       *[f"grid_{q}_{p}" for q in ("power", "current", "voltage") for p in ("l1", "l2", "l3")],
       *[f"pv{n}_{q}" for n in (1, 2, 3, 4) for q in ("power", "voltage", "current")]]


def _cards(view):
    return [c for s in view["sections"] for c in s["cards"]]


def test_six_tabs_and_the_house_first() -> None:
    d = views.build_dashboard([_plant(ALL)], "sv")
    assert [v["path"] for v in d["views"]] == ["overview", "energy", "grid", "solar", "battery", "system"]
    assert d["views"][0]["title"] == "Översikt"
    first = d["views"][0]["sections"][0]
    house = first["cards"][1]
    assert house["type"] == views.CARD_TYPE and first["column_span"] == 2
    assert house["entities"]["grid"] == "sensor.solis_grid_power"
    assert house["entities"]["strings"] == [f"sensor.solis_pv{n}_power" for n in (1, 2, 3, 4)]


def test_without_the_card_resource_the_overview_has_no_house() -> None:
    d = views.build_dashboard([_plant(ALL)], "en", house_card=False)
    assert all(c["type"] != views.CARD_TYPE for c in _cards(d["views"][0]))
    assert d["views"][0]["title"] == "Overview"


def test_strings_get_a_row_each() -> None:
    d = views.build_dashboard([_plant(ALL)], "sv")
    solar = next(v for v in d["views"] if v["path"] == "solar")
    headings = [c["heading"] for c in _cards(solar) if c["type"] == "heading"]
    assert [h for h in headings if h.startswith("Sträng ")] == ["Sträng 1", "Sträng 2", "Sträng 3", "Sträng 4"]


def test_a_missing_entity_leaves_its_card_out() -> None:
    keys = [k for k in ALL if not k.startswith("pv") and not k.startswith("grid_current")]
    d = views.build_dashboard([_plant(keys)], "en")
    ids = str(d)
    assert "pv1_power" not in ids and "grid_current_l1" not in ids
    solar = next(v for v in d["views"] if v["path"] == "solar")
    assert not any(c.get("heading", "").startswith("String") for c in _cards(solar))


def test_the_system_tab_reads_the_devices() -> None:
    d = views.build_dashboard([_plant(ALL)], "sv")
    system = next(v for v in d["views"] if v["path"] == "system")
    md = next(c for c in _cards(system) if c["type"] == "markdown")["content"]
    assert "device_id('sensor.solis_grid_power')" in md and "serial_number" in md and "sw_version" in md
    assert "device_id('sensor.solis_soc')" in md and "device_id('sensor.solis_logger_online')" in md


def test_two_plants_are_told_apart() -> None:
    d = views.build_dashboard([_plant(ALL, "A"), _plant(ALL, "B")], "en")
    headings = [c["heading"] for c in _cards(d["views"][1]) if c["type"] == "heading"]
    assert "Today, A" in headings and "Today, B" in headings


def test_merge_keeps_tabs_of_ones_own() -> None:
    own = {"title": "Mine", "views": [{"path": "notes", "title": "Notes"}, {"path": "overview", "title": "old"}]}
    merged = views.merge(own, views.build_dashboard([_plant(ALL)], "en"))
    paths = [v["path"] for v in merged["views"]]
    assert paths[-1] == "notes" and paths.count("overview") == 1 and merged["title"] == "Mine"
    assert [v["path"] for v in views.without_own(merged)["views"]] == ["notes"]


def test_nothing_to_show() -> None:
    assert views.plants_shown([{"name": "x", "entities": {}}]) == 0
    assert views.build_dashboard([], "en")["views"] == []
    assert "removed" in views.notification_text("en", 0)
    assert "1 anläggning" in views.notification_text("sv", 1)


def _values_cards(d):
    return [c for v in d["views"] for c in _cards(v) if c["type"] == views.VALUES_TYPE]


def test_every_value_has_its_i() -> None:
    d = views.build_dashboard([_plant([*ALL, "solis_ai"])], "sv")
    cards = _values_cards(d)
    assert cards and all(c["explain"] == "Förklaring" and c["more_info"] == "Mer info" for c in cards)
    items = [i for c in cards for i in c["items"]]
    assert all(i.get("explanation") and i.get("source") for i in items)
    soc = next(i for i in items if i["entity"] == "sensor.solis_soc")
    assert soc["explanation"].startswith("Hur fullt batteriet är")
    assert all(c["type"] not in ("tile", "entities") for v in d["views"] for c in _cards(v))


def test_solis_ai_is_on_the_overview_and_first_under_control() -> None:
    d = views.build_dashboard([_plant([*ALL, "solis_ai"])], "en")
    overview = [i["entity"] for c in _values_cards({"views": [d["views"][0]]}) for i in c["items"]]
    assert "sensor.solis_solis_ai" in overview
    system = next(v for v in d["views"] if v["path"] == "system")
    control = [c for c in _cards(system) if c["type"] == views.VALUES_TYPE][-1]
    assert control["layout"] == "list" and control["items"][0]["entity"] == "sensor.solis_solis_ai"


def test_without_the_card_file_home_assistants_own_cards() -> None:
    d = views.build_dashboard([_plant(ALL)], "en", house_card=False)
    assert not _values_cards(d)
    types = {c["type"] for v in d["views"] for c in _cards(v)}
    assert {"tile", "entities"} <= types


def test_a_name_a_person_gave_is_kept() -> None:
    plant = _plant(ALL)
    plant["names"] = {"soc": "Batteriet"}
    d = views.build_dashboard([plant], "sv")
    soc = next(i for c in _values_cards(d) for i in c["items"] if i["entity"] == "sensor.solis_soc")
    assert soc["name"] == "Batteriet"
