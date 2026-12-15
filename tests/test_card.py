"""The card file: what comes from outside goes in as text, and the strategy
asks the integration's own websocket command."""

from __future__ import annotations

import pathlib
import shutil
import subprocess

import pytest

CARD = (pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "solis_webcontrol" / "www"
        / "solis-house-card.js")
SOURCE = CARD.read_text(encoding="utf-8")


def test_a_state_never_goes_into_markup_unescaped() -> None:
    assert "esc(v.strategy)" in SOURCE and "${v.strategy}" not in SOURCE
    assert "esc(this._config.title)" in SOURCE


def test_the_strategy_asks_the_integrations_command() -> None:
    assert 'const STRATEGY_TAG = "ll-strategy-dashboard-solis-webcontrol";' in SOURCE
    assert 'type: "solis_webcontrol/dashboard"' in SOURCE


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_in_node_markup_comes_out_as_text_and_the_strategy_passes_the_language() -> None:
    script = f"""
global.HTMLElement = class {{}};
const defs = {{}};
global.customElements = {{ get: (n) => defs[n], define: (n, c) => {{ defs[n] = c; }} }};
global.window = {{}};
console.info = () => {{}};
const card = require({str(CARD)!r});
console.log(card.esc('<img src=x onerror="alert(1)">&'));
const S = defs["ll-strategy-dashboard-solis-webcontrol"];
S.generate({{}}, {{ locale: {{ language: "sv" }}, callWS: async (m) => m }}).then((m) => {{
  console.log(JSON.stringify(m));
}});
"""
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30, check=True).stdout
    escaped, asked = out.strip().splitlines()
    assert escaped == "&lt;img src=x onerror=&quot;alert(1)&quot;&gt;&amp;"
    assert asked == '{"type":"solis_webcontrol/dashboard","language":"sv"}'
