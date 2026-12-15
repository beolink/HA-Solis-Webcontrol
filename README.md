# Solis Webcontrol

A Home Assistant integration that reads a Solis hybrid inverter through the
**SolisCloud web portal**, logged in with the plant owner's user name and
password, and steers its battery for EMS Steward: through the official
SolisCloud API's time slots where the owner has an API key, or the portal's
Real-time Control otherwise (see Control below).

> [!WARNING]
> **Temporary. This uses the web portal, not an API.**
> It talks to www.soliscloud.com the way the portal's own web page does. That
> is not an interface Solis offers to integrations, and it is meant to be
> replaced: by the official SolisCloud API once Solis grants access (requested
> 2026-12-04), and preferably by a local connection (Modbus over RS485, or a
> Solarman logger stick), which needs no cloud at all.
>
> Know the risks before you install it:
>
> * **Terms of service.** Automated use of the web portal is not something
>   Solis has agreed to. The account could be limited or blocked.
> * **Fragile.** Solis can change the portal, its signing or its login at any
>   time, and this stops working without warning. Expect breakage.
> * **The password is stored in Home Assistant.** The portal hands out no
>   token that outlives a session, so the owner's SolisCloud password is kept
>   in the config entry (`.storage/core.config_entries`, plain text) to log in
>   again. Anyone with access to Home Assistant's files or backups can read
>   it. Use it only on a Home Assistant you trust, and change the password
>   when you stop using the integration.
> * **Too many failed logins** make the portal ask for a captcha. The
>   integration does not retry a refused login; it asks you to log in again.

## What it does

* Logs in like the portal (`/user/login2`, MD5 of the password, signed
  requests) and reads the inverter and the plant every 60 s (adjustable,
  30 s at the least). After a failure the pause doubles, up to 15 minutes.
  The logger itself reports about every five minutes.
* Publishes the telemetry under the names EMS Steward reads, with a prefix of
  your choice (`solis` by default).
* Has the EMS inverter contract's control entities, **off by default**:
  written to the inverter's time slot 6 through the official API, or as the
  portal's Real-time Control. Both were run on a real inverter (see *Tested
  on* below).

The details of the portal are in [PROTOCOL.md](PROTOCOL.md).

## Install

HACS: add this repository as a custom repository (Integration), install, then
restart Home Assistant. Or copy `custom_components/solis_webcontrol` into
`/config/custom_components/`.

Add it under Settings, Devices & services, Add integration, *Solis
Webcontrol*: the SolisCloud user name (or e-mail), the password and the entity
prefix. With one plant and one inverter they are picked for you; otherwise
you choose. The last step asks about the anonymous statistics (below).

If the portal wants the account verified (a code by e-mail or SMS), log in
once on www.soliscloud.com in a browser, then try again.

## Devices

The plant shows as three devices, each with what the portal knows about it:

* **The inverter**: model (`S6-EH3P12K-H-EU(21A)`), model code, serial number
  and firmware (`220016-040005 (HMI 2204, DSP 1605)`).
* **The battery**, under the inverter: its type, maker where the portal
  names one, and serial number.
* **The data logger**, under the inverter: its model and serial number, and
  whether it is connected.

## Entities

Signs are EMS Steward's, the same as the Ferroamp drivers:

| Entity | Unit | Sign / meaning |
|---|---|---|
| `sensor.<prefix>_soc` | % | battery state of charge |
| `sensor.<prefix>_battery_power` | W | **+ discharging**, − charging |
| `sensor.<prefix>_grid_power` | W | **+ import**, − export |
| `sensor.<prefix>_solar_power` | W | PV (DC input) power |
| `sensor.<prefix>_consumption_power` | W | house load |
| `sensor.<prefix>_backup_load_power`, `_inverter_ac_power` | W | backup port, inverter AC output |
| `sensor.<prefix>_max_charge_power`, `_max_discharge_power` | W | the lower of the BMS's and the inverter's current limit, × the battery's voltage, at most the inverter's rated power |
| `sensor.<prefix>_battery_capacity` | kWh | as entered in the portal |
| `sensor.<prefix>_battery_stored_energy`, `_battery_usable_energy` | kWh | SoC × capacity; the part above the over-discharge SoC |
| `sensor.<prefix>_grid_power_l1` … `_l3`, `_grid_current_l1` … `_l3`, `_grid_voltage_l1` … `_l3` | W, A, V | the grid meter per phase, **+ import** |
| `sensor.<prefix>_grid_frequency`, `_grid_power_factor` | Hz | |
| `sensor.<prefix>_pv1_power`, `_pv1_voltage`, `_pv1_current`, … | W, V, A | each PV input the inverter has |
| `sensor.<prefix>_*_today`, `_*_month`, `_*_year`, `_*_total` | kWh | solar, grid import, grid export, battery charge, battery discharge, consumption |
| `sensor.<prefix>_battery_state` | | charging, discharging, standby, offline |
| `sensor.<prefix>_strategy` | | Solis's own scheduling strategy (*Solis AI* …) |
| `binary_sensor.<prefix>_dispatch` | | on while SolisCloud Dispatch runs the battery |
| `switch.<prefix>_solis_ai` | | *Solis AI controls the inverter*: on while Solis's smart control plans the battery; switch it off to let EMS steer (below) |
| `binary_sensor.<prefix>_online`, `_logger_online`, `_battery_alarm` | | the portal says online and the sample is fresh; the logger's link; a battery alarm code |
| `sensor.<prefix>_inverter_status`, `_storage_mode`, `_overdischarge_soc`, `_force_charge_soc`, `_offgrid_soc`, `_battery_voltage`, `_battery_current`, `_battery_soh`, `_bms_*`, `_inverter_temperature`, `_rated_power`, `_pv_capacity`, `_export_limit`, `_power_limit`, `_commissioned`, `_warranty_until`, `_last_update` | | diagnostics |

Off by default (enable them under the device): the inverter's own AC
voltage and current per phase, the backup port's voltages, its frequency,
reactive and apparent power, the DC bus voltage and the grid's reactive
power.

The power and SoC sensors go *unavailable* when the portal's latest sample is
more than 20 minutes old, so EMS sees a dead link as stale, not as a house
standing still.

How the signs are derived: the portal's `psum` is + export, − import (seen
live: −5.2 kW while the house drew 5.1 kW at night), so it is turned; the
meter's phases (`gridDetailVo.gridPowerA` …) carry the same sign and are
turned too. The battery's size comes from `batteryPower` and its direction
from `batteryDirection` (1 charging, 2 discharging, 3 standby, 4 offline).
All are covered by the tests (`tests/test_parse.py`, `tests/test_parse_full.py`).

## Dashboard

The integration makes no dashboard and writes nothing to your dashboards.
It brings a dashboard **strategy** and its own cards; you choose whether to
use them.

**The whole dashboard**: add a dashboard (Settings, Dashboards, *Add
dashboard*, *New dashboard from scratch*), open it, choose *Edit dashboard*
in its menu, then *Raw configuration editor*, and replace what is there
with:

```yaml
strategy:
  type: custom:solis-webcontrol
```

Add `language: sv` (or `en`) under `type` to pin the language; otherwise
it follows your profile. Each time the dashboard is opened, it is drawn
from the plants' current entities. It has six tabs:

* **Overview**: the house in cross-section, live (below), the figures right
  now and today's, and the last day's power and SoC.
* **Energy**: today, this month, this year and in total, and 30 days of
  daily bars.
* **Grid**: power, current and voltage per phase.
* **Solar**: each PV string's power, voltage and current.
* **Battery**: level, energy, health, limits and settings.
* **System**: model, serial numbers and firmware of the inverter, the
  battery and the data logger, the inverter's status, and the control.

Every value has a blue **ⓘ** after its name. It opens what the value
means and where it comes from (SolisCloud's inverter or plant values, worked
out by the integration, or the integration's own control), with a link to
Home Assistant's own dialog for the entity; tapping the value opens that
dialog too. The texts are in `explanations.py`, in Swedish and English, and
the tests check that every entity has one.

Nothing of it is stored, so there is nothing an update could overwrite. To
change it by hand, choose *Take control* in the dashboard's menu: Home
Assistant then turns it into an ordinary dashboard of your own, which the
integration never touches.

**The house card** (`custom:solis-house-card`) is the integration's own: the
house cut open from the side, each PV string a group of panels on the roof
with its own conduit to the inverter, the battery cabinet with its level,
the grid on an overhead line to the meter, and the house's loads. Energy runs
as moving dashes, faster and brighter with the power, in the flow's
direction; the sun and the moon follow `sun.sun`. The figures stand under the
picture, with today's energy, Solis's strategy and a note while SolisCloud
Dispatch runs the battery. It pauses off screen and stands still under
*reduce motion*. To put it on a dashboard of your own (prefix `solis`):

```yaml
type: custom:solis-house-card
entities:
  solar: sensor.solis_solar_power
  grid: sensor.solis_grid_power
  battery: sensor.solis_battery_power
  house: sensor.solis_consumption_power
  soc: sensor.solis_soc
  strings:
    - sensor.solis_pv1_power
    - sensor.solis_pv2_power
  usable: sensor.solis_battery_usable_energy
  strategy: sensor.solis_strategy
  dispatch: binary_sensor.solis_dispatch
  online: binary_sensor.solis_online
  solar_today: sensor.solis_solar_energy_today
  import_today: sensor.solis_grid_import_today
  export_today: sensor.solis_grid_export_today
```

Only `grid` or `solar` is needed; leave out what you do not have. The same
file holds the values card (`custom:solis-values-card`, an explanation per
value) that the strategy's other cards are. The integration serves the file
at `/solis_webcontrol/solis-house-card.js` and loads it in the frontend
itself, so no resource has to be added, in YAML mode either.

**From 26.12.0 or earlier:** the integration built a dashboard named
*Solis* then. It stays where it is, as an ordinary dashboard of yours, and
is no longer updated. To get the strategy's instead, replace its raw
configuration with the three lines above, or delete it under Settings,
Dashboards. A resource `/solis_webcontrol/solis-house-card.js` the old
version added under Settings, Dashboards, Resources is no longer needed
and can be deleted.

### Binding in EMS Steward

In the EMS wizard's telemetry step, with the prefix `solis`:
SoC `sensor.solis_soc`, battery power `sensor.solis_battery_power` (keep
*invert battery sign* on, as for Ferroamp: + means discharge here), grid power
`sensor.solis_grid_power`, solar `sensor.solis_solar_power`, house
consumption `sensor.solis_consumption_power`.

## Solis AI

`switch.<prefix>_solis_ai`, *Solis AI controls the inverter*, is on while
SolisCloud's smart control (Solis AI, the strategy behind the *SolisCloud
Dispatch* tag) is the plant's strategy and runs: it plans the battery's
charging from prices, the solar forecast and the consumption.

* **Off** stops Solis AI the way the portal's own switch does
  (`/seng/stationStrategy/runtime/switch`, PROTOCOL.md); the inverter runs
  its own mode.
* **On** is refused: start Solis AI in the SolisCloud app or portal.
  SolisCloud's start starts the strategy chosen last, and on a real plant
  that was the owner's stored Real-time Control rule, not Solis AI
  (PROTOCOL.md, 2026-12-15).
* The switch is only there when the portal reports the strategy's state, and
  it refuses where the account may not control the plant or a virtual power
  plant has full control of it.

## Control (off by default)

The EMS inverter contract is here:

* `number.<prefix>_battery_power_setpoint`: W, **+ charge, − discharge**, 0
  hands the battery back to the inverter's own mode, 100 W holds.
* `switch.<prefix>_control_enabled`: **off by default. While it is off,
  nothing is built or sent to the inverter.**
* `binary_sensor.<prefix>_following` and `sensor.<prefix>_last_command`
  (idle, pending, ack, nak, with the reason and the last command).
* `number.<prefix>_grid_power_limit`: kept and reported, never sent.

There are two ways to the inverter, chosen under *Configure*:

* **Time slots (official API)**, with a key for the official SolisCloud API.
  The setpoint is written to the inverter's own time slot 6 and read back:
  it reaches the inverter within a minute. The way to use when you have a
  key.
* **Real-time Control (web portal)**, without a key. SolisCloud delivers it
  after 1 to 20 minutes, or not at all, with nothing in the portal to tell
  (PROTOCOL.md). Kept for owners without a key.

### Through the inverter's time slots

Ask Solis for API access to your SolisCloud account, create a key in
SolisCloud's API management, and enter its key id and secret under
*Configure*. The key is checked by reading the inverter (it must report six
charge and six discharge slots, TOU v2) before it is kept. It is stored in
Home Assistant like the password and left out of diagnostics; an empty
secret field keeps the stored one, and an empty key id forgets the key.

**Slot 6 belongs to the integration** (charge slot 6 and discharge slot 6):
keep your own slots in 1 to 5, which are never written. If slot 6 is
switched on when control first takes over, the command is a *nak* and
nothing is sent. While a SolisCloud strategy runs (Solis AI and the other
strategies of the plant page write the time slots themselves) the command
is a *nak* too: switch Solis AI off first.

| Setpoint | Slot 6 |
|---|---|
| above 150 W | Charge slot at setpoint / battery voltage in whole amperes (1 A is about 0.4 kW at 413 V; at most the battery's charge limit), up to 100 %, grid charging (storage mode bit 5) on; the discharge slot off |
| 1 to 149 W (EMS's 100 W hold) | Charge slot at 0 A, grid charging as you had it |
| below 0 | Discharge slot at the setpoint in amperes, down to one above the inverter's over-discharge SoC (the lowest a slot takes); the charge slot off, grid charging as you had it |
| 0 | Both slots off and their times 00:00-00:00, grid charging as you had it |

The slot runs from the inverter's own clock a minute ago to an hour ahead
(across midnight as night slots do; verified live on both sides of
midnight) and is written
again every 40 minutes, which moves its end. Values are written current and
SoC first, then time, then grid charging, the switch last, and everything
written is read back: a value that reads back different is a *nak* that
names the register. Only bit 5 of the storage mode is changed; your own
value is kept in Home Assistant's storage and put back on every hand back.
After an ack the battery is watched as with Real-time Control (*nak* when it
does something else for 15 minutes).

A discharge slot needs some room above its SoC: on the test plant it stood
still with the battery at 23 % and the slot at 21 %, and discharged at 31 %
with the same slot. Near the over-discharge SoC a discharge can therefore
end in the *nak* for standing still.

A time slot is a daily time: **a slot left switched on runs again at the
same time the next day.** If Home Assistant stops, the slot ends within the
hour, and the integration takes it off again (or takes it up with the
current setpoint, if the switch is on) at its first poll after it is back.
Switch control off before you remove the integration or delete the key;
removing it while slot 6 is held writes a warning to the log.

### Through Real-time Control

The setpoint is written as the portal's **Real-time Control**, one of the
strategies in the plant page's EMS window (Solis AI, Peak-Valley Arbitrage,
Manual Schedule, Real-time Control). It takes an action, a power and a
number of hours. Unlike the portal's *Inverter control*, it needs no
disclaimer and no command ids of the inverter's firmware.

**A save chooses and starts Real-time Control by itself**, a few seconds
after the portal's answer, as the portal's own EMS window does (verified
2026-12-04). The driver never sends a start: on the first live step a start
sent right after the save started the default strategy, Solis AI, instead.
After a save the plant is read again; *last command* is *pending* until the
plant reports Real-time Control running (checked again on every poll), *ack*
once it does, and *nak* if it has not within three minutes. A setpoint of 0
and the switch going off stop the strategy only while Real-time Control is
the plant's strategy, so the owner's own strategy is never stopped; a save
that had not yet taken when it was handed back is stopped by the next poll
if it starts after all.

| Setpoint | Real-time Control |
|---|---|
| above 150 W | Charge at the setpoint in kW (0.1 to the plant's limit, 12 kW here), up to 100 %, grid charging allowed |
| 1 to 149 W (EMS's 100 W hold) | Standby: the battery neither charges nor discharges |
| below 0 | Discharge at the setpoint in kW, down to the owner's over-discharge SoC (at least the window's 21 %) |
| 0 | Real-time Control is stopped (only while it is the chosen strategy); the inverter runs its own mode |

Each command stands one hour. It is saved again when the action changes,
when the power moves by 200 W or more, and after 40 minutes, so it does not
run out while EMS still wants it. SolisCloud holds back a save over a
command that still runs (the inverter finishes the running one, and gets
the held one only when the strategy is touched again), so the same action
again, a renewal or a new power, is stopped first and saved 20 seconds
later; a different action replaces the running one directly. After a hand
back the battery is watched to the last rule's end: doing the last command
again at its power is reported on *last command* (a save delivered late;
nothing is sent for it, it runs out at its hour's end). While the plant is
offline (the portal says so, the data logger is not connected, or no
reading for 20 minutes) nothing is saved: the portal would store the
command and could deliver it once the logger is back, after EMS has moved
on. *Last command* says so, and the command is sent at the first poll that
has the plant back. A hand back (0) is still sent. When the renewals stop (Home Assistant
down, the link gone), the hour runs out by itself: SolisCloud then stops
Real-time Control and the inverter runs its own mode. The owner's own
settings in the rule (the export and import limits, the battery reserve and
its switch) are sent back exactly as they were read; one the rule does not
carry is left out, never filled in. The command is refused (nothing sent)
where a limit is on without its power, where a discharge is asked before
the over-discharge SoC has been read, and where the plant's window has no
Real-time Control with charge, discharge and standby set in power. The rule
is read from the portal once each time the switch goes on.

### Inverter settings to check first

Battery control only asks; the inverter's own settings in SolisCloud decide
what it may do. Check these before you turn the switch on (all seen on the
first plant, December 2026):

* **Grid charging allowed** in the inverter's storage mode (Self-Use with
  grid charging). A charge sent at night once stood still while it was
  off, and charged at once after it was turned on; a later charge ran with
  it off, though, and SolisCloud was seen turning it off when a Real-time
  Control command ended. Whether it is needed is open; check it if a charge
  stands still.
* **Battery reserve and over-discharge SoC.** The battery does not
  discharge below them; a discharge asked below a reserve stands still.
  Real-time Control sends the reserve's switch as the rule or the battery
  settings have it, and leaves it out where neither says.
* **No virtual power plant.** A plant that has joined one (SolisCloud
  Dispatch) is steered by the portal, which refuses Real-time Control.
* **Solis AI and scheduled strategies.** A save of Real-time Control
  replaces the plant's strategy, but Solis AI was seen starting again by
  itself; turn it off if EMS is to steer, and watch *last command* for a
  *nak* that says the strategy was taken over.

The battery check reports a command the battery does not follow (standing
still for 15 minutes) as *nak*, whichever of these is the cause.

### Tested on

Both ways were run on one plant: a **Solis S6-EH3P12K-H-EU(21A)** hybrid
inverter, firmware **220016-040005** (HMI 2204, DSP 1605), with its data
logger reporting to SolisCloud, in December 2026. Powers are the portal's
readings, which come about every five minutes.

**Time slots (official API)**, 2026-12-10:

| Command | What the battery did |
|---|---|
| Charge 2 kW (5 A) | −2 043 W and −2 082 W at the first two readings |
| Charge 1 kW (2 A) | about −800 W at the first reading |
| Hold (charge slot at 0 A) | 0 W; the house was fed from the grid |
| Discharge 1 kW (2 A, slot SoC 21 %) | +837 W at SoC 31 %; 0 W at SoC 23 %, too near the slot's SoC |
| Hand back | both slots off, 00:00-00:00, storage mode 1; self-use from the next reading |
| Renewal after 40 minutes | the slot's end moved, read back at once; charging went on past the first end |
| A slot across midnight (written in the driver's form through the same API) | charged on both sides of midnight |

Since 2026-12-11 EMS Steward steers the plant this way; its first command,
charge 3 kW, read −2.9 kW within five minutes.

**Real-time Control (web portal)**, 2026-12-04 to 2026-12-10:

| Command | What the battery did |
|---|---|
| Standby (EMS's 100 W hold) | 0 W, from 3 to 15 minutes after the save |
| Discharge 1 kW | exactly 1 kW from the next reading; once it stood still for 20 minutes (*nak*) |
| Charge 1 kW | about −930 W within 1.5 minutes; once it stood still for 25 minutes (*nak*) |
| Hand back (0) | the strategy stopped; self-use within minutes |
| Renewal (stopped and saved again) | delivered after 15 to 20 minutes |
| An hour run out without a renewal (Standby, saved from the portal's own window) | SolisCloud stopped Real-time Control by itself, with no strategy chosen; the inverter ran its own mode |

**The Solis AI switch**, 2026-12-15: *off* stopped the running strategy
within seconds. *On* (the portal's start) started Real-time Control with its
stored charge rule instead of Solis AI, so the switch no longer starts
anything.

SolisCloud delivered a Real-time Control save after 1 to 20 minutes, or not
at all; time slots reached the inverter within a minute. The details and
every run are in [PROTOCOL.md](PROTOCOL.md).

## Anonymous statistics

We would be glad if you tick the box. The daily report is how we see which
versions and set-ups are actually in use and where the integration logs
warnings and errors, so we can develop it further and find and fix faults
faster, also the ones nobody has reported. The last step of setting up the
integration asks, with the box unticked; change it any time under
*Settings, Devices and services, Solis Webcontrol, Configure*
(*Send anonymous statistics*).

Ticked, it sends one report a day to stats.rnet.se: the integration's and
Home Assistant's versions, installation type, the country and language set
in Home Assistant, a position rounded to about 11 km, the number of entities
and devices, and how many warnings and errors the integration logged, never
what they said. Never a name, an address, a serial number, a plant id, an
entity name or a reading from the inverter, and the IP address is not stored.
Unticking it stops the reports; what was already sent stays, anonymous and
per day, and is erased on request. What is collected and why:
https://stats.rnet.se/integritet

## Development

```bash
pip install pytest pytest-asyncio aiohttp
```

```bash
pytest -q
```

The Home Assistant tests need `pytest-homeassistant-custom-component`:

```bash
pytest -c tests_ha/pytest.ini tests_ha
```

The tests run on recorded portal answers (`tests/fixtures/`) with every id,
serial number, name and address replaced.

## Versions

Releases are numbered by the calendar as `YY.M.N`: the year's last two
digits, the month without a leading zero, and a running number that starts
at 0 every month. `26.12.0` is the first release of December 2026, `26.12.1`
the next one, and `27.1.0` the first of January 2027. The number tells when
a release came out, not how large the change is: the changelog says what
changed. The last version numbered the old way was 0.5.2, and HACS and Home
Assistant rank every calendar version above it.

## License

Apache 2.0.
