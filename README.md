# Solis Webcontrol

A Home Assistant integration that reads a Solis hybrid inverter (and, later,
steers its battery) through the **SolisCloud web portal**, logged in with the
plant owner's user name and password.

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
* Has the EMS inverter contract's control entities, **off by default and not
  yet run against a real inverter** (see Control below).

The details of the portal are in [PROTOCOL.md](PROTOCOL.md).

## Install

HACS: add this repository as a custom repository (Integration), install, then
restart Home Assistant. Or copy `custom_components/solis_webcontrol` into
`/config/custom_components/`.

Add it under Settings, Devices & services, Add integration, *Solis
Webcontrol*: the SolisCloud user name (or e-mail), the password and the entity
prefix. With one plant and one inverter it is set up at once; otherwise you
choose.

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

Tick *Dashboard* under the integration's Configure and save: a dashboard
named **Solis** appears in the sidebar, with six tabs:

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
the tests check that every entity has one. With resources kept in YAML and
the card file not added, the tabs use Home Assistant's own tiles and rows,
without the explanations.

It is built again from the current entities each time the dialog is saved
with the box ticked; what you changed by hand on its tabs is replaced then,
tabs you added yourself are kept. Unticking it takes the plant off, and the
dashboard goes with the last plant unless you added tabs of your own.

**The house card** (`custom:solis-house-card`) is the integration's own: the
house cut open from the side, each PV string a group of panels on the roof
with its own conduit to the inverter, the battery cabinet with its level,
the grid on an overhead line to the meter, and the house's loads. Energy runs
as moving dashes, faster and brighter with the power, in the flow's
direction; the sun and the moon follow `sun.sun`. The figures stand under the
picture, with today's energy, Solis's strategy and a note while SolisCloud
Dispatch runs the battery. It pauses off screen and stands still under
*reduce motion*. The integration serves it at
`/solis_webcontrol/solis-house-card.js` and adds it as a Lovelace resource; with
resources kept in YAML, add that URL as a `module` resource by hand. The
same file holds the values card (`custom:solis-values-card`) the other cards
are.

### Binding in EMS Steward

In the EMS wizard's telemetry step, with the prefix `solis`:
SoC `sensor.solis_soc`, battery power `sensor.solis_battery_power` (keep
*invert battery sign* on, as for Ferroamp: + means discharge here), grid power
`sensor.solis_grid_power`, solar `sensor.solis_solar_power`, house
consumption `sensor.solis_consumption_power`.

## Solis AI

`switch.<prefix>_solis_ai`, *Solis AI controls the inverter*, is on while
SolisCloud's smart control (Solis AI, the strategy behind the *SolisCloud
Dispatch* tag) plans the battery's charging from prices, the solar forecast
and the consumption, and writes it to the inverter itself. It does what the
smart control's on and off does in the portal
(`/seng/stationStrategy/runtime/switch`, PROTOCOL.md):

* **Off** stops Solis AI. This is what has to happen before EMS steers the
  battery, as the two would otherwise take turns writing its schedule.
* **On** asks the portal first, as its own switch does. Where SolisCloud
  wants the owner to accept an agreement, or says the plant cannot run it,
  the switch says so and nothing is changed; that is settled in the portal.
* `switch.<prefix>_control_enabled` refuses to turn on while Solis AI runs,
  and Solis AI refuses to start while it is on.
* The switch is only there when the portal reports the strategy's state, and
  it refuses where the account may not control the plant or a virtual power
  plant has full control of it.

**Not yet switched on a real plant.** What the inverter does in the time
between Solis AI stopping and EMS taking over has not been seen.

## Control (off, unverified)

The EMS inverter contract is here:

* `number.<prefix>_battery_power_setpoint`: W, + charge, − discharge, 0 hands
  the battery back to the inverter's own mode, 100 W holds.
* `switch.<prefix>_control_enabled`: **off by default. While it is off,
  nothing is built or sent to the inverter.**
* `binary_sensor.<prefix>_following` and `sensor.<prefix>_last_command`
  (idle, pending, ack, nak, with the reason and the last command).
* `number.<prefix>_grid_power_limit`: kept and reported, never sent.

SolisCloud has no "charge at this power now". A command is written as
time-of-use slot 1, a short window from now that is renewed every five
minutes: a charge slot at W / battery voltage amperes, a discharge slot down
to the owner's over-discharge SoC, or a charge slot at 0 A for a hold, with
the slot's own on/off switch set to match. When the renewals stop, the window
runs out within ten minutes and the inverter is back on its own mode. A
setpoint of 0, and turning the switch off, gives slot 1 back as the owner had
it before the first command (or switches it off and clears it, when that is
not known after a restart). Slot 1 belongs to the driver while control is on.

**Not ready for use, and not run on any inverter yet.** Before it is tried:

1. **SolisCloud Dispatch.** The plant this was built for takes part in
   SolisCloud's own grid optimisation scheduling (the portal says so when you
   open *Inverter control*). It writes the same settings and will fight any
   other controller. Switch off *Solis AI controls the inverter* (above)
   first; the control switch refuses while it is on.
2. **The portal's disclaimer.** Remote control in the portal needs the owner
   to accept a disclaimer first. That is the owner's decision; the
   integration does not accept it.
3. **The command ids.** The option *Control map* is *None* by default, which
   refuses every command. The *time-of-use, six slots* map uses cids known
   from HMI 4B00 and later inverters; the S6-EH3P seen reports HMI 2204, so
   they must be checked against the portal's control tree for this inverter
   first. Even with a map chosen, the driver reads the slot's cids before
   every write and refuses unless they answer as the map says, including cid
   6798 answering 43605 (the way mkuthan/solis-cloud-control recognises a
   six-slot inverter).
4. **Grid charging** must be allowed in the inverter's storage mode; a charge
   command is refused while it is not. The storage mode itself is never
   written.
5. **Daily repeat.** A time-of-use slot repeats every day until it is
   cleared. The driver clears it when the setpoint goes to 0 and when the
   switch goes off, but if Home Assistant stops for good in the middle of a
   command, that ten-minute slot repeats daily until someone clears it in the
   portal.

Every live write needs the owner's go-ahead, step by step.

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

## License

Apache 2.0.
