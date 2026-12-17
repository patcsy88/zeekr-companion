# Home charger sessions: import, cost and efficiency (proposal)

Status: **draft of 2026-12-16. The same day the owner approved Phase A in outline and decided the five points under "Owner decisions". The owner approved the requirements (FR-13 and AC-109 to AC-124 in `requirements.md`) on 2026-12-16.** **Phase A was built locally on 2026-12-17 at the owner's request** (migration `0025`, API, web, tests; `papaparse` 5.7.2 added): not released, not deployed, not tried on a real ChargerSync file or a real iPhone. Phase B is not built and not approved. A release and deploy still need the owner's approval. Items marked **open** need an answer before the part that depends on them can be built. Labels follow AGENTS.md: `confirmed`, `proposed`, `unverified`.

## Goal (owner, 2026-12-16)

All three, from the home wallbox's charging sessions:

1. Cost of home charging.
2. kWh totals.
3. km per kWh.

## Owner decisions (2026-12-16)

1. Phase A is approved in outline: a separate session table and import from the ChargerSync CSV, with no expense created.
2. The server stores a charger **label** only, never the serial number.
3. Cost is a **flat rate** the owner sets. The bill-based model in the earlier draft is not built.
4. A **CSV parsing library** may be added. The package and version are named at build and need the licence read and an audit (see "CSV parser").
5. **Requirements come first.** FR-13 and AC-109 to AC-124 are in `requirements.md` and were approved by the owner on 2026-12-16. The API contract is drafted in `docs/architecture/api-contracts.md` ("Home charger sessions, Phase A", 2026-12-16) and was approved by the owner on 2026-12-16, with only the CSV mapping still open (the owner answered the other open values the same day).

## Evidence

- **The wallbox** is an ABB Terra AC W22-G5-R-C-V2-0 (owner-stated). ABB's product details (dated 2026-04-20) give: 22 kW, 3-phase, 32 A, Type 2 fixed 5 m cable, RFID, Wi-Fi, Ethernet, Bluetooth and 4G, protocol OCPP 1.6. `confirmed` against ABB documents for that designation. Whether the installed unit matches (firmware, variant) is `unverified`.
- **OCPP:** the Open Charge Alliance certificate OCA.0016.1155.CS covers this designation on firmware V2.2.0 (OCPP 1.6 Core and Smart Charging passed; Advanced Security not tested). `confirmed` as a vendor claim. It is not used in Phase A.
- **Connection (owner-reported 2026-12-16):** the charger is on Wi-Fi, and the charger and the app host can reach each other. `unverified` by the agent.
- **ChargerSync export (owner-observed 2026-12-16):** the Statistics screen has an export button. The export is sent by email as a link. The link asks for the account email, the password and a captcha, then downloads a CSV. Excel and PDF are also offered. The CSV header, as pasted by the owner, is `Charger SN`, `Start Time`, `End Time`, `Energy`, `Duration`, `Cost`. One data row was pasted on 2026-12-17 with the serial blanked: `11/12/2026 14:30`, `12/12/2026 7:18`, `87.424kWh`, `16h47min43s`, `41.50RM`, comma-separated with no quotes seen. The owner confirmed the times are Kuala Lumpur local time. The unit is written in the energy cell. Day-first order is the agent's reading: only then do the two times, 16 h 48 min apart, agree with the Duration of 16 h 47 min 43 s. The row was not compared with the statistics screen, and the paste does not show line endings or a byte order mark. Anything beyond this one row is `unverified`: padding of the day and month for 1 to 9, whether seconds ever appear, a file with several chargers, and whether other exports differ.
- **ChargerSync price:** the app can hold one average price or three time-of-use periods, and its session cost is that price times the energy. `confirmed` from the ABB guides. The `Cost` column is therefore not a measured cost, and Phase A ignores it.
- **Existing app facts** (read from the code):
  - `expense` has `energy_wh` (charging only, 1 to 1,000,000), `amount_minor` and `currency` (MYR).
  - The advisory cost-drift check reads priced charging expenses (`priced_charges`).
  - `live_reading` stores `odometer_km`, `battery_percent`, `is_charging` and `is_plugged_in`, with a 12-month retention.
  - API request bodies are limited to 64 KiB (`app/middleware.py`, `api-contracts.md`).
  - The Energy tab (`/energy`) already shows battery level, plugged in, charging and a link to charging expenses (AC-107).
- **TNB tariff (`unverified`: third-party summary at energy.co.my, checked 2026-11-14; TNB's own tariff page fills its tables with JavaScript and could not be read):** a Peninsular bill has energy, capacity and network charges, a monthly fuel adjustment (AFA), an efficiency rebate that falls as monthly use rises, a retail charge and service tax above a threshold, and a bill-protection threshold. The AFA for December 2026 is RM0.0379/kWh (Energy Commission page, `confirmed`). From that summary's bill table, the extra bill per extra kWh was 45.7 sen between 300 and 400 kWh a month, 51.2 sen between 500 and 600, and 60.9 or 100.7 sen between 600 and 700 depending on the protection threshold. These are differences between table rows, not published rates.

## The flat-rate caveat

The cost of charging a car is the bill with it minus the bill without it. That depends on the household's total monthly kWh, so one sen-per-kWh rate can misstate the extra cost by up to about two times. The owner chose the flat rate knowing this (2026-12-16). The app therefore labels every cost "estimated at your rate" and never shows it as a bill. A bill-based model can be added later without changing the session table.

## Scope

- **Phase A (this proposal):** import ChargerSync CSV exports, list sessions, show monthly kWh, an estimated cost at a flat rate and kWh per 100 km at the wall. No change to the charger and no new service on the host.
- **Phase B (not proposed for approval now):** a receive-only OCPP 1.6J listener on the LAN for live sessions. It needs its own ADR first (see "Phase B, for later").
- **Out of scope, not to be done:** fetching from ChargerSync or the portal automatically (the login has a captcha and the app would need the owner's password), the unofficial ChargerSync cloud API, any command to the charger, any change to the charger's settings, and scraping or fetching TNB's pages.

## Phase A: what would be added (proposed)

**Import.** An online-only screen where the owner picks the CSV.

- The browser parses the file and shows a preview: new sessions, sessions already imported, and rejected rows with the reason. Nothing is saved until the owner confirms.
- The browser then sends the sessions in small JSON batches that stay under the 64 KiB body limit. The file itself is never uploaded.
- The header must match exactly the six columns above. Any other header is refused with a clear message. The importer never guesses a layout.
- Used columns: `Charger SN` (to check the file is the owner's charger), `Start Time`, `End Time`, `Energy`. `Duration` is read only to check the two times (AC-112) and is never stored or sent. `Cost` is ignored.
- A row is rejected when a time is missing or unreadable, when end is before start, when the energy is not a positive number within 1 to 1,000,000 Wh, or when the time from start to end differs from `Duration` by more than 60 seconds (owner decision 2026-12-17).
- Re-importing an overlapping file is safe. A session already held (same charger label and start time) is skipped. A row with the same label and start time but a different energy is reported as changed and skipped, and the stored value is kept.
- **Decided from one real row (2026-12-17):** the delimiter is a comma, times are `D/M/YYYY H:mm` in Kuala Lumpur local time (owner-confirmed), and energy is `<number>kWh` with up to 3 decimals (AC-111, AC-112). **Still unverified:** whether start time keeps the same precision in every export. Times have no seconds, so a session's identity is its start minute. Two sessions of one charger starting in the same minute are not expected (inference).

**Sessions table** (a new table, `charge_session`; fields proposed):

- `id` (uuid), `started_at` and `ended_at` (timestamptz, UTC), `energy_wh` (integer), `charger_label` (text, for example "Home"), `odometer_km_at_start` (integer, null when unknown), `created_at`.
- Unique on (`charger_label`, `started_at`).
- Not stored: the charger serial number, the ChargerSync `Cost` and `Duration`, any card or user name, any email.
- The browser reads the serial from the file, shows its last four characters for the owner to confirm, and the server receives only the label (owner decision 2). A second charger would need a second label.
- Sessions are **not** written into `expense`, so the flat-rate costs do not distort the advisory cost-drift check. An "Add as expense" action is left out of this phase.

**Odometer at the session.** At import time the server looks for a stored live reading with an odometer for the session (the rule is below) and stores that value on the session. It is stored because live readings are deleted after 12 months.

- **Decided (owner, 2026-12-16):** a reading taken during the session is used first, because the car is plugged in and not driven (inference). Otherwise the nearest reading within 2 hours of the start is used. If there is none, the field stays empty and the session cannot anchor an efficiency figure.
- **Open:** whether live readings are on for the host and keeping history. The code supports them; the host setting is not recorded in the repo.

**Views.** The Energy tab gains a "Home charging" entry, which leads to the sessions list, the import screen and the rate. These pages are not new tabs (the six tabs of AC-107 stay). They are online only, like Advisory.

## Cost model: flat rate (owner decision 2026-12-16)

- The owner sets one rate in sen per kWh with an effective-from date. The rate is stored as an integer in hundredths of a sen per kWh (above 0, at most RM 10.00 per kWh; bounds proposed). A new row is a new rate from its date; earlier sessions keep the rate that applied at their start date (Asia/Kuala_Lumpur).
- A session's estimated cost is `energy_wh × rate / 100,000` sen, in integers, rounded half up to a whole sen. Month totals add the rounded session costs.
- The app suggests no rate, fetches none and has no tariff table. There is no time-of-use rate in Phase A.
- With no rate in force, the cost shows "set a rate".
- Not built: the bill-based cost model, the dated tariff table, monthly bill entry, and any fetch of the AFA or TNB pages. The notes under "The flat-rate caveat" explain what it leaves out.

## Efficiency (km per kWh, proposed)

- Computed between consecutive months' first sessions. For a calendar month (Asia/Kuala_Lumpur), kWh per 100 km at the wall = the energy of the sessions from that month's first session up to, not including, the first session of the next later month that has one (contract Q5, decided 2026-12-16), divided by the odometer difference between those two sessions' anchors, times 100.
- Shown only when both anchors are known and the distance is at least 300 km (owner, 2026-12-16). The current, unfinished month shows "not enough odometer data".
- Labelled as wall-side energy for recorded charging only. Public charges the owner entered with `energy_wh` are listed as a coverage note for the same span, not added in. **Decided (owner, 2026-12-16):** the figure is still shown, with a warning on the month when such public charges exist. A charge entered without `energy_wh` is not counted, so the note can understate.
- It is not comparable to the car's own consumption figure, because it includes charging losses.
- Month-long spans are used because the battery charge at the start and end of a short span differs. The app does not estimate battery capacity or use the state of charge to correct, because no battery capacity is confirmed in the repo.

## CSV parser (owner decision 4)

A library is allowed. The browser needs quoted fields, embedded commas and line breaks, a byte order mark and CRLF handled, and a hand-written parser would risk edge cases. From npm metadata read on 2026-12-16 (`unverified` beyond that):

| Package | Version | Licence | Size unpacked | Dependencies |
|---|---|---|---|---|
| `papaparse` | 5.7.2 | MIT | 556 kB | none listed |
| `csv-parse` | 7.0.3 | MIT | 1.6 MB | not read |
| `d3-dsv` | 3.0.2 | ISC | 28 kB | `rw`, `commander`, `iconv-lite` |

Proposed: `papaparse`, pinned exactly like the other web dependencies. To confirm at build: the licence read from the installed package, the effect on the bundle, whether its types come from a separate package (a second dependency), and a clean `npm audit --audit-level=high`. The owner is told the exact name and version before it is added, and `docs/third-party/web.md` is updated in the same change.

## Contract and data model (drafted in `api-contracts.md` on 2026-12-16, approved by the owner the same day with open items)

- Two new tables and their migration: `charge_session` and a small rate-history table. A fresh encrypted export before the deploy, as for any migration.
- Endpoints (names proposed): a batch import that is idempotent, a list by month, a monthly summary, delete one and delete all, and get and set the rate. Bearer token, `snake_case`, client-generated UUIDs, the existing error shape and the 64 KiB limit apply, as in the existing contracts.
- Retention of sessions: kept until the owner deletes them, with a delete-all like the live history (proposed).

## Risks

- The CSV layout is controlled by the vendor and can change. Mitigation: exact header check and a clear refusal.
- A wrong unit, time zone or date order would import wrong numbers. Mitigation: the format was read from one real row, the owner confirmed the zone, and the date order agrees with that row's own Duration. The preview shows the first rows in local time and kWh for the owner to check against ChargerSync. The Duration check (owner decision 2026-12-17) rejects a damaged row and a session that crosses midnight read in the wrong date order. Residual risk: a month-first file whose sessions all start and end on the same day, on days 12 or below, would import silently with swapped dates. A day above 12 is rejected under the other order, so a file covering a whole month shows the problem at once.
- The export link asks for the owner's password. A look-alike link would be a phishing risk. Owner step: check the link's domain is the ABB ChargerSync one (under `chargedot.com`, `unverified` for the export email) before entering anything.
- Charging times show when the owner is at home. They are stored only in the owner's database, never sent to the model, and covered by delete.
- Wall-side energy is not battery energy, and partial coverage can mislead. Mitigation: labels and the coverage note.
- The flat-rate cost can differ a lot from the real extra bill (see "The flat-rate caveat"). Mitigation: it is labelled an estimate at the owner's rate.
- Efficiency depends on live readings being on and a reading existing near each session. Without them it shows "not enough odometer data".
- A new dependency (the CSV library) adds supply-chain surface. Mitigation: exact pin, licence read, audit, and the third-party entry.

## Phase B, for later (not proposed for approval now)

A receive-only OCPP 1.6J listener, only if monthly import is not enough. It would need, before any code, its own ADR and these conditions:

- TerraConfig access to set a custom server address over Bluetooth (an installer account or an ownership transfer, and the effect on the warranty unknown).
- The listener bound to the host's LAN address only, never `0.0.0.0`, with the charger's identity and the optional server password required, a DHCP reservation for the host, and no code path that sends a command. The owner declined `ufw` on 2026-10-30, so any LAN-reachable port is new exposure (`deploy-plan.md`).
- The charger has one backend, so ChargerSync's remote control would probably stop working (inference).
- A new dependency, listed in `docs/third-party/`.

## Common impact

- API: models, migration, schemas, repositories, service, router, tests; `api-contracts.md`; `architecture.md`; `requirements.md` (FR-13 and AC-109 to AC-124, approved); shared types regenerated and checked for drift.
- Web: import page, sessions and summary pages, the rate form, a link on the Energy tab, tests; the CSV library.
- Docs: `vehicle-integrations.md` (updated 2026-12-16: R5 and M44 to M51 record the owner's wallbox, the ABB documents and the ChargerSync export), `docs/third-party/web.md` (the library), the deploy guide (the owner's export steps).

## Owner steps for an export

1. In ChargerSync, open the dashboard, swipe left to Statistics, tap refresh, then Export, and choose CSV.
2. Open the emailed link, check its domain, log in, and download the CSV.
3. Keep the file out of the repository and out of shared folders. It contains the charger serial number and possibly card names.

## Open items before building

- Decided 2026-12-17 from one real row: delimiter, time format, time zone and energy unit (AC-111, AC-112). Still unverified: start-time precision in every export.
- Whether live readings are on and keeping history on the host (the odometer window is decided: 2 hours, readings during the session first).
- Decided 2026-12-16: the minimum distance (300 km) and the coverage rule (report with a warning).
- The first flat rate and its effective date. The owner enters them in the app, so this does not block the build.
- The exact CSV library and version, confirmed at build.
