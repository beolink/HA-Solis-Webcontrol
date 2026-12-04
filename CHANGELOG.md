# Changelog

## 0.4.0 (unreleased)

* The control writes EMS's setpoint as the portal's **Real-time Control**
  (the EMS window's strategy ST004): charge or discharge at the setpoint in
  kW, standby for EMS's hold, an hour at a time, saved again when the action
  or the power changes and renewed every 40 minutes. A setpoint of 0 and
  turning the switch off stop the strategy. No disclaimer and no inverter
  command ids are involved, so the *Control map* option and the time-of-use
  slot code are gone.
* Turning the control on no longer waits for Solis AI to be off: the first
  command makes Real-time Control the plant's strategy. Turning Solis AI on
  again chooses it again first.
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
