"""Every entity has its name in English and Swedish, and the card's helpers work."""

from __future__ import annotations

import json
import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "solis_webcontrol"
CARD = ROOT / "www" / "solis-house-card.js"


def _keys(lang_file: str, platform: str) -> set[str]:
    return set(json.loads((ROOT / lang_file).read_text())["entity"][platform])


def _sensor_keys() -> set[str]:
    # Read the descriptions without Home Assistant: their translation keys
    # sit in sensor.py as key= / translation_key= arguments.
    import re

    text = (ROOT / "sensor.py").read_text()
    keys = set(re.findall(r'translation_key="([a-z0-9_]+)"', text))
    keys |= {k for k in re.findall(r'(?:key=|_power\(|_kwh\(|_volt\(|_amp\(|_pct\()"([a-z0-9_]+)"', text)
             if not re.search(r"_l[123]$|^pv\d", k)}
    keys.add("last_command")
    return keys


@pytest.mark.parametrize("lang_file", ["strings.json", "translations/en.json", "translations/sv.json"])
def test_every_sensor_has_a_name(lang_file: str) -> None:
    missing = {k for k in _sensor_keys() if "{" not in k} - _keys(lang_file, "sensor")
    assert not missing, missing


def test_the_languages_have_the_same_keys() -> None:
    en = json.loads((ROOT / "translations/en.json").read_text())
    sv = json.loads((ROOT / "translations/sv.json").read_text())
    for platform in en["entity"]:
        assert set(en["entity"][platform]) == set(sv["entity"][platform]), platform


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_card_helpers_in_node() -> None:
    script = f"""
const m = require({json.dumps(str(CARD))});
const f = m.flows({{strings: [1200, 0], grid: -500, battery: -1500, house: 900}});
const out = {{
  pv1: f.pv1, pv2: f.pv2, grid: f.grid, battery: f.battery, house: f.house,
  idle: m.flows({{grid: 10, battery: -20}}),
  kw: m.fmtKw(1234, "sv"), w: m.fmtW(512, "en"), pct: m.fmtPct(62.4, "sv"),
  night: m.sunPlace(180, -10), noon: m.sunPlace(180, 10), dark: m.daylight(-12), day: m.daylight(20),
  colour: [m.levelColour(62), m.levelColour(25), m.levelColour(10)],
}};
console.log(JSON.stringify(out));
"""
    out = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
    assert out["pv1"] == {"w": 1200, "dir": 1} and out["pv2"]["w"] == 0
    assert out["grid"] == {"w": 500, "dir": -1}          # exporting: against the line's direction
    assert out["battery"] == {"w": 1500, "dir": 1}       # charging: inverter to battery
    assert out["idle"]["grid"]["w"] == 0 and out["idle"]["battery"]["w"] == 0
    assert out["kw"] == "1,23 kW" and out["w"] == "512 W" and out["pct"] == "62 %"
    assert out["night"] is None and out["noon"]["x"] == 500
    assert out["dark"] == 0 and out["day"] == 1
    assert out["colour"] == ["#3cc47c", "#f2a93b", "#e5566f"]
