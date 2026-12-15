/* Solis house card: the plant in cross-section, live.
 *
 * Served by Solis Webcontrol at /solis_webcontrol/solis-house-card.js and
 * loaded in the frontend by the integration (frontend.add_extra_js_url), so
 * no resource has to be added. The dashboard strategy below puts it first on
 * its overview tab; on a dashboard of your own:
 *
 *   type: custom:solis-house-card
 *   title: Huset just nu          # optional
 *   language: sv                  # optional: pins the language
 *   entities:                     # each role by entity id
 *     solar: sensor.solis_solar_power
 *     grid: sensor.solis_grid_power          # + import, − export
 *     battery: sensor.solis_battery_power    # + discharge, − charge
 *     house: sensor.solis_consumption_power
 *     soc: sensor.solis_soc
 *     strings: [sensor.solis_pv1_power, sensor.solis_pv2_power]
 *     backup, usable, capacity, strategy, dispatch, online,
 *     solar_today, import_today, export_today   # optional
 *
 * The picture: a house cut open from the side. The PV strings are groups of
 * panels on the roof, each with its own conduit down to the inverter in the
 * utility room; the battery cabinet stands beside it, its level in segments;
 * the grid comes in on an overhead line from a pole to the meter on the
 * outer wall; the house's loads hang off the consumer unit. Energy runs as
 * moving dashes in the conduits, their speed and brightness after the power,
 * their direction after its sign. The sun and the moon follow sun.sun. The
 * figures stand in chips under the picture, so they stay readable on a
 * phone.
 *
 * The animation pauses when the card is off screen or the tab is hidden;
 * under prefers-reduced-motion the dashes stand still. Nothing is written
 * to Home Assistant: the card only reads states.
 *
 * The pure helpers (flows, fmt*, sunPlace, levelColour, shortName) are
 * exported for the tests when the file runs in node.
 *
 * The same file holds the values card the strategy's other cards are:
 *
 *   type: custom:solis-values-card
 *   layout: grid | list            # big figures in tiles, or rows
 *   explain: Förklaring            # the "i"'s label, in the page's language
 *   more_info: Mer info
 *   items:
 *     - entity: sensor.solis_soc
 *       name: Laddning              # optional: the entity's own name otherwise
 *       explanation: Hur fullt ...  # what the "i" opens
 *       source: SolisCloud, ...     # where the value comes from
 *
 * Every value carries a blue "i" after its name, as on the CTC and NIBE
 * pages. It opens the explanation underneath, with where the value comes
 * from and a way into Home Assistant's own dialog; the value itself opens
 * that dialog too. The "i" is a button with aria-expanded and
 * aria-controls, named after the value it explains. Every string goes in
 * as text, never as HTML.
 *
 * And the dashboard strategy, for a dashboard you make yourself (Settings,
 * Dashboards, then the raw configuration editor):
 *
 *   strategy:
 *     type: custom:solis-webcontrol
 *     language: sv                  # optional: pins the language
 *
 * Each time the dashboard is opened it asks the integration for the plants'
 * tabs (websocket solis_webcontrol/dashboard) and draws them. Nothing is
 * stored, so nothing can be overwritten; "Take control" in the dashboard's
 * menu turns it into an ordinary dashboard of your own.
 */

const TYPE = "solis-house-card";
const VALUES_TYPE = "solis-values-card";
const STRATEGY_TAG = "ll-strategy-dashboard-solis-webcontrol";
const VERSION = "0.5.0";

const TEXT = {
  sv: {
    solar: "Sol", grid: "Elnät", battery: "Batteri", house: "Huset", backup: "Backup", string: "Sträng",
    import: "köper", export: "säljer", charge: "laddar", discharge: "laddar ur", idle: "vilar",
    today: "Idag", solarToday: "sol", importToday: "köpt", exportToday: "sålt", usable: "kvar att använda",
    dispatch: "SolisCloud Dispatch styr batteriet", strategy: "Strategi", stale: "Ingen färsk mätning från portalen just nu",
    missing: "Inga Solis-entiteter i kortets inställningar.", inverter: "Växelriktare", meter: "Mätare",
    aria: "Anläggningen i genomskärning: solsträngar, växelriktare, batteri, elnät och huset, med flödena just nu.",
  },
  en: {
    solar: "Solar", grid: "Grid", battery: "Battery", house: "House", backup: "Backup", string: "String",
    import: "importing", export: "exporting", charge: "charging", discharge: "discharging", idle: "idle",
    today: "Today", solarToday: "solar", importToday: "bought", exportToday: "sold", usable: "usable",
    dispatch: "SolisCloud Dispatch runs the battery", strategy: "Strategy", stale: "No fresh reading from the portal right now",
    missing: "No Solis entities in the card's configuration.", inverter: "Inverter", meter: "Meter",
    aria: "The plant in cross-section: PV strings, inverter, battery, grid and the house, with the flows right now.",
  },
};

/* --- pure helpers ------------------------------------------------------------- */

const DEAD_W = 30;          // below this a flow is drawn as none
const REF_W = 6000;         // a flow this large runs at full brightness

/* Text from outside the card (a state from the portal, a title from the
 * configuration) as HTML text: never markup. */
function esc(value) {
  return String(value).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

function num(st) {
  if (!st || st.state === undefined || st.state === null) return null;
  const v = parseFloat(st.state);
  if (!Number.isFinite(v)) return null;
  const unit = st.attributes && st.attributes.unit_of_measurement;
  return unit === "kW" ? v * 1000 : unit === "MW" ? v * 1e6 : v;
}

// One flow per conduit: watts (size) and direction (+1 along the path as drawn).
// Paths: each string panel → inverter, pole → meter → inverter, inverter →
// battery, inverter → consumer unit → loads.
function flows(v) {
  const out = {};
  const strings = Array.isArray(v.strings) ? v.strings : [];
  if (strings.length) {
    strings.forEach((w, i) => { out["pv" + (i + 1)] = { w: Math.max(0, w || 0), dir: 1 }; });
  } else {
    out.pv1 = { w: Math.max(0, v.solar || 0), dir: 1 };
  }
  const g = v.grid || 0, b = v.battery || 0;
  out.grid = { w: Math.abs(g) < DEAD_W ? 0 : Math.abs(g), dir: g >= 0 ? 1 : -1 };
  // EMS's battery sign: + discharging (towards the inverter), − charging
  out.battery = { w: Math.abs(b) < DEAD_W ? 0 : Math.abs(b), dir: b < 0 ? 1 : -1 };
  out.house = { w: Math.max(0, v.house || 0), dir: 1 };
  out.loads = out.house;
  return out;
}

function intensity(w) { return w > 0 ? Math.min(1, Math.sqrt(w / REF_W)) : 0; }

function fmtKw(w, lang) {
  if (w === null || w === undefined || !Number.isFinite(w)) return "–";
  const kw = Math.abs(w) / 1000;
  const s = kw >= 10 ? kw.toFixed(1) : kw.toFixed(2);
  return (lang === "sv" ? s.replace(".", ",") : s) + " kW";
}
function fmtW(w, lang) {
  if (w === null || w === undefined || !Number.isFinite(w)) return "–";
  if (Math.abs(w) >= 1000) return fmtKw(w, lang);
  return Math.round(Math.abs(w)) + " W";
}
function fmtKwh(v, lang) {
  if (v === null || v === undefined || !Number.isFinite(v)) return "–";
  const s = v >= 100 ? v.toFixed(0) : v.toFixed(1);
  return (lang === "sv" ? s.replace(".", ",") : s) + " kWh";
}
function fmtPct(v, lang) {
  if (v === null || v === undefined || !Number.isFinite(v)) return "–";
  return Math.round(v) + (lang === "sv" ? " %" : "%");
}

function levelColour(soc) {
  if (soc === null || soc === undefined) return "#7a8088";
  return soc >= 40 ? "#3cc47c" : soc >= 20 ? "#f2a93b" : "#e5566f";
}

// Where the sun stands in the picture, from sun.sun's azimuth and elevation:
// east on the left, south in the middle, on an arc over the roof (the
// picture has no room for the true angle; the height still follows the
// elevation); null below the horizon.
function sunPlace(azimuth, elevation) {
  if (!Number.isFinite(azimuth) || !Number.isFinite(elevation) || elevation < -2) return null;
  const f = Math.max(0, Math.min(1, (azimuth - 70) / 220));
  const x = 60 + f * 880;
  const edge = (f - 0.5) * 2;
  const y = 112 - Math.max(0, Math.min(60, elevation)) * 1.1 + 70 * edge * edge;
  return { x, y };
}
function daylight(elevation) {
  if (!Number.isFinite(elevation)) return 1;
  const f = (elevation + 6) / 12;
  return f <= 0 ? 0 : f >= 1 ? 1 : f * f * (3 - 2 * f);
}

/* --- drawing ------------------------------------------------------------------ */

const NS = "http://www.w3.org/2000/svg";
const W = 1000, H = 520, GROUND = 470;
const COL = {
  sol: "#ffb627", grid: "#9d8cff", bat: "#3cc47c", load: "#e9ecef", solis: "#f08a24",
};
const THEME = {
  dark: {
    skyDay: ["#2a5378", "#1b2a3a"], skyNight: ["#060a12", "#121a26"], ground: "#141a16", grass: "#26382b",
    wall: "#c9d1d9", wallFill: "#1b2027", room: "#20262e", roof: "#2b313a", roofEdge: "#566170",
    panel: "#173049", panelLine: "#3f6a92", device: "#2b323b", deviceLine: "#8d98a5", conduit: "rgba(220,228,236,.10)",
    load: "#e9ecef", text: "#e6eaee", muted: "#9aa4ae", window: "#2c3642", windowLit: "#ffd27a", pole: "#8a6a4a", attic: "#171c22", halo: "rgba(10,14,20,.7)",
  },
  light: {
    skyDay: ["#8cc4ec", "#e6f2fb"], skyNight: ["#53627a", "#a7b3c4"], ground: "#c6cfb8", grass: "#9fbf88",
    wall: "#3b434c", wallFill: "#f4f1ea", room: "#ffffff", roof: "#56606c", roofEdge: "#3b434c",
    panel: "#1f3f63", panelLine: "#6c95bd", device: "#eef0f2", deviceLine: "#5b6570", conduit: "rgba(40,48,58,.12)",
    load: "#4f5861", text: "#1e252c", muted: "#5d6772", window: "#dfe8f0", windowLit: "#ffc95c", pole: "#7b5a3a", attic: "#e3ded3", halo: "rgba(255,255,255,.8)",
  },
};

function el(tag, attrs, parent) {
  const n = document.createElementNS(NS, tag);
  if (attrs) for (const k of Object.keys(attrs)) n.setAttribute(k, attrs[k]);
  if (parent) parent.appendChild(n);
  return n;
}

// The left roof slope, eave (300, 214) to ridge (600, 84), and the house.
const EAVE = { x: 300, y: 214 }, RIDGE = { x: 600, y: 84 };
const INV = { x: 348, y: 336, w: 64, h: 84 };
const BAT = { x: 440, y: 352, w: 62, h: 116 };
const CU = { x: 540, y: 352, w: 30, h: 44 };
const METER = { x: 292, y: 360, w: 26, h: 34 };

function stringGroups(n) {
  // n groups along the slope from 6 % to 94 %, three panels each
  const out = [];
  const count = Math.max(1, Math.min(8, n));
  const span = 0.88 / count;
  for (let i = 0; i < count; i++) {
    const t0 = 0.06 + i * span, t1 = t0 + span * 0.9;
    const tm = (t0 + t1) / 2;
    out.push({
      t0, t1,
      mid: { x: EAVE.x + (RIDGE.x - EAVE.x) * tm, y: EAVE.y + (RIDGE.y - EAVE.y) * tm },
    });
  }
  return out;
}

function stringPath(g, i, n) {
  // straight down from under the panels to the attic floor, across to a
  // point over the inverter, and down into its top
  const x = Math.round(g.mid.x), y = Math.round(g.mid.y + 10);
  const ix = Math.round(INV.x + 10 + (n > 1 ? i * (INV.w - 20) / (n - 1) : (INV.w - 20) / 2));
  // each string has its own lane across the upper floor, so they never overlap
  const lane = 262 + i * 7;
  return `M${x} ${y} V ${Math.max(y, lane)} H ${ix} V ${INV.y}`;
}

function build(root, o) {
  const T = THEME[o.dark ? "dark" : "light"];
  const L = TEXT[o.lang];
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": L.aria, preserveAspectRatio: "xMidYMid meet" });
  const defs = el("defs", null, svg);
  const grad = (id, a, b) => {
    const g = el("linearGradient", { id, x1: 0, y1: 0, x2: 0, y2: 1 }, defs);
    el("stop", { offset: 0, "stop-color": a }, g); el("stop", { offset: 1, "stop-color": b }, g);
  };
  const uid = "shc" + Math.random().toString(36).slice(2, 8);
  grad(uid + "n", T.skyNight[0], T.skyNight[1]);
  grad(uid + "d", T.skyDay[0], T.skyDay[1]);
  const halo = el("radialGradient", { id: uid + "h" }, defs);
  el("stop", { offset: 0, "stop-color": COL.sol, "stop-opacity": 0.55 }, halo);
  el("stop", { offset: 1, "stop-color": COL.sol, "stop-opacity": 0 }, halo);
  const glow = el("filter", { id: uid + "g", x: "-50%", y: "-50%", width: "200%", height: "200%" }, defs);
  el("feGaussianBlur", { stdDeviation: 3.2, result: "b" }, glow);
  const merge = el("feMerge", null, glow);
  el("feMergeNode", { in: "b" }, merge); el("feMergeNode", { in: "SourceGraphic" }, merge);

  // sky, stars, sun and moon
  el("rect", { x: 0, y: 0, width: W, height: GROUND, fill: `url(#${uid}n)` }, svg);
  const skyDay = el("rect", { x: 0, y: 0, width: W, height: GROUND, fill: `url(#${uid}d)`, opacity: 1 }, svg);
  const stars = el("g", { fill: "#fff", opacity: 0 }, svg);
  let seed = 11;
  for (let i = 0; i < 46; i++) {
    seed = (seed * 16807) % 2147483647; const a = seed / 2147483647;
    seed = (seed * 16807) % 2147483647; const b = seed / 2147483647;
    el("circle", { cx: (a * W).toFixed(0), cy: (b * b * 260).toFixed(0), r: (0.6 + (i % 3) * 0.45).toFixed(1), opacity: (0.4 + (i % 4) * 0.15).toFixed(2) }, stars);
  }
  const sun = el("g", { opacity: 0 }, svg);
  el("circle", { r: 70, fill: `url(#${uid}h)` }, sun);
  el("circle", { r: 18, fill: "#ffd54f" }, sun);
  const moon = el("g", { transform: "translate(860 70)", opacity: 0 }, svg);
  el("path", { d: "M0 -14 A14 14 0 1 0 0 14 A10 14 0 1 1 0 -14 Z", fill: "#eef2f7" }, moon);

  // ground
  el("rect", { x: 0, y: GROUND, width: W, height: H - GROUND, fill: T.ground }, svg);
  el("rect", { x: 0, y: GROUND - 3, width: W, height: 6, fill: T.grass }, svg);

  // the pole and its line
  const pole = el("g", { stroke: T.pole, "stroke-width": 7, "stroke-linecap": "round", fill: "none" }, svg);
  el("path", { d: "M96 470 V 150 M70 168 H 122" }, pole);
  el("path", { d: "M-20 150 C 20 170 50 172 74 168", stroke: T.muted, "stroke-width": 1.4, opacity: 0.6 }, svg);
  el("circle", { cx: 116, cy: 164, r: 4, fill: T.muted }, svg);

  // the house: walls, floors, rooms, roof
  el("rect", { x: 300, y: 214, width: 560, height: 256, fill: T.wallFill }, svg);
  // the attic under the roof, where the strings' conduits come down
  el("path", { d: `M300 222 L ${RIDGE.x} 88 L 860 222 Z`, fill: T.attic }, svg);
  el("rect", { x: 310, y: 330, width: 540, height: 140, fill: T.room }, svg);          // ground floor
  el("rect", { x: 310, y: 222, width: 540, height: 98, fill: T.room, opacity: 0.92 }, svg); // upper floor
  const wins = [[640, 246], [760, 246], [700, 362], [800, 362]];
  const winLit = [];
  for (const [x, y] of wins) {
    el("rect", { x, y, width: 50, height: 52, rx: 3, fill: T.window }, svg);
    winLit.push(el("rect", { x, y, width: 50, height: 52, rx: 3, fill: T.windowLit, opacity: 0 }, svg));
  }
  el("path", { d: "M300 470 V 214 M860 470 V 214 M300 325 H 860 M520 330 V 470", stroke: T.wall, "stroke-width": 5, fill: "none" }, svg);
  el("path", { d: `M282 222 L ${RIDGE.x} 78 L 878 222 L 870 228 L ${RIDGE.x} 90 L 290 228 Z`, fill: T.roof, stroke: T.roofEdge, "stroke-width": 2, "stroke-linejoin": "round" }, svg);

  // the strings' panels along the left slope, a glow behind each group
  const n = Math.max(1, o.strings);
  const groups = stringGroups(n);
  const ang = Math.atan2(RIDGE.y - EAVE.y, RIDGE.x - EAVE.x) * 180 / Math.PI;
  const len = Math.hypot(RIDGE.x - EAVE.x, RIDGE.y - EAVE.y);
  const panelG = el("g", { transform: `translate(${EAVE.x} ${EAVE.y}) rotate(${ang.toFixed(2)})` }, svg);
  const groupGlow = [], stringLabels = [];
  groups.forEach((g, i) => {
    const x0 = g.t0 * len, x1 = g.t1 * len, w = (x1 - x0) / 3;
    groupGlow.push(el("rect", { x: x0 - 3, y: -22, width: x1 - x0 + 6, height: 18, rx: 3, fill: COL.sol, opacity: 0, filter: `url(#${uid}g)` }, panelG));
    for (let k = 0; k < 3; k++) {
      el("rect", { x: (x0 + k * w + 1).toFixed(1), y: -17, width: (w - 2).toFixed(1), height: 11, rx: 1.5, fill: T.panel, stroke: T.panelLine, "stroke-width": 1 }, panelG);
    }
    if (o.strings > 1) {
      // over the group, clear of the roof's edge
      const lx = g.mid.x - 10, ly = g.mid.y - 30;
      stringLabels.push(el("text", { x: lx.toFixed(0), y: ly.toFixed(0), "font-size": 13, "font-weight": 600, fill: T.text, "text-anchor": "middle", class: "slabel",
        stroke: T.halo, "stroke-width": 3.5, "paint-order": "stroke", "stroke-linejoin": "round" }, svg));
    }
  });

  // conduits: the faint channel, then the moving dashes over it
  const condG = el("g", { fill: "none", "stroke-linecap": "round", "stroke-linejoin": "round" }, svg);
  const flowsG = el("g", { fill: "none", "stroke-linecap": "round", "stroke-linejoin": "round", filter: `url(#${uid}g)` }, svg);
  const conduits = {};
  const add = (id, d, colour) => {
    el("path", { d, stroke: T.conduit, "stroke-width": 8 }, condG);
    const dash = el("path", { d, stroke: colour, "stroke-width": 4, "stroke-dasharray": "3 15", opacity: 0 }, flowsG);
    conduits[id] = { dash, off: 0 };
  };
  groups.forEach((g, i) => add("pv" + (i + 1), stringPath(g, i, groups.length), COL.sol));
  add("grid", `M116 164 C 190 230 250 300 ${METER.x + 13} 310 V ${METER.y} M${METER.x + 13} ${METER.y + METER.h} V 404 H ${INV.x}`, COL.grid);
  add("battery", `M${INV.x + INV.w} 396 H ${BAT.x + BAT.w / 2} V ${BAT.y}`, COL.bat);
  add("house", `M${INV.x + INV.w / 2} ${INV.y + INV.h} V 452 H ${CU.x + CU.w / 2} V ${CU.y + CU.h}`, T.load);
  add("loads", `M${CU.x + CU.w} 372 H 840 M682 372 V 300 H 840`, T.load);

  // devices
  const dev = el("g", { stroke: T.deviceLine, "stroke-width": 1.6, fill: T.device, "stroke-linejoin": "round" }, svg);
  el("rect", { x: METER.x, y: METER.y, width: METER.w, height: METER.h, rx: 3 }, dev);
  el("rect", { x: METER.x + 5, y: METER.y + 6, width: METER.w - 10, height: 9, rx: 1, fill: "none", opacity: 0.7 }, dev);
  el("rect", { x: INV.x, y: INV.y, width: INV.w, height: INV.h, rx: 6 }, dev);
  el("rect", { x: INV.x, y: INV.y + INV.h - 12, width: INV.w, height: 12, rx: 0, fill: COL.solis, stroke: "none", opacity: 0.9 }, dev);
  const invLed = el("circle", { cx: INV.x + INV.w - 11, cy: INV.y + 12, r: 4, fill: "#3cc47c", stroke: "none" }, dev);
  const invText = el("text", { x: INV.x + INV.w / 2, y: INV.y + 44, "font-size": 14, "font-weight": 700, fill: T.text, stroke: "none", "text-anchor": "middle" }, svg);
  el("text", { x: INV.x + INV.w / 2, y: INV.y + 24, "font-size": 10, "letter-spacing": "0.12em", fill: COL.solis, "text-anchor": "middle", "font-weight": 700 }, svg).textContent = "SOLIS";
  el("rect", { x: BAT.x, y: BAT.y, width: BAT.w, height: BAT.h, rx: 6 }, dev);
  const segs = [];
  for (let i = 0; i < 10; i++) {
    segs.push(el("rect", { x: BAT.x + 8, y: BAT.y + BAT.h - 10 - (i + 1) * 9.6, width: BAT.w - 16, height: 7, rx: 2, fill: T.conduit, stroke: "none" }, svg));
  }
  const batText = el("text", { x: BAT.x + BAT.w / 2, y: BAT.y - 8, "font-size": 15, "font-weight": 700, fill: T.text, "text-anchor": "middle" }, svg);
  el("rect", { x: CU.x, y: CU.y, width: CU.w, height: CU.h, rx: 3 }, dev);
  el("path", { d: `M${CU.x + 7} ${CU.y + 10} v 10 M${CU.x + 15} ${CU.y + 10} v 10 M${CU.x + 23} ${CU.y + 10} v 10`, fill: "none" }, dev);
  // the loads: a lamp upstairs, a lamp and an appliance downstairs
  const lamps = [];
  for (const [x, y] of [[760, 300], [620, 400]]) {
    el("path", { d: `M${x} ${y - 30} V ${y - 14}`, fill: "none" }, dev);
    el("path", { d: `M${x - 11} ${y - 2} L ${x} ${y - 16} L ${x + 11} ${y - 2} Z` }, dev);
    lamps.push(el("circle", { cx: x, cy: y + 4, r: 6, fill: COL.sol, stroke: "none", opacity: 0.15, filter: `url(#${uid}g)` }, svg));
  }
  el("rect", { x: 780, y: 410, width: 46, height: 58, rx: 4 }, dev);
  el("circle", { cx: 803, cy: 444, r: 14, fill: "none" }, dev);

  // small device names, hidden on narrow cards
  const name = (x, y, s, anchor) => {
    const t = el("text", { x, y, "font-size": 13, fill: T.muted, "text-anchor": anchor || "middle", class: "dlabel" }, svg);
    t.textContent = s;
  };
  name(INV.x + INV.w / 2, INV.y - 8, L.inverter);
  name(METER.x - 4, METER.y + METER.h + 18, L.meter, "end");

  root.appendChild(svg);
  return { svg, skyDay, stars, sun, moon, winLit, groupGlow, stringLabels, conduits, invLed, invText, segs, batText, lamps, T };
}

/* --- the card ------------------------------------------------------------------ */

const STYLE = `
  ha-card { overflow: hidden; }
  .head { padding: 12px 16px 0; font-size: 1.1em; font-weight: 500; }
  .scene svg { display: block; width: 100%; height: auto; }
  .chips { display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 8px; padding: 10px 12px 4px; }
  .chip { border-radius: 12px; padding: 8px 10px; background: var(--secondary-background-color, rgba(127,127,127,.12)); }
  .chip .k { font-size: .78em; color: var(--secondary-text-color); display: flex; align-items: center; gap: 6px; }
  .chip .k i { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }
  .chip .v { font-size: 1.15em; font-weight: 600; margin-top: 2px; white-space: nowrap; }
  .chip .s { font-size: .78em; color: var(--secondary-text-color); white-space: nowrap; }
  .foot { padding: 4px 16px 12px; font-size: .85em; color: var(--secondary-text-color); display: flex; flex-wrap: wrap; gap: 4px 14px; }
  .badge { color: #f08a24; font-weight: 600; }
  .warn { color: var(--error-color, #e5566f); font-weight: 600; }
  .missing { padding: 16px; }
  :host([narrow]) .slabel, :host([narrow]) .dlabel { display: none; }
`;

const Base = typeof HTMLElement === "undefined" ? class {} : HTMLElement;

class SolisHouseCard extends Base {
  setConfig(config) {
    if (!config || typeof config !== "object") throw new Error("invalid configuration");
    this._config = { ...config, entities: { ...(config.entities || {}) } };
    this._built = null;
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    const dark = !!(hass.themes && hass.themes.darkMode);
    const lang = this._lang();
    const strings = (this._config.entities.strings || []).length;
    const key = `${dark}|${lang}|${strings}`;
    if (key !== this._key) { this._key = key; this._built = null; }
    this._render();
  }

  getCardSize() { return 7; }
  getGridOptions() { return { columns: 12, min_columns: 6, rows: "auto" }; }

  _lang() {
    const raw = (this._config && this._config.language) || (this._hass && (this._hass.locale && this._hass.locale.language || this._hass.language)) || "en";
    return String(raw).toLowerCase().startsWith("sv") ? "sv" : "en";
  }

  _st(role) {
    const id = this._config.entities[role];
    return id && this._hass ? this._hass.states[id] : undefined;
  }

  _values() {
    const strings = (this._config.entities.strings || []).map((id) => num(this._hass.states[id]));
    const v = {
      solar: num(this._st("solar")), grid: num(this._st("grid")), battery: num(this._st("battery")),
      house: num(this._st("house")), backup: num(this._st("backup")), soc: num(this._st("soc")),
      usable: num(this._st("usable")), strings,
      solarToday: num(this._st("solar_today")), importToday: num(this._st("import_today")),
      exportToday: num(this._st("export_today")),
    };
    const online = this._st("online");
    v.stale = !!online && online.state !== "on";
    const dispatch = this._st("dispatch");
    v.dispatch = !!dispatch && dispatch.state === "on";
    const strategy = this._st("strategy");
    v.strategy = strategy && !["unknown", "unavailable", ""].includes(strategy.state) ? strategy.state : null;
    return v;
  }

  _render() {
    if (!this._config || !this._hass) return;
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    const L = TEXT[this._lang()];
    if (!this._config.entities.grid && !this._config.entities.solar) {
      this.shadowRoot.innerHTML = `<style>${STYLE}</style><ha-card><div class="missing">${L.missing}</div></ha-card>`;
      this._built = null;
      return;
    }
    if (!this._built) this._mount();
    this._update();
  }

  _mount() {
    this._stop();
    const lang = this._lang();
    const dark = !!(this._hass.themes && this._hass.themes.darkMode);
    const title = this._config.title ? `<div class="head">${esc(this._config.title)}</div>` : "";
    this.shadowRoot.innerHTML = `<style>${STYLE}</style><ha-card>${title}<div class="scene"></div><div class="chips"></div><div class="foot"></div></ha-card>`;
    const scene = this.shadowRoot.querySelector(".scene");
    this._built = build(scene, { dark, lang, strings: (this._config.entities.strings || []).length });
    this._chips = this.shadowRoot.querySelector(".chips");
    this._foot = this.shadowRoot.querySelector(".foot");
    this._flows = {};
    this._chipsHtml = this._footHtml = null;
    this._crop();
    this._observe();
    this._start();
  }

  _update() {
    const S = this._built;
    if (!S) return;
    const lang = this._lang();
    const L = TEXT[lang];
    const v = this._values();
    this._flows = v.stale ? {} : flows(v);

    // sky after sun.sun
    const sunSt = this._hass.states["sun.sun"];
    const az = sunSt ? parseFloat(sunSt.attributes.azimuth) : NaN;
    const elev = sunSt ? parseFloat(sunSt.attributes.elevation) : NaN;
    const day = daylight(elev);
    S.skyDay.setAttribute("opacity", day.toFixed(2));
    S.stars.setAttribute("opacity", (1 - day).toFixed(2));
    const place = sunPlace(az, elev);
    if (place) { S.sun.setAttribute("transform", `translate(${place.x.toFixed(0)} ${place.y.toFixed(0)})`); }
    S.sun.setAttribute("opacity", place ? Math.max(0.15, day).toFixed(2) : 0);
    S.moon.setAttribute("opacity", (0.9 * (1 - day)).toFixed(2));

    // strings: glow and figure
    const strings = v.strings.length ? v.strings : [v.solar];
    S.groupGlow.forEach((g, i) => g.setAttribute("opacity", (0.6 * intensity(strings[i] || 0)).toFixed(2)));
    S.stringLabels.forEach((t, i) => { t.textContent = `PV${i + 1} ${fmtW(strings[i], lang)}`; });

    // the house's lights after its load, brighter at night
    const lit = intensity(v.house || 0) * (0.35 + 0.65 * (1 - day));
    S.winLit.forEach((w, i) => w.setAttribute("opacity", (lit * (i % 2 ? 0.7 : 0.9)).toFixed(2)));
    S.lamps.forEach((l) => l.setAttribute("opacity", (0.15 + 0.85 * intensity(v.house || 0)).toFixed(2)));

    // the battery's level
    const level = v.soc === null ? 0 : Math.round(Math.max(0, Math.min(100, v.soc)) / 10);
    const colour = levelColour(v.soc);
    S.segs.forEach((r, i) => r.setAttribute("fill", i < level ? colour : S.T.conduit));
    S.batText.textContent = fmtPct(v.soc, lang);
    S.invText.textContent = fmtKw(v.solar, lang);
    S.invLed.setAttribute("fill", v.stale ? "#e5566f" : v.dispatch ? "#f08a24" : "#3cc47c");
    S.svg.style.opacity = v.stale ? "0.55" : "1";

    // the chips
    const g = v.grid, b = v.battery;
    const gridWord = g === null ? "" : Math.abs(g) < DEAD_W ? L.idle : g > 0 ? L.import : L.export;
    const batWord = b === null ? "" : Math.abs(b) < DEAD_W ? L.idle : b > 0 ? L.discharge : L.charge;
    const chip = (dot, k, val, sub) => `<div class="chip"><div class="k"><i style="background:${dot}"></i>${k}</div><div class="v">${val}</div><div class="s">${sub || "&nbsp;"}</div></div>`;
    let html = chip(COL.sol, L.solar, fmtKw(v.solar, lang), v.solarToday !== null ? `${L.today} ${fmtKwh(v.solarToday, lang)}` : "")
      + chip(COL.grid, L.grid, fmtKw(g, lang), gridWord)
      + chip(COL.bat, L.battery, fmtPct(v.soc, lang), [batWord, b !== null && Math.abs(b) >= DEAD_W ? fmtKw(b, lang) : ""].filter(Boolean).join(" · "))
      + chip(S.T.load, L.house, fmtKw(v.house, lang), v.usable !== null ? `${fmtKwh(v.usable, lang)} ${L.usable}` : "");
    if (v.backup !== null && v.backup >= DEAD_W) html += chip(S.T.load, L.backup, fmtKw(v.backup, lang), "");
    if (this._chipsHtml !== html) { this._chips.innerHTML = html; this._chipsHtml = html; }
    const parts = [];
    if (v.stale) parts.push(`<span class="warn">${L.stale}</span>`);
    if (v.importToday !== null || v.exportToday !== null) {
      parts.push(`${L.today}: ${L.importToday} ${fmtKwh(v.importToday, lang)}, ${L.exportToday} ${fmtKwh(v.exportToday, lang)}`);
    }
    if (v.strategy) parts.push(`${L.strategy}: ${esc(v.strategy)}`);
    if (v.dispatch) parts.push(`<span class="badge">${L.dispatch}</span>`);
    const foot = parts.map((p) => `<span>${p}</span>`).join("");
    if (this._footHtml !== foot) { this._foot.innerHTML = foot; this._footHtml = foot; }

    if (this._reduced) this._frame(0, true);
  }

  // moving dashes: offset advances with the flow's speed, against the path
  // for direction −1
  _frame(dt, still) {
    const S = this._built;
    if (!S) return;
    for (const [id, c] of Object.entries(S.conduits)) {
      const f = this._flows[id];
      const k = f ? intensity(f.w) : 0;
      c.dash.setAttribute("opacity", k > 0 ? (0.35 + 0.65 * k).toFixed(2) : 0);
      if (k > 0 && !still) {
        c.off = (c.off - f.dir * (18 + 110 * k) * dt) % 1800;
        c.dash.setAttribute("stroke-dashoffset", c.off.toFixed(1));
      }
    }
  }

  // on a phone the picture is cropped to the house and the line's end
  _crop() {
    this.toggleAttribute("narrow", !!this._narrow);
    if (this._built) this._built.svg.setAttribute("viewBox", this._narrow ? "250 70 640 420" : `0 0 ${W} ${H}`);
  }

  _observe() {
    try { this._reduced = !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches); } catch (e) { this._reduced = false; }
    if (!this._io && typeof IntersectionObserver === "function") {
      this._io = new IntersectionObserver((es) => { for (const e of es) this._inView = e.isIntersecting; this._sync(); }, { threshold: 0.02 });
      this._io.observe(this);
    }
    if (!this._ro && typeof ResizeObserver === "function") {
      this._ro = new ResizeObserver(() => {
        const w = this.getBoundingClientRect().width;
        if (w <= 0) return;
        this._narrow = w < 520;
        this._crop();
      });
      this._ro.observe(this);
    }
    if (!this._onVis) {
      this._onVis = () => this._sync();
      document.addEventListener("visibilitychange", this._onVis);
    }
  }

  _sync() {
    const visible = document.visibilityState !== "hidden" && this._inView !== false && this.isConnected;
    if (visible) this._start(); else this._stop();
  }

  _start() {
    if (this._raf || this._reduced || !this._built) return;
    let last = performance.now();
    const tick = (now) => {
      const dt = Math.min(0.1, Math.max(0, (now - last) / 1000));
      last = now;
      this._frame(dt, false);
      this._raf = requestAnimationFrame(tick);
    };
    this._raf = requestAnimationFrame(tick);
  }

  _stop() {
    if (this._raf) { cancelAnimationFrame(this._raf); this._raf = 0; }
  }

  connectedCallback() { if (this._built) { this._observe(); this._sync(); } }

  disconnectedCallback() {
    this._stop();
    if (this._io) { this._io.disconnect(); this._io = null; }
    if (this._ro) { this._ro.disconnect(); this._ro = null; }
    if (this._onVis) { document.removeEventListener("visibilitychange", this._onVis); this._onVis = null; }
  }

  static getStubConfig() {
    return { entities: { solar: "sensor.solis_solar_power", grid: "sensor.solis_grid_power",
      battery: "sensor.solis_battery_power", house: "sensor.solis_consumption_power", soc: "sensor.solis_soc" } };
  }
}

/** The entity's name without its device's name in front, the way Home
 *  Assistant's own tiles show it: "Villa A Batteriets laddning"
 *  under the device "Villa A" reads "Batteriets laddning". */
function shortName(friendly, device) {
  const name = String(friendly || "");
  const prefix = String(device || "");
  if (prefix && name.length > prefix.length && name.startsWith(prefix)) {
    const rest = name.slice(prefix.length).replace(/^[\s:,-]+/, "");
    if (rest) return rest.charAt(0).toUpperCase() + rest.slice(1);
  }
  return name;
}

const VALUES_STYLE = `
  [hidden] { display: none !important; }
  :host { display: block; }
  ha-card { padding: 12px 16px; }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 8px; }
  .tile { border-radius: 12px; padding: 8px 10px; background: var(--secondary-background-color, rgba(127,127,127,.08));
          cursor: pointer; min-width: 0; }
  .tile .label, .tile .big { display: block; }
  .tile .big { font-size: 1.35em; font-weight: 500; line-height: 1.3; margin-top: 2px; overflow-wrap: anywhere; }
  .grid .note { grid-column: 1 / -1; }
  .row { display: flex; align-items: baseline; gap: 8px; padding: 6px 0; cursor: pointer; }
  .row + .row, .note + .row { border-top: 1px solid var(--divider-color, rgba(127,127,127,.2)); }
  .row .label { flex: 1; min-width: 0; }
  .row .value { text-align: right; white-space: nowrap; }
  .label { color: var(--primary-text-color); }
  .tile .label { color: var(--secondary-text-color); font-size: .85em; }
  .value, .big { font-variant-numeric: tabular-nums; }
  .why { background: none; border: none; padding: 0 2px; margin-left: 2px; cursor: pointer; font: inherit;
         color: var(--primary-color, #03a9f4); line-height: 1; }
  .why:focus-visible { outline: 2px solid var(--primary-color, #03a9f4); outline-offset: 2px; border-radius: 50%; }
  .note { color: var(--secondary-text-color); font-size: .85em; line-height: 1.45; padding: 2px 0 8px; }
  .note .meta { display: block; margin-top: 4px; font-size: .9em; opacity: .85; }
  .note a { color: var(--primary-color); cursor: pointer; text-decoration: underline; }
`;

let noteIds = 0;

class SolisValuesCard extends Base {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._open = new Set();
  }

  setConfig(config) {
    if (!config || !Array.isArray(config.items)) throw new Error("items is required");
    this._config = config;
    this._build();
    if (this._hass) this._update();
  }

  set hass(hass) { this._hass = hass; this._update(); }
  get hass() { return this._hass; }

  getCardSize() { return Math.max(1, Math.ceil((this._config?.items?.length || 1) / 2)); }
  getGridOptions() { return { columns: "full", rows: "auto" }; }

  _moreInfo(entityId) {
    this.dispatchEvent(new CustomEvent("hass-more-info", { bubbles: true, composed: true, detail: { entityId } }));
  }

  _build() {
    const cfg = this._config;
    const grid = cfg.layout === "grid";
    const style = document.createElement("style");
    style.textContent = VALUES_STYLE;
    const card = document.createElement("ha-card");
    const body = document.createElement("div");
    body.className = grid ? "grid" : "list";
    card.appendChild(body);
    this.shadowRoot.replaceChildren(style, card);
    this._rows = [];
    for (const item of cfg.items) {
      if (!item || !item.entity) continue;
      const box = document.createElement("div");
      box.className = grid ? "tile" : "row";
      const label = document.createElement("span");
      label.className = "label";
      const name = document.createElement("span");
      label.appendChild(name);
      const value = document.createElement("span");
      value.className = grid ? "big" : "value";
      box.append(label, value);
      const note = document.createElement("div");
      note.className = "note";
      note.id = `solis-note-${++noteIds}`;
      note.hidden = !this._open.has(item.entity);
      let why = null;
      if (item.explanation) {
        why = document.createElement("button");
        why.className = "why";
        why.type = "button";
        why.textContent = "ⓘ";
        why.setAttribute("aria-controls", note.id);
        why.addEventListener("click", (event) => {
          event.preventDefault();
          event.stopPropagation();
          this._toggle(row);
        });
        label.appendChild(why);
      }
      box.addEventListener("click", () => this._moreInfo(item.entity));
      body.append(box, note);
      const row = { item, name, value, note, why };
      this._rows.push(row);
      this._fill(row);
    }
  }

  _toggle(row) {
    if (row.note.hidden) this._open.add(row.item.entity);
    else this._open.delete(row.item.entity);
    this._fill(row);
  }

  _fill(row) {
    const open = this._open.has(row.item.entity) && Boolean(row.item.explanation);
    row.note.hidden = !open;
    if (row.why) row.why.setAttribute("aria-expanded", String(open));
    if (!open) return;
    row.note.replaceChildren(row.item.explanation);
    const meta = document.createElement("span");
    meta.className = "meta";
    if (row.item.source) meta.append(row.item.source, " · ");
    const link = document.createElement("a");
    link.textContent = this._config.more_info || "More info";
    link.setAttribute("role", "button");
    link.tabIndex = 0;
    const go = (event) => { event.preventDefault(); event.stopPropagation(); this._moreInfo(row.item.entity); };
    link.addEventListener("click", go);
    link.addEventListener("keydown", (event) => { if (event.key === "Enter" || event.key === " ") go(event); });
    meta.appendChild(link);
    row.note.appendChild(meta);
  }

  _name(item, state) {
    if (item.name) return item.name;
    const hass = this._hass;
    const entry = hass?.entities?.[item.entity];
    const device = entry?.device_id ? hass?.devices?.[entry.device_id] : null;
    const friendly = state?.attributes?.friendly_name || item.entity;
    return shortName(friendly, device ? (device.name_by_user || device.name) : "");
  }

  _value(state) {
    if (!state || state.state === "unavailable" || state.state === "unknown") return "–";
    try {
      if (typeof this._hass.formatEntityState === "function") return this._hass.formatEntityState(state);
    } catch (err) { /* an older frontend: the raw state below */ }
    const unit = state.attributes?.unit_of_measurement;
    return unit ? `${state.state} ${unit}` : String(state.state);
  }

  _update() {
    if (!this._hass || !this._rows) return;
    const word = this._config.explain || "Explanation";
    for (const row of this._rows) {
      const state = this._hass.states[row.item.entity];
      const name = this._name(row.item, state);
      if (row.name.textContent !== name) row.name.textContent = name;
      if (row.why) row.why.setAttribute("aria-label", `${word}: ${name}`);
      const text = this._value(state);
      if (row.value.textContent !== text) row.value.textContent = text;
    }
  }

  static getStubConfig() {
    return { layout: "list", items: [{ entity: "sensor.solis_soc", explanation: "How full the battery is." }] };
  }
}

/* The dashboard strategy custom:solis-webcontrol: the layout comes from the
 * integration (dashboard_views.py), so it always matches its entities. */
class SolisDashboardStrategy extends Base {
  static async generate(config, hass) {
    const lang = (config && config.language) || (hass.locale && hass.locale.language) || hass.language;
    return hass.callWS({ type: "solis_webcontrol/dashboard", ...(lang ? { language: String(lang) } : {}) });
  }
}

if (typeof customElements !== "undefined" && !customElements.get(STRATEGY_TAG)) {
  customElements.define(STRATEGY_TAG, SolisDashboardStrategy);
}

if (typeof customElements !== "undefined" && !customElements.get(VALUES_TYPE)) {
  customElements.define(VALUES_TYPE, SolisValuesCard);
  window.customCards = window.customCards || [];
  window.customCards.push({ type: VALUES_TYPE, name: "Solis values", description: "Solis values, each with an explanation", preview: false });
}

if (typeof customElements !== "undefined" && !customElements.get(TYPE)) {
  customElements.define(TYPE, SolisHouseCard);
  window.customCards = window.customCards || [];
  window.customCards.push({ type: TYPE, name: "Solis house", description: "The Solis plant in cross-section, live", preview: false });
  console.info(`%c SOLIS-HOUSE-CARD %c ${VERSION} `, "background:#f08a24;color:#fff;border-radius:3px 0 0 3px", "background:#333;color:#fff;border-radius:0 3px 3px 0");
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = { flows, intensity, fmtKw, fmtW, fmtKwh, fmtPct, levelColour, sunPlace, daylight, stringGroups, stringPath, num, shortName, esc };
}
