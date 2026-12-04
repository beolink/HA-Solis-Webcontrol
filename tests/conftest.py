"""Register package stubs so the pure modules import without Home Assistant."""

from __future__ import annotations

import json
import pathlib
import sys
import types

import pytest

_ROOT = pathlib.Path(__file__).resolve().parents[1]
_CC = _ROOT / "custom_components"
_PKG = _CC / "solis_webcontrol"
FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"

for _name, _path in (("custom_components", _CC), ("custom_components.solis_webcontrol", _PKG)):
    if _name not in sys.modules:
        _mod = types.ModuleType(_name)
        _mod.__path__ = [str(_path)]
        sys.modules[_name] = _mod


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


@pytest.fixture
def inverter_detail() -> dict:
    return load("inverter_detail.json")["data"]


@pytest.fixture
def station_detail() -> dict:
    return load("station_detail.json")["data"]


@pytest.fixture
def full_inverter() -> dict:
    """The whole inverter detail, 2026-12-04 18:54, scrubbed (about 800 fields)."""
    return load("inverter_detail_full.json")["data"]


@pytest.fixture
def full_station() -> dict:
    return load("station_detail_full.json")["data"]
