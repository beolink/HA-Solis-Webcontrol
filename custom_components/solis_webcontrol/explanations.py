"""What each value on the Solis dashboard means, and where it comes from.

Shown under a value when its blue "i" is pressed, the way the CTC and NIBE
pages explain theirs (www/solis-house-card.js, the values card). Free of Home
Assistant imports, like dashboard_views.py, so every text is checked without
an installation (tests/test_explanations.py).

Every text is written twice, in Swedish and in English, as one :class:`Text`.
The page is built in Home Assistant's language; Swedish where it is Swedish,
English otherwise. A name in a text is the name the reader sees on the page.
Where what a value does has not been seen on a real plant, the text says so
rather than guessing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Text:
    sv: str
    en: str

    def get(self, lang: str) -> str:
        return self.sv if lang == "sv" else (self.en or self.sv)


# Where a value comes from.
INVERTER = Text("SolisCloud, växelriktarens värden", "SolisCloud, the inverter's values")
STATION = Text("SolisCloud, anläggningens värden", "SolisCloud, the plant's values")
COMPUTED = Text("Räknat av integrationen ur SolisCloud-värdena", "Worked out by the integration from SolisCloud's values")
OWN = Text("Integrationens egen styrning, inte SolisCloud", "The integration's own control, not SolisCloud")
STRATEGY = Text("SolisCloud, anläggningens smarta styrning", "SolisCloud, the plant's smart control")

EXPLAIN: dict[str, Text] = {
    # --- right now ---------------------------------------------------------
    "solar_power": Text(
        "Vad solpanelerna ger just nu, alla strängar tillsammans.",
        "What the solar panels give right now, all strings together."),
    "grid_power": Text(
        "Effekten mot elnätet just nu, som elmätaren som växelriktaren läser mäter den. Positiv när huset "
        "köper el, negativ när det säljer. Samma tecken som EMS Steward använder.",
        "The power to and from the grid right now, as measured by the meter the inverter reads. Positive "
        "while the house buys, negative while it sells. The same sign EMS Steward uses."),
    "battery_power": Text(
        "Effekten in i eller ut ur batteriet just nu. Positiv när batteriet laddar ur till huset eller "
        "nätet, negativ när det laddas. Samma tecken som EMS Steward använder.",
        "The power into or out of the battery right now. Positive while the battery discharges to the "
        "house or the grid, negative while it charges. The same sign EMS Steward uses."),
    "consumption_power": Text(
        "Vad huset använder just nu. SolisCloud räknar fram det ur sol, batteri och nät.",
        "What the house uses right now. SolisCloud works it out from solar, battery and grid."),
    "backup_load_power": Text(
        "Effekten till det som sitter på växelriktarens reservutgång (backup). Det som sitter där får "
        "ström från batteriet även vid strömavbrott.",
        "The power to what is wired to the inverter's backup output. What sits there is fed from the "
        "battery during a power cut as well."),
    "inverter_ac_power": Text(
        "Växelriktarens effekt på AC-sidan, mot huset och nätet.",
        "The inverter's power on its AC side, towards the house and the grid."),
    "last_update": Text(
        "När växelriktaren senast skickade värden till SolisCloud. Alla värden på sidan är lika gamla som "
        "detta. Dataloggern skickar med några minuters mellanrum.",
        "When the inverter last sent values to SolisCloud. Every value on the page is as old as this. "
        "The data logger sends every few minutes."),
    # --- the battery -------------------------------------------------------
    "soc": Text(
        "Hur fullt batteriet är, i procent av kapaciteten, som batteriets BMS rapporterar det.",
        "How full the battery is, as a percentage of its capacity, as the battery's BMS reports it."),
    "battery_state": Text(
        "Om batteriet laddar, laddar ur eller står still, enligt SolisCloud.",
        "Whether the battery is charging, discharging or standing still, as SolisCloud says."),
    "battery_capacity": Text(
        "Batteriets storlek i kWh, som SolisCloud anger den för anläggningen.",
        "The battery's size in kWh, as SolisCloud gives it for the plant."),
    "battery_stored_energy": Text(
        "Energin i batteriet just nu: laddningen gånger kapaciteten.",
        "The energy in the battery right now: the state of charge times the capacity."),
    "battery_usable_energy": Text(
        "Energin huset kan använda innan batteriet når Lägsta laddnivå. Under den laddar växelriktaren "
        "inte ur batteriet vid vanlig drift.",
        "The energy the house can use before the battery reaches the Over-discharge SoC. Below that the "
        "inverter does not discharge the battery in normal running."),
    "battery_soh": Text(
        "Batteriets hälsa enligt BMS:en: hur stor del av den ursprungliga kapaciteten som finns kvar.",
        "The battery's health as its BMS gives it: how much of the original capacity is left."),
    "battery_voltage": Text(
        "Batteriets spänning, som växelriktaren mäter den på sin batteriingång.",
        "The battery's voltage, as the inverter measures it at its battery input."),
    "battery_current": Text(
        "Strömmen in i eller ut ur batteriet, som växelriktaren mäter den.",
        "The current into or out of the battery, as the inverter measures it."),
    "max_charge_power": Text(
        "Den största effekt batteriet kan laddas med just nu. Den lägre av BMS:ens och växelriktarens "
        "strömgräns gånger batteriets spänning, men aldrig mer än växelriktarens märkeffekt. SolisCloud "
        "anger gränserna bara i ampere.",
        "The most power the battery can be charged with right now. The lower of the BMS's and the "
        "inverter's current limit times the battery's voltage, but never more than the inverter's rated "
        "power. SolisCloud gives the limits in ampere only."),
    "max_discharge_power": Text(
        "Den största effekt batteriet kan laddas ur med just nu. Räknas på samma sätt som Största "
        "laddeffekt.",
        "The most power the battery can be discharged with right now. Worked out the same way as Max "
        "charge power."),
    "overdischarge_soc": Text(
        "Den laddning där växelriktaren slutar ladda ur batteriet vid vanlig drift (Overdischarge SOC i "
        "Solis inställningar). Det som är kvar under den sparas.",
        "The state of charge at which the inverter stops discharging the battery in normal running "
        "(Overdischarge SOC in Solis's settings). What is left below it is kept."),
    "force_charge_soc": Text(
        "Sjunker batteriet hit laddar växelriktaren det från nätet, så att det inte djupurladdas (Force "
        "charge SOC i Solis inställningar).",
        "Should the battery fall this low, the inverter charges it from the grid so it is not deeply "
        "discharged (Force charge SOC in Solis's settings)."),
    "offgrid_soc": Text(
        "Den lägsta laddningen vid strömavbrott, när huset går på batteriet i ödrift.",
        "The lowest state of charge during a power cut, while the house runs off the battery."),
    "bms_voltage": Text(
        "Batteriets spänning som BMS:en själv rapporterar den. Ligger nära Batteriets spänning.",
        "The battery's voltage as its BMS reports it. Close to Battery voltage."),
    "bms_charge_voltage": Text(
        "Den spänning BMS:en låter batteriet laddas upp till.",
        "The voltage the BMS lets the battery be charged up to."),
    "bms_charge_current_limit": Text(
        "Den största laddström BMS:en tillåter just nu. Den sänks när batteriet är nästan fullt eller "
        "för kallt eller varmt.",
        "The largest charge current the BMS allows right now. It goes down when the battery is nearly "
        "full, or too cold or too warm."),
    "bms_discharge_current_limit": Text(
        "Den största urladdningsström BMS:en tillåter just nu. Den sänks när batteriet är nästan tomt "
        "eller för kallt eller varmt.",
        "The largest discharge current the BMS allows right now. It goes down when the battery is nearly "
        "empty, or too cold or too warm."),
    "battery_alarm": Text(
        "På när batteriet eller BMS:en rapporterar ett larm. Koderna står i attributen, som SolisCloud "
        "ger dem.",
        "On when the battery or its BMS reports an alarm. The codes are in the attributes, as SolisCloud "
        "gives them."),
    # --- the grid ----------------------------------------------------------
    "grid_frequency": Text(
        "Nätets frekvens. Normalt mycket nära 50 Hz.",
        "The grid's frequency. Normally very close to 50 Hz."),
    "grid_power_factor": Text(
        "Hur stor del av effekten vid elmätaren som är verklig effekt. Nära 1 betyder nästan ingen "
        "reaktiv effekt. Tecknet följer riktningen, köp eller försäljning.",
        "How much of the power at the meter is real power. Close to 1 means almost no reactive power. "
        "The sign follows the direction, buying or selling."),
    "grid_reactive_power": Text(
        "Reaktiv effekt vid elmätaren: ström som pendlar fram och tillbaka utan att göra arbete. En "
        "villa betalar normalt inte för den.",
        "Reactive power at the meter: current that swings back and forth without doing work. A house "
        "normally does not pay for it."),
    "grid_phase_power": Text(
        "Effekten på fas {phase} vid elmätaren. Positiv vid köp, negativ vid försäljning. De tre faserna "
        "blir tillsammans Näteffekt.",
        "The power on phase {phase} at the meter. Positive while buying, negative while selling. The "
        "three phases add up to Grid power."),
    "grid_phase_current": Text(
        "Strömmen på fas {phase} vid elmätaren. Jämför med huvudsäkringens storlek.",
        "The current on phase {phase} at the meter. Compare it with the size of the main fuse."),
    "grid_phase_voltage": Text(
        "Spänningen på fas {phase} vid elmätaren. Normalt runt 230 V.",
        "The voltage on phase {phase} at the meter. Normally around 230 V."),
    # --- the inverter ------------------------------------------------------
    "inverter_status": Text(
        "Växelriktarens status som SolisCloud visar den, till exempel Generating när den är i drift, "
        "eller ett fel.",
        "The inverter's status as SolisCloud shows it, for instance Generating while running, or a fault."),
    "inverter_temperature": Text(
        "Temperaturen inne i växelriktaren.",
        "The temperature inside the inverter."),
    "storage_mode": Text(
        "Växelriktarens lagringsläge som SolisCloud anger det. Läget är ett tal där varje bit slår på en "
        "funktion. Attributen visar talet och bitarna, och ett tal som integrationen saknar namn för "
        "visas som kod.",
        "The inverter's storage mode as SolisCloud gives it. The mode is a number where every bit turns "
        "on a function. The attributes show the number and its bits, and a number the integration has no "
        "name for is shown as a code."),
    "rated_power": Text(
        "Växelriktarens märkeffekt, den effekt den är byggd för.",
        "The inverter's rated power, the power it is built for."),
    "pv_capacity": Text(
        "Solpanelernas sammanlagda toppeffekt (kWp), som den står för anläggningen i SolisCloud.",
        "The solar panels' combined peak power (kWp), as it stands for the plant in SolisCloud."),
    "export_limit": Text(
        "Hur mycket effekt växelriktaren får mata ut på nätet, som exportbegränsningen (EPM) är "
        "inställd.",
        "How much power the inverter may feed into the grid, as its export limit (EPM) is set."),
    "power_limit": Text(
        "Växelriktarens effektbegränsning i procent av märkeffekten. 100 % betyder ingen begränsning.",
        "The inverter's output limit as a percentage of its rated power. 100 % means no limit."),
    "commissioned": Text(
        "När växelriktaren först rapporterade till SolisCloud.",
        "When the inverter first reported to SolisCloud."),
    "warranty_until": Text(
        "När växelriktarens garanti går ut, enligt SolisCloud.",
        "When the inverter's warranty ends, as SolisCloud says."),
    "inverter_frequency": Text(
        "Frekvensen växelriktaren mäter på sin AC-sida. För felsökning.",
        "The frequency the inverter measures on its AC side. For troubleshooting."),
    "inverter_reactive_power": Text(
        "Växelriktarens reaktiva effekt. För felsökning.",
        "The inverter's reactive power. For troubleshooting."),
    "inverter_apparent_power": Text(
        "Växelriktarens skenbara effekt, verklig och reaktiv effekt tillsammans. För felsökning.",
        "The inverter's apparent power, real and reactive power together. For troubleshooting."),
    "dc_bus_voltage": Text(
        "Spänningen på växelriktarens inre likströmsbuss, mellan sol, batteri och nät. För felsökning.",
        "The voltage on the inverter's internal DC bus, between solar, battery and grid. For "
        "troubleshooting."),
    "inverter_phase_voltage": Text(
        "Spänningen på fas {phase} som växelriktaren mäter på sin AC-sida. För felsökning.",
        "The voltage on phase {phase} as the inverter measures it on its AC side. For troubleshooting."),
    "inverter_phase_current": Text(
        "Strömmen på fas {phase} genom växelriktarens AC-sida. För felsökning.",
        "The current on phase {phase} through the inverter's AC side. For troubleshooting."),
    "backup_phase_voltage": Text(
        "Spänningen på fas {phase} på växelriktarens reservutgång.",
        "The voltage on phase {phase} at the inverter's backup output."),
    "online": Text(
        "På när SolisCloud nyligen har fått värden från växelriktaren. Av betyder att värdena på sidan "
        "är gamla: växelriktaren eller dataloggern har inte hörts av på 20 minuter, eller SolisCloud "
        "säger att den är frånkopplad.",
        "On when SolisCloud has had values from the inverter lately. Off means the values on the page "
        "are old: nothing has been heard from the inverter or its data logger for 20 minutes, or "
        "SolisCloud says it is offline."),
    "logger_online": Text(
        "Om dataloggern, wifi-stickan på växelriktaren, är ansluten till SolisCloud.",
        "Whether the data logger, the Wi-Fi stick on the inverter, is connected to SolisCloud."),
    # --- the strings -------------------------------------------------------
    "pv_power": Text(
        "Effekten från solcellssträng {n}, panelerna som är kopplade till växelriktarens ingång PV{n}.",
        "The power from solar string {n}, the panels wired to the inverter's input PV{n}."),
    "pv_voltage": Text(
        "Spänningen på ingång PV{n}. Den är noll när det är mörkt.",
        "The voltage on input PV{n}. It is zero in the dark."),
    "pv_current": Text(
        "Strömmen från solcellssträng {n}.",
        "The current from solar string {n}."),
    # --- Solis's own control and the integration's -------------------------
    "strategy": Text(
        "Vilken av Solis egna strategier som är vald i SolisCloud, till exempel Solis AI. Om den "
        "faktiskt styr visar brytaren Solis AI styr växelriktaren.",
        "Which of Solis's own strategies is chosen in SolisCloud, for instance Solis AI. Whether it is "
        "actually in control is shown by the switch Solis AI controls the inverter."),
    "dispatch": Text(
        "På när SolisCloud märker växelriktaren med SolisCloud Dispatch, alltså att Solis egen styrning "
        "får ladda och ladda ur batteriet.",
        "On when SolisCloud tags the inverter with SolisCloud Dispatch, that is, Solis's own control may "
        "charge and discharge the battery."),
    "solis_ai": Text(
        "På medan Solis AI, SolisCloud:s smarta styrning, själv planerar batteriets laddning efter "
        "elpris, solprognos och förbrukning. Brytaren gör samma sak som av och på för smart styrning i "
        "SolisCloud-portalen. När Realtidsstyrning är vald strategi sparar brytaren Solis AI:s regel igen, "
        "och då väljer och startar portalen Solis AI själv. Solis AI kan inte startas medan Styrning på är på, "
        "och kräver SolisCloud att ägaren godkänner ett avtal görs det i portalen.",
        "On while Solis AI, SolisCloud's smart control, plans the battery's charging itself from prices, "
        "the solar forecast and the consumption. The switch does what the smart control's on and off "
        "does in the SolisCloud portal. Where Real-time Control is the chosen strategy, the switch saves "
        "Solis AI's rule again, and the portal then chooses and starts Solis AI by itself. Solis AI cannot be started "
        "while Control enabled is on, and should SolisCloud want the owner to accept an agreement, that "
        "is done in the portal."),
    "control_enabled": Text(
        "Slår på styrningen från EMS Steward. Av som standard, och då skickas ingenting till "
        "växelriktaren. På skickar integrationen det EMS ber om som SolisCloud:s Realtidsstyrning "
        "(ladda, ladda ur eller vila, en timme i taget, förnyad medan EMS vill samma sak). Ett sparat "
        "kommando väljer och startar Realtidsstyrning själv, några sekunder senare. Senaste kommando visar "
        "väntar tills portalen rapporterar det, och nekat om det inte skett inom tre minuter. Av lämnar tillbaka till växelriktarens eget läge. Styrningen är inte färdigprovad "
        "mot en riktig växelriktare.",
        "Turns on control by EMS Steward. Off by default, and then nothing is sent to the inverter. On, "
        "the integration sends what EMS asks for as SolisCloud's Real-time Control (charge, discharge "
        "or standby, an hour at a time, renewed while EMS wants the same). A saved command chooses "
        "and starts Real-time Control by itself, a few seconds later. Last command shows pending until the "
        "portal reports it, and refused if that has not happened within three minutes. Off hands back to the inverter's own mode. The control is not fully "
        "tried on a real inverter yet."),
    "battery_power_setpoint": Text(
        "Den effekt EMS Steward vill att batteriet ska ladda eller ladda ur med. Positiv betyder "
        "laddning, negativ urladdning. Noll lämnar tillbaka till växelriktarens eget läge, och under "
        "150 W står batteriet still. Skickas till växelriktaren bara när Styrning på är på.",
        "The power EMS Steward wants the battery to charge or discharge with. Positive means charge, "
        "negative discharge. Zero hands back to the inverter's own mode, and below 150 W the battery "
        "stands by. Sent to the inverter only while Control enabled is on."),
    "grid_power_limit": Text(
        "Hur mycket effekt EMS Steward vill att huset högst köper från nätet. Integrationen sparar och "
        "visar värdet men skickar det inte till växelriktaren.",
        "The most power EMS Steward wants the house to buy from the grid. The integration keeps and shows "
        "the value but does not send it to the inverter."),
    "last_command": Text(
        "Vad som hände med det senaste kommandot styrningen skickade: väntar, kvitterat eller nekat. "
        "Viloläge när inget har skickats.",
        "What became of the last command the control sent: pending, acknowledged or refused. Idle when "
        "nothing has been sent."),
    "following": Text(
        "Om växelriktaren gör det styrningen senast bad om. Den kontrolleras vid varje avläsning: av om "
        "något annat har tagit över anläggningen (Solis AI eller en annan strategi i appen), och av om "
        "batteriet faktiskt laddar, laddar ur eller står still som det ombads, i en kvart innan det räknas. "
        "Okänd när styrningen inte har skickat något.",
        "Whether the inverter does what the control last asked for. It is checked at every reading: "
        "whether something else has taken the plant over (Solis AI or another strategy in the app), and "
        "whether the battery really charges, discharges or stands by as asked, for a quarter of an hour "
        "before it counts. Unknown while the control has sent nothing."),
}

# The energy figures: what flows, and over which period.
FLOWS: dict[str, Text] = {
    "solar_energy": Text("El som solpanelerna har gett", "Electricity the solar panels have given"),
    "grid_import": Text("El som huset har köpt från nätet", "Electricity the house has bought from the grid"),
    "grid_export": Text("El som har sålts till nätet", "Electricity sold to the grid"),
    "battery_charge": Text("Energi som har laddats in i batteriet", "Energy charged into the battery"),
    "battery_discharge": Text("Energi som har laddats ur batteriet", "Energy discharged from the battery"),
    "consumption": Text("El som huset har använt", "Electricity the house has used"),
}
PERIODS: dict[str, Text] = {
    "today": Text("i dag, sedan midnatt", "today, since midnight"),
    "month": Text("denna månad", "this month"),
    "year": Text("i år", "this year"),
    "total": Text(
        "sedan växelriktaren driftsattes. SolisCloud avrundar totalerna till hela kWh, så de kan vara "
        "lägre än dagens värde i början. Home Assistants energipanel kan läsa dem",
        "since the inverter was commissioned. SolisCloud rounds the totals to whole kWh, so early on they "
        "can be lower than today's figure. Home Assistant's energy dashboard can read them"),
}

_SOURCE: dict[str, Text] = {
    "battery_capacity": STATION, "pv_capacity": STATION, "strategy": STATION,
    "solis_ai": STRATEGY,
    "battery_stored_energy": COMPUTED, "battery_usable_energy": COMPUTED,
    "max_charge_power": COMPUTED, "max_discharge_power": COMPUTED,
    "control_enabled": OWN, "battery_power_setpoint": OWN, "grid_power_limit": OWN,
    "last_command": OWN, "following": OWN,
}

_PHASE = re.compile(r"^(grid|inverter|backup)_(power|current|voltage)_(l[123])$")
_STRING = re.compile(r"^pv(\d+)_(power|voltage|current)$")
_ENERGY = re.compile(r"^(" + "|".join(FLOWS) + r")_(" + "|".join(PERIODS) + r")$")


def language(lang: str | None) -> str:
    return "sv" if str(lang or "").lower().startswith("sv") else "en"


def explain(key: str, lang: str | None) -> str | None:
    """The explanation of the value with this key (the part of its unique id
    after the inverter id), or None where there is none."""
    lang = language(lang)
    if key in EXPLAIN:
        return EXPLAIN[key].get(lang)
    if m := _PHASE.match(key):
        place, what, phase = m.groups()
        text = EXPLAIN.get(f"{place}_phase_{what}")
        return text.get(lang).format(phase=phase.upper()) if text else None
    if m := _STRING.match(key):
        n, what = m.groups()
        return EXPLAIN[f"pv_{what}"].get(lang).format(n=n)
    if m := _ENERGY.match(key):
        flow, period = m.groups()
        return f"{FLOWS[flow].get(lang)} {PERIODS[period].get(lang)}."
    return None


def source(key: str, lang: str | None) -> str:
    """Where the value comes from, in a few words."""
    return _SOURCE.get(key, INVERTER).get(language(lang))
