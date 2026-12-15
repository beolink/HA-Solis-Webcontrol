# The SolisCloud web portal, as the integration uses it

Mapped 2026-12-04 from the portal's own JavaScript bundle (public, served from
`ui-cdn.soliscloud.com/prd-solis/solis/prd-solis-web-v4/`, page version
5.3.141) and from the request paths and response fields a logged-in portal
page fetched. No cookie, token or password was read from a browser.

## Transport

* Base: `https://www.soliscloud.com/api`. Every call is `POST <base><path>`
  with a JSON body (a few are GET; none used here).
* The page adds `localTime` (ms since epoch), `localTimeZone` (UTC offset in
  hours) and `language` ("2" = English, "12" = Swedish) to every body, trims
  strings and drops empty and null values.
* Headers:
  * `Content-MD5`: base64 of the MD5 of the exact body bytes.
  * `Time`: the date in RFC 1123 GMT (`new Date().toGMTString()`).
  * `Authorization`: `WEB 2424:` + base64(HMAC-SHA1(key, `"POST\n" + md5 +
    "\napplication/json\n" + time + "\n" + path)`), where `path` is the path
    without `/api` (`/station/detailMix`). This is the official API's scheme
    with the web client's key id 2424. The key itself is in the page bundle
    (two base64 halves), the same for every visitor.
  * `Content-Type: application/json;charset=UTF-8`, `language`, `Device-Id`
    (64 random hex characters, kept per browser), `Version: 5.3.141`,
    `platform: Web`, `X-Cloud-Platform: GLY`.
* Verified 2026-12-04 without logging in: a request signed this way gets
  `Z0001` ("Required request header 'token' ... is not present"), the same
  request with a wrong key gets HTTP 403 "wrong sign".
* Answers: `{"success", "code", "msg", "data", "traceId"}`. `code` "0" is
  good. `Z0001` means no session (log in again). The portal's page also
  treats B0049, B0054, B0053, 3, 4, 5, B0212, M0010, 401, B0791, B0820 and
  B0604 specially.

## Login

`POST /user/login2` with `{"userInfo": <user name or e-mail>, "passWord":
md5hex(trimmed password), "yingZhenType": 1}`.

* `code` "0": logged in. The session is a cookie; the answer's `data` (the
  user) also carries a `token`, which the page drops before it stores the user
  (it relies on the cookie). The integration keeps the cookie and sends the
  token as the `token` header when there is one.
* "3", "4": a verification code (e-mail or SMS) is needed; "5": the e-mail
  must be activated; B0212, M0010: account messages. After more than five
  failed logins the page asks for a captcha, so the integration never retries
  a refused login on its own (Home Assistant's re-authentication flow takes
  over).

## Reading

| Path | Body | What it gives |
|---|---|---|
| `/station/list` | `pageNo, pageSize, states:"0", stationType:"1", selectAreaValue:[], dataNumber:0` | `data.page.records[]`: `id` (19 digits, as a string), `stationName`, `capacity`/`capacityStr`, live summary |
| `/inverter/listV2` | `stationType:0, currentPage:1, pageSize, pageNo:1, stationId` | `data.page.records[]`: `id`, `sn`, `model`, `state` |
| `/station/detailMix` | `id, sence:"v2", needCheckSingleInverter:false` | the plant's flow (about 500 fields) |
| `/inverter/detail` | `id` | the inverter (about 800 fields) |

Fields used, each with its unit in `<field>Str` ("kW", "W", "kWh" ...):

| Field (inverter detail) | Meaning | Seen live |
|---|---|---|
| `dataTimestamp` | sample time, ms, string | logger reports about every 5 min |
| `batteryCapacitySoc` | SoC % | 20 |
| `batteryPower` + `batteryDirection` | battery power and direction: 1 charging, 2 discharging, 3 standby, 4 offline (the page's own reading) | 0, 3 |
| `psum` | grid power, + export, − import | −5.199 kW with the house at 5.149 kW |
| `familyLoadPower` | house load | 5.149 kW |
| `dcPac` | PV (DC input) power | 0 at night |
| `pac` | inverter AC output | 0 |
| `bypassLoadPower` | backup port load | 0 |
| `storageBatteryVoltage`, `storageBatteryCurrent` | battery V, A | 412.2 V |
| `batteryHealthSoh` | SoH % | 100 |
| `batteryCMaxiSet`, `batteryDMaxiSet` | battery charge/discharge current limits, A | 50, 50 |
| `socDischargeSet` | over-discharge SoC % | 20 |
| `energyStorageControl` | storage mode code (cid 636) | "21" |
| `eToday`, `eTotal` | PV energy | |
| `gridPurchased{Today,Total}Energy`, `gridSell{Today,Total}Energy` | grid energy | |
| `batteryToday{Charge,Discharge}Energy`, `batteryTotal{Charge,Discharge}Energy` | battery energy | |
| `homeLoad{Today,Total}Energy` | house energy | |
| `machine`, `model`, `hmiVersionAll`, `dspmVersionAll` | model, firmware | S6-EH3P12K-H-EU, model 3319, HMI 2204 |

More fields read since 0.2.0 (the full recorded answer is in
`tests/fixtures/inverter_detail_full.json` and `station_detail_full.json`):

| Field | Meaning |
|---|---|
| `sn`, `collectorsn`, `collectorModel`, `collectorState` | inverter serial, the logger's serial, model ("WL") and link (1 = online) |
| `productModel`, `version`, `nationalStandardstr`, `acOutputType` | model code, firmware ("220016-040005"), grid standard ("G59/3"), 3 = three phases |
| `dcInputtype` | the last PV input, counted from 0 (3 = PV1 to PV4) |
| `uPv<n>`, `iPv<n>`, `pow<n>` (+ `pow<n>Str`) | each PV input's V, A, power; the portal lists 32 |
| `gridDetailVo.gridPowerA/B/C`, `gridCurrentA…`, `gridVoltageA…`, `gridFac`, `gridPowerFactor`, `gridReactivePower` | the grid meter per phase; power − while importing, like `psum` |
| `uAc1..3`, `iAc1..3`, `fac`, `reactivePower`, `apparentPower`, `dcBus`, `bypassAcVoltage(B/C)` | the inverter's own AC side and DC bus |
| `e{Month,Year}`, `gridPurchased{Month,Year}Energy`, `gridSell…`, `battery{Month,Year}{Charge,Discharge}Energy`, `homeLoad{Month,Year}Energy` | energy per month and year |
| `batteryVoltage`, `batteryChargingCurrent`, `batteryDischargeLimiting`, `batteryList[0].batteryChargingVoltage` | the BMS's voltage, current limits and charge voltage |
| `batteryType`, `batteryNum`, `batteryJump.batterySn`, `batteryJump.belongCompany` | battery type, count, serial and maker ("OTHER" = not named) |
| `batteryAlarm`, `batteryFailureInformation01/02` | battery alarm codes ("0" = none) |
| `offGridDDepth`, `socChargingSet` | off-grid over-discharge SoC, force-charge SoC |
| `faultCodeDesc`, `pLimitSet`, `pEpmSet` | status text ("Generating"), output limit %, export limit (EPM) |
| `fisGenerateTime`, `updateShelfEndTime` | commissioned, warranty end (ms) |
| `deviceTags[]` (`tagCode` ST001, "SolisCloud Dispatch") | the inverter takes part in Dispatch |

From the station detail: `capacity` (PV kWp), `batteryCapacity` (kWh, as
entered), `inverterPower`, `priceGroupId` ("SE3"), `apiSourceName` ("Nord
Pool"), `money`, and `smartEnergyConfig.currStrategyName` ("Solis AI") with
`supportStrategyNamesStr`. Its `addrDetail`, region and weather fields name
the place and are never kept.

The station detail has the same flow under `power` (PV), `psum`,
`familyLoadPower`, `batteryPower`, `batteryPercent`, `batteryDirection`, and the
day's energy under `dayEnergy`, `gridPurchasedDayEnergy`, `gridSellDayEnergy`,
`batteryChargeEnergy`, `batteryDischargeEnergy`, `homeLoadEnergy`. Its battery
lifetime totals read 0 where the inverter's do not.

## Solis's smart control (Solis AI)

From the page bundle (`useStationGuide-*.js`, `index-CdxB3iBQ.js`), the
portal's "EMS management mode" switch on the plant page:

| Path | Body | Purpose |
|---|---|---|
| `/seng/stationStrategies` | `stationId` | before starting: `data.status` 0 = may start (1, 2, 12 not supported, 3 offline, 4 a third-party logger, 5, 6, 56 a trial applied for); `popAgreement` with `agreementType`, `agreementUrl` = the owner must accept an agreement first |
| `/seng/stationStrategy/runtime/switch` | `stationId, targetStatus` (1 start, 0 stop) | starts or stops the current strategy; success is `code` "0" |
| `/seng/stationStrategy/rule`, `/seng/stationStrategy/saveRule` | | a strategy's rules (below) |

The state is `smartEnergyConfig.strategyStatus` in the station detail (1
running), with `currStrategyName` / `currStrategyTemplateCode` (ST001 = Solis
AI, the same code as the inverter's *SolisCloud Dispatch* tag). The page
refuses the switch where the station's `control` is not 1 (no rights) or
`isJoined` is true (a virtual power plant's full control). Switched on a
real plant on 2026-12-15: the start does not choose Solis AI (below).

### The EMS window's strategies (read 2026-12-04, not yet written; the control uses Real-time Control)

`/seng/stationStrategies` with `stationId, touscdVersion, scene:"v2"` lists
the strategies; on the plant this was built for: ST001 Solis AI, ST002
Semi-Automatic Mode (Peak-Valley Arbitrage), ST003 Manual Schedule, ST004
Real-time Control. Each has its own `strategyCode` (S00…), which
`/seng/stationStrategy/rule` (`stationId, strategyCode, touscdVersion`) takes
to give the saved rule. Saving goes through `/seng/saveRule/check`
(`stationId`) and then `/seng/stationStrategy/saveRule` with the rule, the
form's fields, `stationId, touscdSwitch:1, strategyCode,
strategyTemplateCode, touscdVersion, stationGridValidation, scene:"v2"`.
Saving a rule does **not** make that strategy the plant's current one: on
2026-12-04 a saved Real-time Control rule (A003, an hour) was stored with
the rule's `status` 0 ("禁用", disabled), `currStrategyTemplateCode` stayed
ST001, and `runtime/switch` with `targetStatus` 1 then started Solis AI.
How the page changes the current strategy is not known yet. What the page
bundle (`index-CdxB3iBQ.js`, read 2026-12-04) and the plant show:

* The EMS drawer's OK builds `{...rule, stationId, touscdSwitch:1, powerUnit,
  strategyCode, touscdVersion, strategyTemplateCode, stationGridValidation}`
  plus the form's fields (for ST004 the `fastControl` form: `actions,
  current, soc, powerUnit, kiloPower, durationHour, allowGridCharge,
  send/takeEnergyPowerLimitSwitch, send/takeEnergyKiloPower,
  minDischargeProtectionSoc`), calls `/seng/saveRule/check` and, after the
  third-party EMS question, `/seng/stationStrategy/saveRule`; then it only
  refreshes. That is what the integration sends. There is no separate call
  that selects a strategy.
* The template codes in the bundle: ST001 Solis AI, ST002 and ST007
  Peak-Valley, ST003 Manual Schedule, ST004 Real-time Control (`fastControl`),
  ST101, ST102 (a simpler `realTimeControl` form: `actions, kiloPowerValue,
  durationHour`), ST103.
* The card's switch only ever sends `runtime/switch` with `targetStatus`;
  turning it on asks `/seng/stationStrategies` first. Clicking the card while
  stopped opens the drawer.
* With the strategy stopped, the station detail has `currStrategyCode` ""
  and `currStrategyTemplateCode` falling back to `defaultStrategyCode`
  (ST001), plus `currStrategyRemainSeconds` / `currStrategyRemainMinutes`
  (0; presumably the time left of a real-time command). Starting then
  started Solis AI.

**Verified 2026-12-04 23:58:** saving Real-time Control (Standby, an hour)
from the portal's own EMS window, with the plant's EMS stopped, made ST004
the chosen strategy *and* started it: the card's EMS switch went on, the
rule's `status` became 1 ("启用"), and the station detail showed
`touscdStrategyTemplate` / `currStrategyTemplateCode` ST004,
`strategyStatus` 1 and `currStrategyRemainSeconds` 3542. The page sends only
`/seng/saveRule/check` and `/seng/stationStrategy/saveRule` (its
third-party question's answer is not sent; `W()` ignores it); it never calls
`runtime/switch` after a save. So a save chooses and starts the strategy by
itself, a little later than the answer. The integration's first save
(22:55) was undone by its own `runtime/switch` 1 sent right after it: at
that moment the plant's strategy was still the default ST001, so Solis AI
was started and the real-time rule was left disabled.

**When the hour runs out (read 2026-12-05 00:59 to 01:07):** the portal
stops the plant's EMS by itself at `endTime`: `strategyStatus` 0,
`currStrategyCode` and `currStrategyTemplateCode` "" (no strategy chosen,
not even the default), `currStrategyRemainSeconds` 0, while the station's
`touscdStrategyTemplate` stays ST004 and the rule keeps `status` 1 with its
old start and end. Nothing else is started; the inverter is left on its own
storage mode (1, self-use without grid charging). The battery was at its
20 % floor throughout, so whether it still stood by or went back to
self-use could not be seen in its power.

The storage mode is Solis AI's to change: it read 21 (bits 0, 2, 4) while
Solis AI ran and 1 from 21:10, two minutes after Solis AI was stopped
(2026-12-04); Real-time Control left it at 1.

Real-time Control (ST004, the page's `fastControl` form): `actions` A001
Charge, A002 Discharge, A003 Standby (`deviceActionVos` / `realTimeActions`);
`kiloPower` 0.1 to 12 kW where `cdcParamType` is "power" (`current` in A
otherwise); `soc`, the charge cut-off (22 to 100) or discharge cut-off (21 to
100); `durationHour` 1 to 24; `allowGridCharge`; the export and import limits
(`sendEnergyPowerLimitSwitch/KiloPower`, `takeEnergyPowerLimitSwitch/
KiloPower`). `/seng/realtime/query` (`stationId`) gives the limits and
`chargeGridSettingSwitch`. The rule carries the portal's question whether a
third-party EMS or VPP controls the plant (answering yes refuses), which the
page asks before enabling; no disclaimer is involved. Every request carries
`X-Theme: dark` (see the client).

## Remote control (not yet exercised)

From the page bundle (`index-C9ZwvfpT.js`, `index-zDJfFNDr.js`):

| Path | Body | Purpose |
|---|---|---|
| `/command/remoteControl/rightAndPass` | `deviceId, deviceTypeV2, collectorId` | whether the account may control the device |
| `/device/control/webTree` | `deviceId, deviceType:"inverter"` | the tree of controllable items for this inverter (`id` = cid, `widgetType`, `registerAddrRead`, show rules) |
| `/device/atReadBatch` | `cids:"a,b,c", deviceId, deviceType:"inverter"` | current values: `data[] = {cid, msg, yuanzhi}` |
| `/device/atRead` | `cid, deviceId, deviceType` | one value |
| `/device/atCommand` | `cid, value, deviceId, deviceType:"inverter"` (+ `yuanzhi`, the old value) | write one value; success is `code` "0" and `data[0].code` "0" |
| `/device/atControlBatch` | | several values at once |
| `/device/checkPassWord`, `/device/changePassWord` | `passWord` (md5), `cid` | a 4-digit device password some items ask for |

Opening "Inverter control" in the portal for this plant first showed a notice
that the device takes part in **SolisCloud Dispatch** (grid optimisation
scheduling; "manual actions may override the optimized settings"), then a
**disclaimer** the owner must accept. It was declined, so the tree of cids for
this inverter has not been read.

The integration does not use this path; see the EMS window above.

## When the station detail stops naming the strategy (2026-12-09)

From about 14.00 on 2026-12-09 the plant's `smartEnergyConfig` came back
with `strategyStatus` 0, no `currStrategyCode` or `currStrategyTemplateCode`,
`showEntryButton` 0 and `showSysQuickSetting` 0; the portal (new bundle
`index-DfUftXtp.js`) then draws no EMS cards. Real-time Control still ran:
a discharge saved at 14.06 held the battery at 1 kW from the 14.10 reading
until its hour ran out at 15.06. The strategy list (`/seng/stationStrategy/
list`) still marks the chosen strategy with `status` 1, and Real-time
Control's rule carries `startTime` and `endTime` in the plant's local time,
so the driver reads the chosen strategy from the list, and takes Real-time
Control as running while now is inside its hour, whenever the station detail
names none.

The rule saved then still carried `minDischargeProtectionSoc` 80 without
`dischargeProtectionSocRegSwitch`, although the driver now sends the switch
(off, as the battery settings have it); whether that switch is what let the
14.06 discharge through, after the 13.12 one stood still at 45 %, is open.

## A save while a command runs does not reach the inverter (2026-12-09)

Charge 1 kW saved 17.20 (rule 17.20 to 18.20): charging from the 17.20
reading. The driver's renewal saved the same rule again at 18.01; the portal
then showed the rule as 18.01 to 19.01, still chosen. The inverter went on
with the first command and stopped it at 18.20, its own end: self-use from
the 18.20 reading, while the portal still showed Real-time Control chosen
(so the driver went on reporting ack). Setpoint 0 at 18.33 stopped the
strategy (status 0 in the list); self-use at the 18.35 reading. From the
18.40 reading the battery charged at 1 kW again, with control off and no
strategy chosen in the portal, until the renewed rule's end (charging at the
19.05 reading, self-use at 19.10). So a rule saved while another runs is
held back, and is delivered after all when the strategy is touched again,
here by the stop. A renewal by saving again is therefore not a renewal, and
handing back after one does not stop what was held back.

## Saves while the logger is offline (2026-12-10)

The data logger fell silent at 23.25.53 on 2026-12-09 (the inverter detail
kept that timestamp, the collector offline; the official API's entities went
unavailable too). Real-time Control saves at 00.20 and 00.46 were stored by
the portal (the rule read back with the new power and hour) and answered
"Command execute fail". Whether a stored save reaches the inverter when the
logger returns was not seen; the driver no longer makes one while the plant
is offline.

## Time slots through the official API (2026-12-10)

The official SolisCloud API (`https://www.soliscloud.com:13333`, a key from
SolisCloud's API management, HMAC-SHA1 signing as documented) reads and
writes the inverter's settings as Modbus through the data logger:
`/v2/api/atRead` (one cid, `data.msg`), `/v2/api/atReadBatch` (`cids`
comma separated, a list of lists of `{cid, msg}`) and `/v2/api/control`
(`cid`, `value`, and for bit-mask registers `yuanzhi`, the old value).
B0072 means the inverter is offline; B0610 that the key may not use the cid
(the passive-mode cids 184, 185 and 188 answered so on the test plant).

The test plant's inverter has TOU v2 (cid 6798 = 43605, 0xAA55): six charge
and six discharge slots.

| | Switch | Time | Current (A) | SoC |
|---|---|---|---|---|
| Charge slot 1 | 5916 | 5946 | 5948 | 5928 |
| Charge slot 6 | 5921 | 5961 | 5963 | 5933 |
| Discharge slot 1 | 5922 | 5964 | 5967 | 5965 |
| Discharge slot 6 | 5927 | 5987 | 5986 | 5984 |

The twelve switches are bits 0 to 11 of one register (charge 1 to 6, then
discharge 1 to 6); a switch is written as `1` or `0` with the register's old
value as `yuanzhi`. Times are `HH:MM-HH:MM`. Cid 636 is the storage mode
(bit 0 self-use, bit 1 TOU, bit 4 battery reserve, bit 5 grid charging),
cid 56 the inverter's clock (`YYYY-MM-DD HH:MM:SS`), 7224 and 7226 the
battery's charge and discharge current limits, 158 the over-discharge SoC.

Live, 2026-12-10: grid charging on (636: 1 to 33), charge slot 1 at
10:05-10:35, 5 A, SoC 100, written at 10.06.23. The first reading after it,
10.06.59, showed the battery charging at 2 092 W (5 A at about 413 V). The
slot switched off at 10.18; the reading at 10.21.59 showed self-use again.
Every value read back at once. Real-time Control does not use bit 5: the
storage mode stayed 1 while it charged at 2 kW from the grid.


First run of slot control, 2026-12-10: charge slot 6 at 5 A (written
14.54.24) charged at 2 095 W at the first reading, 14.56.59; at 2 A, 807 W
at the first reading. A discharge slot SoC of 20 (the over-discharge SoC)
was answered without an error and kept at its old 50: a slot's SoC must lie
above the over-discharge SoC (solis_cloud_control offers that + 1 as the
lowest). The hand back left both slots off, 00:00-00:00, storage mode 1.

Second run, 2026-12-10 (with the SoC fix):

| Written | Command | Readings after |
|---|---|---|
| 15.15.10 | charge 2 kW, 5 A | -2 043 W (15.19), -2 082 W (15.24) |
| 15.25.16 | discharge 1 kW, 2 A, SoC 21 (read back) | 0 W at SoC 23 (15.29, 15.34), house 3.5 kW from the grid |
| 15.38.14 | hold, charge slot 0 A | 0 W (15.39), house 1.8 kW from the grid |
| 15.40.23 | hand back | self-use: +1 231 W discharge (15.44) |

The hold stands: the battery neither charged nor served the house, which
self-use did before and after. The discharge slot did not discharge at
SoC 23 % with its SoC at 21, and it kept the battery from the house as
well. The battery reserve SoC (cid 157) is 80 here, with the reserve bit
(636 bit 4) off; a Real-time Control discharge stood still the same way at
45 % on 2026-12-09. Not yet tried above 80 %.

Renewal, 2026-12-10: charge 1 kW (2 A) written 16.09.33, slot 16:07-17:08
by the inverter's clock. At 16.50.05, 40 minutes on, the driver wrote the
time again: 16:47-17:48, read back on the inverter at once. The battery
charged at 761 to 809 W on every reading from 16.14 to 17.14, past the
first end at 17.08. The hand back at 17.18 left both slots off,
00:00-00:00, storage mode 1, and self-use took over (7 296 W to a 7.5 kW
house at 17.19).

Midnight and discharge, 2026-12-10 evening (charge slot 6 written directly
through the official API, discharge through the driver):

| Inverter clock | Written | Readings after |
|---|---|---|
| 22.14.56 | charge 12 A, slot 22:12-00:30 (now before midnight) | -5 046 W (22.19), -5 095 W (22.24) |
| 22.23.39 | slot 23:50-22:48 (now in the part after midnight) | -5 102 W (22.29) |
| 22.43.54 | driver: discharge 1 kW, 2 A, SoC 21, slot 22:42-23:43 | +837 W (22.49), +836 W (22.54) at SoC 31 % |
| | driver: hand back at 22.55 | slots off, 00:00-00:00, storage mode 1 |

A slot whose start is after its end runs across midnight, on either side
of it, so the driver's night slots hold. The discharge slot that stood
still at SoC 23 % discharged at 31 % with the same SoC of 21 and the
battery reserve SoC (157) still at 80, untouched: the reserve was not what
stopped it, the battery's nearness to the slot's SoC was.

## The smart-control switch on a plant that names no strategy (2026-12-15)

The first live run of the Solis AI switch, through the driver (26.12.0),
with EMS read-only and battery control off (slot 6 handed back 08.44.59).
Before it, the station detail named no strategy (`strategyStatus` 0, no
`currStrategyCode`, `currStrategyTemplateCode` or `touscdStrategyTemplate`)
and every strategy in the list had `status` 0. Real-time Control's stored
rule was still the last one saved on 2026-12-10: A001 charge 2 kW, SoC 100,
grid charging allowed.

| Time | Sent | What the portal said |
|---|---|---|
| 08.45.06 | Solis AI on while control was on | refused by the driver, nothing sent |
| 08.45.25 | Solis AI on: `/seng/stationStrategies` (status 0, no agreement), then `runtime/switch` 1 | the list marked **Real-time Control** chosen (`status` 1), its rule re-timed to 08:45-09:45 with `status` 1: the stored charge, not Solis AI |
| 08.45.53 | Solis AI off: `runtime/switch` 0 | Real-time Control `status` 0 again, rule `status` 0, `strategyStatus` 0 |

So `runtime/switch` 1 starts the strategy chosen last (here Real-time
Control, from the slot-control tests), with its stored rule moved to the
present hour, and not Solis AI, even though the station detail names none.
The start says nothing of which strategy it starts, so a start sent for
Solis AI may start the owner's stored Real-time Control instead.
`runtime/switch` 0 stopped the strategy within seconds; the start had not
reached the inverter (battery 0 W and storage mode 1 at the 08.47, 08.52
readings). Control and EMS were turned back on at 08.53 and 08.54, and the
driver's hold took slot 6 again at once (ack).

