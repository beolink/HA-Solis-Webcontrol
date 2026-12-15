# Changelog

## 26.12.1 (2026-12-15)

* **No dashboard is made any more: a dashboard strategy instead.** The
  integration no longer creates, builds or rebuilds a dashboard, and writes
  nothing to your dashboards. A dashboard you make yourself with
  `strategy: type: custom:solis-webcontrol` in its raw configuration shows
  the same six tabs, drawn from the plants' entities each time it is opened;
  nothing of it is stored, so nothing can be overwritten, and *Take control*
  makes it an ordinary dashboard of your own (README: Dashboard). The
  *Dashboard* box under Configure is gone. A dashboard an earlier version
  built stays as it is, as yours, and is no longer updated.
* **The cards load by themselves.** The house card and the values card are
  loaded in the frontend by the integration, so no resource has to be
  added, in YAML mode either. The README has an example for the house card
  on a dashboard of your own.
* **The key is no longer copied from Solis Cloud Control.** Configure only
  takes the key you type; this integration never reads another
  integration's settings. A key copied before stays where it is.
* **Real-time Control sends only what it read.** The export and import
  limits and the battery reserve's switch go back exactly as the rule has
  them, and one the rule does not carry is left out instead of sent as off.
  A discharge is refused (nothing sent) until the over-discharge SoC has
  been read, and so is a command where a limit is on without its power.
* **The Solis AI switch only stops.** Turning it on is refused with a note to
  start Solis AI in the SolisCloud app or portal: run on a real plant,
  SolisCloud's start started the stored Real-time Control rule instead of
  Solis AI. Turning it off stops Solis AI as before.
* The house card shows Solis's strategy name as text, never as markup.
* The README lists the inverter and firmware both ways of control were run
  on, and what each command did.

## 26.12.0 (2026-12-11)

* **Battery control through the inverter's time slot 6.** With a key for the
  official SolisCloud API (Configure: key id, secret, and the way to
  control), a command is written to charge or discharge slot 6 through the
  data logger and read back. It reaches the inverter within a minute, where
  Real-time Control took 1 to 20 minutes or never arrived. Tried live:
  charge, hold, discharge, hand back, the 40-minute renewal past a slot's
  end, and slots across midnight. Slots 1 to 5 are never written; slot 6
  switched on by the owner is a nak. Grid charging (bit 5 of the storage
  mode) is on only while charging, and the owner's value is put back. What
  the driver holds is kept across restarts, so a slot is never left running
  daily. Real-time Control stays for owners without a key. The key is left
  out of diagnostics, which now redact the options too.
* **The key can be copied once from Solis Cloud Control** where that
  integration has one for the same inverter. A copy, not a link: nothing
  depends on Solis Cloud Control afterwards.
* **The dashboard follows updates.** It is built again at start when a new
  version builds it differently; before, its stored texts and explanations
  stayed as they were until the options were saved. Hand edits on its own
  tabs stay as long as the generated dashboard is the same. The System
  tab's note that control was untested is gone.
* **Real-time Control:** nothing is saved while the plant is offline
  (portal state, data logger, or no reading for 20 minutes), and the
  command is sent at the first poll with the plant back. The same action
  again over a running command (the renewal, a new power) is stopped first
  and saved after 20 s, since SolisCloud held back a plain re-save. A
  held-back command that runs after a hand back is reported on *last
  command* until its hour ends.
* The chosen strategy is read from the strategy list where the station
  detail no longer names one; the reserved SoC's switch goes with the
  reserved SoC.
* The setup guide asks the owner to check the inverter's own settings
  before battery control.
* **Setup asks about the anonymous statistics.** The last step of setting
  up the integration asks whether to send the anonymous daily report, with
  the box unticked. The report helps us develop the integration and find and
  fix faults faster, so we would be glad if you tick it; it can be changed
  any time under Configure.
* **Calendar versions.** Releases are numbered `YY.M.N` from this one on:
  the year, the month and a running number that starts at 0 every month
  (see Versions in the README). HACS and Home Assistant rank it above 0.5.2,
  the last version numbered the old way.

## 0.5.2 (2026-12-09)

* The repository's validation runs every HACS check; the integration itself
  is unchanged from 0.5.1.

## 0.5.1 (2026-12-09)

* The dashboard is on by default. A plant set up from now on gets it at once,
  and so does one where the choice was never saved; untick *Dashboard*
  under Configure to take it away, and it stays away.
* Anonymous usage statistics, off by default: one report a day to
  stats.rnet.se once the owner ticks *Send anonymous statistics* under
  Configure (versions, installation type, country, a position rounded to
  about 11 km, entity counts, how many warnings and errors were logged).
  No reading from the inverter, no serial number, no plant id.

## 0.5.0 (2026-12-05)

* The control keeps watching a command after it took. On every poll it
  checks that the plant still runs Real-time Control: if Solis AI or
  another strategy has taken over, or Real-time Control stopped, the
  *following* sensor turns off with the reason (EMS shows it as a Repairs
  issue). Nothing is sent from the watch, so a strategy the owner chose
  is not fought over before the command's renewal.
* It also checks that the battery does what it was asked: charging,
  discharging or standing by, from the portal's own readings. A battery
  that does something else for a quarter of an hour, on readings taken
  after the save, is a refusal that says what it measured ("asked to
  charge at 3 kW, measured standing still"). Near the cut-off it was
  given, a charge or a discharge is not judged.

## 0.4.2 (unreleased)

* A save chooses and starts Real-time Control by itself, as the portal's own
  window does (verified live). The driver no longer sends a start after a
  save (that start was what started Solis AI on the first live step); it
  waits for the plant to report Real-time Control running: *pending*, then
  *ack* from a later poll, or *nak* after three minutes.
* Handed back before a save has taken, the command is stopped by the next
  poll if it starts after all.
* Turning Solis AI on where Real-time Control is chosen saves Solis AI's
  rule, which starts it; no start is sent then.

## 0.4.1 (unreleased)

* The control writes EMS's setpoint as the portal's **Real-time Control**
  (the EMS window's strategy ST004): charge or discharge at the setpoint in
  kW, standby for EMS's hold, an hour at a time, saved again when the action
  or the power changes and renewed every 40 minutes. No disclaimer and no
  inverter command ids are involved, so the *Control map* option and the
  time-of-use slot code are gone.
* Saving the rule does not choose the strategy (seen live: Solis AI stayed
  chosen, and starting then started Solis AI). The driver reads the plant's
  strategy after every save and starts or stops it only while it is
  Real-time Control; otherwise the command is a nak and nothing is started.
* Turning Solis AI on where Real-time Control is chosen saves Solis AI's
  rule again and starts it only if the portal then reports it as chosen.
* The explanation of the setpoint had the sign the wrong way round: + is
  charge, − discharge, as the EMS contract says.

## 0.3.0 (unreleased)

* *Solis AI controls the inverter*: a switch that stops and starts Solis's
  smart control the way the portal's own switch does, so EMS can steer the
  battery. EMS control refuses to turn on while Solis AI runs, and Solis AI
  refuses to start while EMS control is on. Starting it asks the portal
  first; an agreement the owner must accept is left to the portal.
* Every value on the dashboard has a blue "i" that opens what it means and
  where it comes from, in Swedish and English (explanations.py), through a
  values card in the same file as the house card.
* The battery and the data logger are linked to the inverter by its device
  id. Home Assistant 2026.12 warns about the older way, which stops working
  in 2027.8; older cores keep it.
* The battery's maximum charge and discharge power is capped at the
  inverter's rated power. The portal gives the limits in ampere only, and
  50 A at the battery's voltage came to 20.7 kW on a 12 kW inverter.

## 0.2.0 (unreleased)

* Three devices with model, model code, serial number and firmware: the
  inverter, the battery and the data logger.
* Many more sensors from the same two portal answers: the grid meter per
  phase (power, current, voltage), frequency and power factor; each PV
  input's power, voltage and current; energy per month and per year; the
  battery's capacity (from the plant), stored and usable energy, BMS limits
  and settings; the inverter's status, rated power, PV capacity, export and
  power limits, commissioning and warranty dates; Solis's strategy and
  whether SolisCloud Dispatch runs the battery; the logger's link and a
  battery alarm. The rarely needed ones are off by default.
* The charge and discharge power limits now take the lower of the BMS's and
  the inverter's current limit.
* An optional dashboard (Configure, *Dashboard*) with six tabs, and the
  integration's own house card: the plant in cross-section with the flows
  live.
* Diagnostics leave out every serial number, id, the address, the region and
  the local weather.

## 0.1.0 (unreleased)

* Read part: login like the SolisCloud web portal, plant and inverter chosen in
  the config flow, telemetry under EMS Steward's names and signs, daily and
  total energy, diagnostics, re-authentication, growing pause after failures.
* Control part of the EMS inverter contract, off by default and refused until a
  control map is chosen; not yet run against an inverter.
