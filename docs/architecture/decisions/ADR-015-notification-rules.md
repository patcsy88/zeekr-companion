# ADR-015: Notification rules (approved 2026-11-21, built through step 3, not released)

Status: **Drafted 2026-11-21. The owner approved the design answers in chat on 2026-11-21: own radius per rule with the home and office points from the Geofence tab, a cooldown default of 10 minutes, AND or OR per rule, up to 5 rules, the position used as a true or false result, the central locking label in a push, and the engine status read in memory. The owner approved the data model and the API contract on 2026-11-21 ("yes"). No code is written yet; each build step is approved before it starts.**

## Context

The owner wants to be told when a set of vehicle states holds, for example: Vehicle Status is Deep Sleep or Parked, and Engine Status is `engine-off`, then send the Central locking label (Locked or Unlocked). Rules must be configurable and send once when first observed. The rules are independent of the geofence alert and automatic Sentry (ADR-011), and the geofence's inside or outside test may be one of a rule's conditions.

The code tables are in `docs/architecture/vehicle-status-codes.md`. All labels there are `unverified`.

## Decisions proposed

1. **Independent of the geofence.** Rules never open an alert, never send Sentry and never write to the geofence tables. They run in their own loop, so they work when the geofence is off. They read the geofence's home and office points and stale limit, and nothing else of it.
2. **One shared reading.** Each check takes one read through `LiveVehicleService.card()`, the same provider, spacing, lock and login cap as the Vehicle card and the geofence. Rules add no Zeekr call. A rule cannot be quicker than the read interval (5 minutes or more).
3. **Conditions.** One to four conditions per rule, each field at most once:

   | Field            | Shape                       | Allowed values                                                      |
   | ---------------- | --------------------------- | ------------------------------------------------------------------- |
   | `vehicle_status` | `{field, codes}`            | `0`, `1`, `2`, `3`, `4`, `13`                                       |
   | `engine_status`  | `{field, codes}`            | `engine-off`, `engine-running`, `ready`, `charging`                 |
   | `gear`           | `{field, codes}`            | `0`, `1`, `2`, `3`                                                  |
   | `location`       | `{field, where, radius_km}` | `where` is `outside` or `inside`; radius above 0 and at most 100 km |

   Within one field, any ticked code matches. The screen shows labels, and the API stores codes.

4. **AND or OR (`match`).** A rule is either `all` (every condition) or `any` (at least one). The default is `all`. A rule cannot mix them. For a mix, use two rules.
5. **Unknown readings.** Each condition is true, false or unknown. A condition is unknown when the reading it needs is missing, when the whole reading is older than the stale limit, or when it is `location` and the position or the home point is missing.

   | `match` | Result                                                                           |
   | ------- | -------------------------------------------------------------------------------- |
   | `all`   | Any false: not matched. Otherwise any unknown: not evaluated. Otherwise matched. |
   | `any`   | Any true: matched. Otherwise any unknown: not evaluated. Otherwise not matched.  |

   Not evaluated means the stored state stays as it was and nothing is sent.

6. **Editing.** A change to `match` or `conditions` resets `last_matched` and `last_result` to null, so the edited rule can send once. A change to the name, `enabled` or the cooldown keeps them. `last_sent_at` is kept.
7. **Once when first observed.** A push is sent when the result goes from not true (or never evaluated) to matched. While it stays matched, nothing more is sent. When it turns not matched, `last_matched` becomes false, so a later match sends again. A new rule whose conditions already hold sends once.
8. **Cooldown.** `cooldown_minutes` is 0 to 1440, default 10, and 0 means none. A send less than that long after `last_sent_at` is held back, and `last_matched` is not set to true. If the conditions still hold at a later check after the cooldown, it sends then.
9. **Message.** The Central locking label only in v1, fixed text with no place, distance, reading age or rule name:

   | Central locking code | Text                           |
   | -------------------- | ------------------------------ |
   | `1`                  | "Central locking: Locked."     |
   | `0`                  | "Central locking: Unlocked."   |
   | No reading           | "Central locking: no reading." |

   The tap target is the Vehicle tab. Geofence pushes keep opening the Sentry tab.

10. **Memory only.** Vehicle status, engine status, gear, central locking, position and distance are read in memory, used for the check and dropped. Only `last_matched`, `last_result` and `last_sent_at` are stored. Nothing is logged or sent to the model.
11. **Rules only notify.** Nothing here sends a command to the car (ADR-008).
12. **Push not set up.** Rules can be saved. The screen says nothing will be sent. No send is attempted.

## Data model (approved 2026-11-21)

Table `notification_rules`, migration `0021`:

| Column                     | Type                     | Note                                                                                                                                                  |
| -------------------------- | ------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| `id`                       | UUID                     |                                                                                                                                                       |
| `name`                     | text, 1 to 60 characters | The owner's label. Never sent in a push.                                                                                                              |
| `enabled`                  | boolean                  |                                                                                                                                                       |
| `match`                    | `all` or `any`           | Default `all`.                                                                                                                                        |
| `conditions`               | JSON list, 1 to 4 items  | Checked on save against the fixed lists above.                                                                                                        |
| `cooldown_minutes`         | integer, 0 to 1440       | Default 10.                                                                                                                                           |
| `last_matched`             | boolean or null          | Only the last true or false result. Never a reading.                                                                                                  |
| `last_result`              | text or null             | One fixed phrase (see the API contract), chosen by a check constraint. Added on the owner's approval, 2026-11-21. Never a reading, position or place. |
| `last_sent_at`             | timestamp (UTC) or null  |                                                                                                                                                       |
| `created_at`, `updated_at` | timestamp (UTC)          |                                                                                                                                                       |

At most 5 rows. A fresh encrypted export is taken before deploying the migration.

## API contract (approved 2026-11-21)

Written in `docs/architecture/api-contracts.md`, section "Notification rules".

## Approvals this needs

- **ADR-009 amendment:** `engineStatus` is read in memory for rules (the mapping exists and is not yet called). The position is used for a true or false inside or outside result, as the geofence does, and dropped. The central locking value may be sent in a push, as the fixed text above. See the amendment dated 2026-11-21.
- **ADR-014 amendment:** rule pushes use the same sender and the same saved phones, with the Vehicle tab as the tap target.
- **New dependency or service:** none.

## Limits to accept

- **Delay:** readings are at least 5 minutes apart and push delivery delay is unknown. This cannot be instant.
- **Unverified labels:** Parked (Vehicle Status), Deep Sleep's label and all Engine Status values have not all been seen on the owner's car. A rule using them might never fire. The engine status spelling (hyphen or underscore) has not been seen either.
- **Stale readings:** a car that is asleep may keep serving its last snapshot, so a rule can fire on a reading that is older than the real state. The reading age check only limits this.
- **Lock freshness:** the lock value is as fresh as the last read.
- **Single-owner scale:** the check loop and the evaluation are tuned for one owner and five rules.

## Build steps (each approved before the next)

1. **Built 2026-11-21, not released.** Migration `0021`, model, repository, options and the four endpoints, and the evaluation function with tests. No loop yet.
2. **Built 2026-11-21, not released.** The loop, the shared read, the send and the cooldown, with a fake sender and tests. The check runs every `ZEEKR_LIVE_INTERVAL_MINUTES` (first check about 75 seconds after start), needs live readings and not the geofence, and uses the geofence stale limit. A send counts only if a phone accepted it; otherwise the rule stays unmarked and retries.
3. **Built 2026-11-28, not released.** The Setup, Notifications, Rules screen, the drop-down tick lists and tests. It sits under the alerts card, is online only (no offline queue), and shows `unverified` next to every option the server marks unverified. Tick lists are native `<details>` blocks, so no new dependency. The client allow-list gains `/notification-rules`, `/notification-rules/options` and `/notification-rules/{uuid}`.
4. Docs, deploy notes, and a fresh encrypted export before deploying.

## Not in scope

- Mixing AND and OR in one rule, and grouped conditions.
- Messages other than the Central locking label.
- Reading or sending door, trunk or window lock fields.
- Sending a command to the car.

## Amendment (APPROVED by the owner, 2026-12-04; built, not released): more conditions and a message choice

The owner asked for more selectable conditions: central locking first, then battery, tyre pressure and the 12 V battery. The owner approved the design, the data model and the API contract in chat on 2026-12-04, and chose each message answer below.

1. **Central locking condition.** `{"field": "central_locking", "codes": ["1"]}`, codes `"1"` (Locked) and `"0"` (Unlocked). Both are `confirmed` on the owner's car (2026-11-15), so the screen shows no `unverified` mark. No reading is unknown, so nothing is sent. The push text for the default message is unchanged.
2. **Number conditions.** `{"field": "battery_percent" | "tyre_pressure" | "battery_12v", "op": "below" | "above", "value": n}`. The comparison is strict, so "below 20" does not match 20.

   | Field             | Reads                                         | Value                   | Match                            |
   | ----------------- | --------------------------------------------- | ----------------------- | -------------------------------- |
   | `battery_percent` | `electricVehicleStatus.chargeLevel`           | whole number, 0 to 100  | the reading is below or above it |
   | `tyre_pressure`   | the four tyre pressures, in kPa               | whole number, 50 to 500 | any tyre is below or above it    |
   | `battery_12v`     | `maintenanceStatus.mainBatteryStatus.voltage` | steps of 0.1, 6 to 20 V | the reading is below or above it |

   A missing reading is unknown. The tyre condition is unknown unless all four tyres are read. All three were `unverified` when built and are now `confirmed` (see amendment 3). The ranges are the ones the mapper already keeps (`app/live_limits.py`). Same rules as before: 1 to 4 conditions, each field once, AND or OR, up to 5 rules.

3. **Message choice.** A rule has a `message`: `central_locking` (the default, the fixed Central locking text) or `rule_name` (the rule's own name). Existing rules get `central_locking`, so their pushes do not change. This replaces the "Central locking label only" line in decision 9 and the matching "Not in scope" line.
4. **Privacy.** Under `rule_name` the name the owner typed goes to the saved phones through the phone maker's push service. It must not hold a place or a plate. The screen says so beside the choice. The name is never sent under `central_locking`.
5. **Data.** Migration `0022` adds `notification_rules.message` (text, not null, default `central_locking`, check constraint on the two values). The conditions are JSON, so they need no column. Only the owner's choices are stored: a limit such as `below 20`, never a reading. Take a fresh encrypted export before deploying.
6. **Memory only, unchanged.** Battery, tyre pressure, 12 V and the lock state are read from the same read, used for the check and dropped. No new Zeekr call, setting or dependency.
7. **Repeat pushes near a limit (owner: leave it).** A reading that hovers around a limit re-sends after each dip, held back only by the cooldown (default 10 minutes). No extra logic was added.
8. **Limits.** None of this is tried on a real car or phone. Readings are at least 5 minutes apart. The number labels were `unverified` at build time; see amendment 3.

## Amendment 2 (APPROVED by the owner, 2026-12-04; built, not released): the matched readings as the text

The owner asked for a push that says what matched, for example "Tyre pressure 190 kPa Left rear (below 200 kPa)". The owner approved the draft, the data model, the API change and the privacy change in chat on 2026-12-04, and approved the readings showing on the lock screen.

1. **Message value.** `message` gains a third value, `matched_values` (label "The matched readings"). The default stays `central_locking`.
2. **Text.** One line for each matched condition, in the rule's order, only for central locking, battery, tyre pressure and 12 V. An OR rule shows only the lines that matched.

   | Condition         | Line                                                                                                     |
   | ----------------- | -------------------------------------------------------------------------------------------------------- |
   | `battery_percent` | `Battery 18% (below 20%)`, the reading to a whole number                                                 |
   | `tyre_pressure`   | `Tyre pressure 190 kPa Right rear (below 200 kPa)`: the lowest tyre for "below", the highest for "above" |
   | `battery_12v`     | `12 V battery 11.8 V (below 12.0 V)`, to one decimal                                                     |
   | `central_locking` | `Central locking: Locked` or `Central locking: Unlocked`                                                 |

3. **Tyre names.** `Right front`, `Left front`, `Right rear`, `Left rear`. The car is right-hand drive, so the card's Driver side is the right. The owner chose this mapping. The tyre names were `unverified` at build time; see amendment 3.
4. **Never in the text:** location, distance, vehicle status, engine status and gear. Those labels are unverified and a place must never be sent.
5. **Refused.** A rule with this message needs at least one central locking, battery, tyre pressure or 12 V condition. Otherwise the API answers `400`, and the screen says so before it sends.
6. **Privacy.** For the first time car readings leave the host. They go to the saved phones through the phone maker's push service and can show on the lock screen. They are built in memory for the send, then dropped. They are never stored, logged or returned. The screen warns beside the choice.
7. **Data.** Migration `0023` widens the `message` check to three values. Only the choice is stored. Downgrade sets those rules back to `central_locking`. Take a fresh encrypted export before deploying.
8. **Limits.** Not tried on a real car or phone when built (see amendment 3). Readings are at least 5 minutes apart and can be older when the phone shows the push.

## Amendment 3 (owner confirmed on the car, 2026-12-05): the new labels are verified

The owner deployed `v0.9.39`, then reported in chat on 2026-12-05 that the Rules card on the iPhone, a rule push on the car and phone, and the Vehicle card's live readings all worked. The owner confirmed these against the car:

| Item                                                     | Confirmed                        |
| -------------------------------------------------------- | -------------------------------- |
| Battery %                                                | Matched the car                  |
| Tyre pressure (kPa)                                      | Matched the car                  |
| Tyre names (Right and Left, front and rear, RHD mapping) | The push named the correct wheel |
| 12 V battery                                             | Matched the car                  |

The screen no longer shows "Not yet confirmed on this car" beside these three number fields. The status, engine and gear labels, and the location labels, stay `unverified`. These are owner reports, not seen by the agent. Not checked: the push delay and a push for a rule that matches on several conditions.
