# Plan: batteristyrning via det officiella API:ts tidsluckor

Utkast 2026-12-10, byggt samma dag (`slots.py`, `openapi.py`). Avvikelser
från utkastet:

* Nyckeln anges bara under Konfigurera, inte i den första guiden.
* Luckan får gå över midnatt (23:39-00:40), som ägarens egna nattluckor; den
  kapas inte vid 23:59. Provas skarpt en kväll.
* Håll är laddluckan med 0 A. Den andra kandidaten provas bara om den inte
  håller.
* En lucka är en daglig tid. Det som föraren håller sparas i Home
  Assistants lagring och tas bort, eller tas upp igen med aktuell setpoint,
  vid första avläsningen efter en omstart.
* En körande SolisCloud-strategi (Solis AI med flera) ger nak, eftersom den
  skriver luckorna själv.

## Varför

Real-time Control (portalens `/seng/saveRule`) når växelriktaren efter 1 till
20 minuter, eller aldrig, utan att portalen visar skillnad:

| Sparat | Kommando | Batteriet följde |
|---|---|---|
| 9/12 12.35 | standby | efter 10 till 15 min |
| 9/12 13.12 | urladdning 1 kW | aldrig (20 min) |
| 9/12 14.06 | urladdning 1 kW | inom 5 min |
| 9/12 14.52 | standby | inom 3,5 min |
| 9/12 15.36 | laddning 1 kW | aldrig (25 min) |
| 9/12 16.09 | laddning 1 kW | inom 1,5 min |
| 10/12 08.05 | laddning 1 kW | aldrig (27 min) |
| 10/12 08.32 | stopp + laddning 2 kW | efter 15 till 20 min |

En laddlucka skriven via det officiella API:t (10/12 10.06, 5 A) gav 2,1 kW
vid första mätningen, under 40 sekunder efter skrivningen, och slutade inom
4 minuter när luckan slogs av. Skrivningarna går som Modbus via loggern och
kan läsas tillbaka direkt.

## Mål

* EMS-kontraktet är oförändrat: `number.<prefix>_battery_power_setpoint`,
  plus laddar, minus laddar ur, 0 lämnar tillbaka, 100 W håller.
* Ett kommando når växelriktaren inom en minut och bekräftas genom att
  registren läses tillbaka, inte bara genom portalens strategistatus.
* Ägarens egna inställningar rörs inte, utom det som styrningen kräver, och
  det återställs vid återlämning.

## Utformning

### 1. Transport för det officiella API:t (`openapi.py`, ny)

* `https://www.soliscloud.com:13333`, signering HMAC-SHA1 över
  `POST\nContent-MD5\napplication/json\nDate\npath`, rubriken
  `Authorization: API <nyckel-id>:<signatur>`.
* `read(cid)`, `read_batch(cids)` (`/v2/api/atRead`, `/v2/api/atReadBatch`),
  `control(cid, value, old)` (`/v2/api/control`, med `yuanzhi` = gamla värdet).
* Felkoder: B0072 offline, B0610 saknad behörighet; övriga med backoff som
  portalens klient. Hemligheten loggas aldrig.

### 2. Inställningsguiden

* Ett nytt, valfritt steg: nyckel-id och hemlighet för det officiella API:t.
  Ägaren skriver in dem själv, precis som lösenordet. Steget går också att
  nå i efterhand via alternativen.
* Guiden kontrollerar nyckeln genom att läsa cid 636 (lagringsbitarna) och
  TOU v2-flaggan (0xAA55). Utan TOU v2 erbjuds inte tidsluckorna.
* Växelriktarens serienummer finns redan i posten.

### 3. Två styrmetoder bakom samma gränssnitt

* `control_method`: `slots` (förval när en nyckel finns) eller `realtime`
  (dagens väg, kvar som reserv för den som saknar nyckel).
* `Controller` behåller `write`, `release`, `settle`, `renewal_due` och
  `back_online`; metoden väljer vilken bakomliggande del som skickar.

### 4. Förarens egen lucka

* Styrningen använder bara lucka 6, för laddning och urladdning (laddning:
  brytare 5921, tid 5961, ström 5963, SoC 5933; urladdning: brytare 5927,
  tid 5987, ström 5986, SoC 5984). Luckorna 1 till 5 rörs aldrig.
* När styrningen slås på läses lucka 6. Är den påslagen av ägaren blir det
  nak, och inget skickas.

### 5. Kommandona

* **Laddning P:** ström = P / batterispänningen, avrundad till hela ampere
  (1 A är ungefär 0,41 kW vid 413 V) och begränsad av max laddström.
  SoC-mål 100. Tid från växelriktarens klocka minus 1 minut till plus
  60 minuter. Nätladdningsbiten på. Urladdningsluckan av.
* **Urladdning P:** urladdningsluckan med ström på samma sätt, SoC-gräns =
  överurladdnings-SoC (golvet). Laddluckan av. Nätladdningsbiten tillbaka
  till ägarens värde.
* **Håll (100 W):** oprövat. Två kandidater som provas skarpt: laddluckan med
  0 A, eller laddluckan med SoC-mål lika med nuvarande SoC. Fungerar ingen
  av dem får håll betyda egenförbrukning, och det sägs i README.
* **Återlämning (0):** båda luckorna av, tiden 00:00-00:00, nätladdningsbiten
  tillbaka till ägarens värde.

### 6. Ordning och bekräftelse

* Först ström och SoC, sedan tid, sist brytaren. Vid byte mellan laddning och
  urladdning stängs den ena luckan innan den andra öppnas.
* Varje skrivet register läses tillbaka. Avviker värdet blir det nak med
  registret och värdet i orsaken.
* Ack när återläsningen stämmer. Batterivakten (`battery_verdict`) gäller som
  i dag på de vanliga mätningarna.

### 7. Förnyelse, midnatt och säkerhet

* Var 40:e minut flyttas luckans sluttid fram. Bara tidsregistret skrivs.
* Om Home Assistant stannar tar luckan slut av sig själv inom en timme, precis
  som Real-time Controls timme i dag.
* Midnatt: om växelriktaren inte tar en lucka som 23:30-00:30 kapas tiden vid
  23:59 och förnyelsen efter midnatt öppnar en ny tid. Provas skarpt en kväll.
* Tiden räknas efter växelriktarens egen klocka (cid 56), inte Home
  Assistants, så att en klocka som går fel inte förskjuter luckan.

### 8. Nätladdningsbiten

* Läs, ändra, skriv av cid 636. Bara bit 5 ändras.
* Ägarens värde sparas när styrningen slås på och återställs vid återlämning.
* Ändras biten av något annat medan en laddning pågår rapporteras det.

### 9. Offline och konflikter

* Offline-spärren gäller som i dag. B0072 räknas också som offline.
* Är solis_cloud_control installerad kan den skriva samma register. README
  säger att lucka 6 hör till Webcontrol. På ingarö kan den ligga kvar så
  länge ingen rör lucka 6.

## Tester

* Enhetstester: signering mot ett känt värde, ström ur effekt och spänning,
  luckans tid inklusive midnatt, bit 5 utan att andra bitar ändras, skrivordning,
  återläsning som avviker, ägarens lucka 6 upptagen, B0072 och B0610.
* HA-tester: inställningsguiden med och utan nyckel, alternativflödet.

## Skarpa prov på ingarö (varje steg med ditt ja)

1. Laddning 2 kW, byte till 1 kW, urladdning 1 kW, håll, återlämning.
2. Förnyelse över luckans sluttid.
3. Midnatt, en kväll.
4. EMS skrivskydd av, och EMS styr ett dygn under bevakning.

## Öppna frågor

1. Är lucka 6 rätt lucka för styrningen?
2. Ska Real-time Control ligga kvar som reserv för den som saknar API-nyckel?
3. Om håll inte går att göra med luckor: räcker egenförbrukning?
4. Release: detta blir nästa version efter grenen `calendar-versions`
   (26.12.x). Ska de lokala commitarna 071a841 till 946c6c9 släppas först?
