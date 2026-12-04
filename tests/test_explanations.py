"""Every value the integration makes has an explanation, in both languages."""

from __future__ import annotations

import json
import pathlib
import re

import pytest

from custom_components.solis_webcontrol import explanations as ex

ROOT = pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "solis_webcontrol"
# Translation keys that stand for many entities, and the keys they make.
_PATTERNS = {
    "grid_phase_power": [f"grid_power_l{n}" for n in (1, 2, 3)],
    "grid_phase_current": [f"grid_current_l{n}" for n in (1, 2, 3)],
    "grid_phase_voltage": [f"grid_voltage_l{n}" for n in (1, 2, 3)],
    "inverter_phase_voltage": [f"inverter_voltage_l{n}" for n in (1, 2, 3)],
    "inverter_phase_current": [f"inverter_current_l{n}" for n in (1, 2, 3)],
    "backup_phase_voltage": [f"backup_voltage_l{n}" for n in (1, 2, 3)],
    "pv_power": ["pv1_power", "pv12_power"],
    "pv_voltage": ["pv1_voltage"],
    "pv_current": ["pv2_current"],
}


def _entity_keys() -> list[str]:
    strings = json.loads((ROOT / "strings.json").read_text())["entity"]
    keys: list[str] = []
    for platform in strings.values():
        for key in platform:
            keys += _PATTERNS.get(key, [key])
    return keys


@pytest.mark.parametrize("key", _entity_keys())
def test_every_value_is_explained_in_both_languages(key: str) -> None:
    sv, en = ex.explain(key, "sv"), ex.explain(key, "en")
    assert sv and en and sv != en
    assert "{" not in sv and "{" not in en           # every placeholder filled
    assert ex.source(key, "sv") and ex.source(key, "en")


def test_no_dashes_as_punctuation_in_swedish() -> None:
    texts = [t.sv for t in (*ex.EXPLAIN.values(), *ex.FLOWS.values(), *ex.PERIODS.values())]
    assert not [t for t in texts if re.search(r"\s[–—-]\s", t)]


def test_patterns_name_their_phase_string_and_period() -> None:
    assert "fas L2" in ex.explain("grid_power_l2", "sv")
    assert "PV3" in ex.explain("pv3_voltage", "en")
    assert ex.explain("grid_import_month", "sv") == "El som huset har köpt från nätet denna månad."
    assert "whole kWh" in ex.explain("solar_energy_total", "en")
    assert ex.explain("something_new", "sv") is None


def test_where_values_come_from() -> None:
    assert ex.source("soc", "sv") == ex.INVERTER.sv
    assert ex.source("battery_capacity", "en") == ex.STATION.en
    assert ex.source("max_charge_power", "sv") == ex.COMPUTED.sv
    assert ex.source("control_enabled", "en") == ex.OWN.en
    assert ex.source("solis_ai", "sv") == ex.STRATEGY.sv
