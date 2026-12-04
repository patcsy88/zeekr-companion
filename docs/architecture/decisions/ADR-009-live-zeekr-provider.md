# ADR-009: Live Zeekr telemetry provider (read-only)

- Status: **Accepted by the owner on 2026-10-30 as the design (gate 1 only), with the Zeekr Malaysia enquiry still unsent.** Nothing in this ADR is built, installed or run. No dependency is added, no Zeekr login is made, no key is extracted. Acceptance does not approve gates 2 to 7: each still needs the owner's explicit approval when the time comes.
- Date: 2026-10-30
- Related: ADR-008 (decisions 1, 3 and 4), `docs/research/vehicle-integrations.md` (R1, M29, M30, M42), `docs/operations/zeekr-malaysia-enquiry.md`, AGENTS.md principles 5 to 8 and the approval gates.

## Context

The owner wants the app to read vehicle data through the Zeekr API (`zeekrlife.com` gateways) instead of typing it in. ADR-008 decision 3 left the live provider for a separate ADR after the account, terms and warranty questions are answered.

What is known (research M42, read from source on 2026-10-29, nothing run):

- No official or documented data interface for Malaysian owners has been found (R1, M29). This is absence of evidence, not proof that none exists.
- The only route found is the unofficial `zeekr_ev_api` client (MIT licence, single maintainer). It presents itself as the Zeekr Android app. It needs the owner's Zeekr username and password plus six values extracted from the phone app: an HMAC access key, an HMAC secret key, a password public key, a production signing secret (`prod_secret`), a VIN key and an IV (corrected 2026-10-30; this ADR first said five). Extracting them is left to the user.
- Its read calls cover the vehicle list, latest status, VTM status, charging status, remote-control state, charge limit, charge plan, travel plan, trip history and GPS trackpoints. The status calls return raw JSON, so field names are **unverified**.
- Its write calls (`do_remote_control`, `set_charge_plan`, `set_travel_plan`) are not restricted by the library.
- Each call logs the phone app out unless a second account has the car shared to it. `export_session()` returns the password in plain text. It defaults to the SEA region and country `AU`; whether a Malaysian account resolves correctly is **unknown**.
- Upstream is undocumented and can break without notice.

Unanswered, and not answerable from this repo: whether Zeekr's terms forbid this access, whether it can suspend the account, and whether it affects the vehicle or battery warranty. The enquiry to Zeekr Malaysia is drafted but **the owner has decided not to send it for now**, so these stay open.

## Proposal

If the owner decides to go ahead, knowingly accepting the open risks above, the provider is built like this.

1. **It sits behind the existing port.** `VehicleTelemetryProvider` in `app/adapters/telemetry.py` has one method today, `read_odometer`. A live provider adds more `read_*` methods that return a `Reading` with `source` and `observed_at`. The existing test that fails when a non-`read_*` method is added stays.
2. **The library is never exposed.** A wrapper holds the client and calls only a short allow-list of `get_*` methods. It has no attribute that reaches `do_remote_control`, `set_charge_plan`, `set_travel_plan` or `export_session`. A test fails if the wrapper exposes any of them, and another proves a write method on the client is never called.
3. **A second Zeekr account.** The car is shared to a second account and the app logs in as that account only. The owner's main account and phone app are never used by the app (owner answer 2026-10-30). Whether the share gives the second account the read calls needed is **unverified**.
4. **Credentials live only on the host.** The account login and the six extracted values go only in the host `infra/.env`, as secrets. They are never in the repo, logs, Sentry events, model prompts, or chat. Nobody but the owner extracts the values or logs in. An agent does not do either.
5. **Off by default.** A setting switches the provider on. With it off, or when Zeekr is unreachable, every feature works from manual records as today (ADR-008 decision 2).
6. **Minimum data kept.**
   - GPS coordinates are dropped on arrival and never stored, logged or sent anywhere.
   - From the vehicle record, `vin`, `plateNo` and `nickName` are dropped on arrival and never stored, logged or sent anywhere (owner approved 2026-10-31). The provider keeps an allow-list of fields, so any other field in that record is dropped too until the owner has seen it and approved it.
   - Trip history is reduced to odometer, distance and energy.
   - Raw responses are not stored. The first readings are mapped field by field after the owner has seen the real field names.
   - Nothing from the live provider reaches the model except the derived values already approved in ADR-008.
7. **Gentle on the upstream API.** Polling is infrequent and fixed (the interval is set at build time and proposed at no more than a few times an hour), with back-off after any error and a stop after repeated failures. One broken login attempt must not retry in a loop, since repeated failures could lock the account.
8. **Failures are visible, not silent.** The app shows "live data unavailable" and the age of the last reading. A stale reading is never shown as current.
9. **Pinned and audited.** If approved, the client is pinned exactly, covered by `pip-audit` and the licence check, and read again at the pinned version before use. It is a single-maintainer package that impersonates an app, so it gets a dependency review of its own.
10. **Scrubbing.** Sentry events already drop messages and request data. A test with fake credentials proves they cannot reach an event or a log line from this provider.

## Risks the owner accepts by approving this

- Zeekr may treat the access as a terms breach and suspend the second account, or the main one if linked.
- It might affect the warranty. This is unknown.
- It can stop working at any time.
- A second account and shared access add one more place where the car's data lives.
- The extracted keys are credentials for impersonating the app. If they leak, someone else could do the same.
- The library can send commands. The wrapper blocks them in this code, but the library underneath still can.

## Gates (each needs the owner's explicit approval)

1. Accept or reject this ADR, knowing the enquiry is unsent. **Done: accepted 2026-10-30.** The owner was pointed to the "Risks the owner accepts" section before answering.
2. Add the client as a dependency (new external dependency). **Done: approved by the owner 2026-10-30.** `zeekr-ev-api==0.1.15` is pinned in `services/api/pyproject.toml` and installed from a wheel into the local venv only (`pycryptodome` 3.24.1 came with it; `requests` was already present). Nothing imports it, nothing was run from it and no login was made. `pip-audit` reports no known vulnerabilities, and `ruff` and `mypy` pass. The wheel's own SHA-256 was not compared (the earlier check was of the sdist), its licence field is empty (the sdist's `LICENSE` file is MIT), and the full backend tests were not re-run because no code uses the package. It is **not deployed**: the host image has not been rebuilt.
3. Create the second Zeekr account and share the car to it. **Done: reported by the owner 2026-10-30; not checked by an agent.** Still unverified: whether the share gives the second account the read calls needed, and whether it shows the car in the vehicle list (see the issue #2 report above).
4. Extract the six values from the phone app. The owner does this. The method is not described here, because the README leaves it to the user and nothing has been checked.
5. Put credentials in the host `.env`.
6. Make the first live login. The owner runs it, with the output reviewed for field names before any mapping is written.
7. Deploy.

## Gate 2 review: `zeekr-ev-api` 0.1.15 (read by the agent on 2026-10-30; nothing installed, run or logged in)

Source: the PyPI sdist for 0.1.15 (uploaded 2026-09-01), downloaded to a scratch folder outside the repo. Its SHA-256 (`87be36a9...2311`) equals the digest PyPI lists. The repo was not changed by the download.

- **Size and shape.** 1,618 lines of Python in 7 files (`client.py` 957, `zeekr_app_sig.py` 249, `network.py` 167, `zeekr_hmac.py` 121, `const.py` 110). Small enough to read in full before pinning. What was actually read: `const.py` in full; `client.py` as a method list plus the constructor, `export_session`, `do_remote_control` and the region lookup; `network.py` only through a search of its log calls. The login flow, the signing and HMAC modules and the rest of `client.py` were **not** read, so the findings below are a partial review, not a full audit.
- **Dependencies.** `pycryptodome` (3.23.0 or newer, below 4) and `requests` (2.32.5 or newer, below 3). No other packages. PyPI lists no known vulnerabilities for the package (this does not prove it is safe). `pip-audit` and the licence check have not been run on it, because it is not a dependency yet.
- **Licence.** MIT (`LICENSE` read; the PyPI licence field is empty).
- **Hosts it contacts.** Only `zeekrlife.com` gateways (SEA) and `zeekr.eu` (EU), plus region login servers on `zeekrlife.com`. A search found no other URLs, and none of `eval`, `exec`, `subprocess`, `os.system`, `pickle`, `socket` or analytics code.
- **Read methods (names as defined):** `get_vehicle_list`, `get_status`, `get_vtm_status`, `get_charging_status`, `get_remote_control_state`, `get_charging_limit`, `get_charge_plan`, `get_travel_plan`, `get_journey_log`, `get_trip_trackpoints`. Longer `get_vehicle_*` names also exist; whether they are aliases was not checked.
- **Write methods:** `do_remote_control` (any command, service id and setting the caller supplies; service id `RCS` goes to the charge-control endpoint), `set_charge_plan`, `set_travel_plan`. This matches the earlier research (M42). The wrapper in decision 2 must not expose them.
- **Other sensitive methods:** `export_session` returns the username, the plain-text password and the tokens. `load_session` takes the same.
- **Region.** It defaults to country `AU` and the SEA hosts. It looks the country up in an EU region list and uses EU hosts if found. How a Malaysian account resolves was not traced and stays **unknown**.
- **Impersonation.** It sends hard-coded app identifiers: a client id, app version `1.4.1`, an Android user agent and an emulator device name (`const.py`). Open issue #45 (opened by the maintainer on 2026-09-23, "Update DEFAULT/LOGGED_IN headers") suggests these go stale. Only the issue titles were read, not the bodies.
- **Logging.** At debug level it logs full request URLs, headers, signed request bodies and response text; at error level it logs the start of a response body. These can hold the login body and, for trip calls, GPS. The wrapper must pass its own logger and keep it at warning or above, and a test must prove no credential or response text reaches a log line.
- **Retries and timeouts.** Default timeout is 10 seconds to connect and 30 to read. It retries connection errors and 429/5xx responses twice with back-off, and only retries a bad status on GET/HEAD, so a command POST is not re-sent. Our own back-off (decision 7) still applies on top.
- **Open issues (titles only):** #44 "Charging action intermittently stops responding until phone app usage"; #40 send destination; #37 charging status; #2 whether the China region can be used. None names Malaysia.
- **Maintainer risk.** One maintainer, 15 releases since December 2025, so the upstream API changes often and a pinned version may stop working without notice.

### Second pass (2026-10-30): login flow, request signing and issue bodies

Read this pass: `login` and its helpers in `client.py` (lines 189 to 420), all of `network.py`, all of `zeekr_hmac.py`, and the bodies and comments of issues #45, #44, #37 and #2. **Not read:** `zeekr_app_sig.py` (only searched for imports and network calls), the read methods' parsing code (`get_status` and the others), and the region lookup in full. This is still not a full audit.

- **Login is a chain of about eight requests**, all to `zeekrlife.com` hosts: region URL lookup, user check, password login, user info, protocol, inbox, TSP code, language, then a bearer login. Each login therefore touches the account many times, which supports the single-attempt rule in Proposal 7.
- **The account name is sent as an `email` field.** The second account must be an email-based Zeekr account. A Malaysian account that logs in by phone number is untested.
- **The password is RSA-encrypted with the extracted public key before sending.** It is held in plain text on the client object.
- **Failures put server responses into exception text**, for example `Login failed: {login_data}` and `Bearer login failed: {block}`. The password is not in these, but tokens may be in a success-shaped response. Our wrapper must catch every exception from the client and re-raise a fixed message with no response text.
- **Automatic re-login.** When a token expires, `network.py` logs in again by itself under a lock. Whether it repeats on repeated failure was not traced. Our own back-off and stop-after-failures rule must wrap every call, not just the first login.
- **Fixed device identity.** The bearer login sends an Android emulator device id and model. To Zeekr this looks like an emulator, not a phone.
- **Signing.** Requests are signed with HMAC-SHA256 using the two extracted keys. `zeekr_hmac.py` only signs and does no network calls.
- **Issue #45** is the maintainer noting the hard-coded headers need a new capture from the app, so they may be stale now.
- **Issue #44:** a user reports that the vehicle enters "deep sleep" and does not answer commands until the phone app wakes it. That was about a command, not a read, but a sleeping car may return old or empty status. For us this is a reason to show the age of every reading (Proposal 8), and it is not yet tested.
- **Issue #37:** the charging status is a bare number that the maintainer has not mapped to meanings, and the library no longer logs it. We would have to work out the meanings from real output.
- **Issue #2 (most relevant):** a user reports that the current Zeekr app API has changed. The old vehicle list call still logs in but returns an empty list, even for the main account. The maintainer replied that he cannot test or develop against this and asked for a pull request. That user was on the iOS app stack; which region and app version is unknown. If this applies to Malaysia, the library would log in and read nothing.
- **Third-party key extractor.** A commenter links a separate project that claims to extract the values. Reviewed in the section below.

Conclusion for gate 2: nothing found in the code disqualifies it as a dependency. The risks are that it impersonates the Zeekr app, a Malaysian account is untested, and there is a credible report that the vehicle list now comes back empty on the current app. Gate 2 is **not yet approved** by the owner. Adding the dependency would not show whether any of this works for a Malaysian car, because only a login by the owner would.

## Gate 4 review: third-party key extractor (read by the agent on 2026-10-30; nothing run)

Project: `zeekr_key_extractor` (MIT), read at commit `4fff1aa3`, downloaded to a scratch folder outside the repo. Nothing was installed or run, and no APK was pulled.

**Correction.** The library needs **six** values, not five: the extractor and the library's constructor both include a production signing secret (`prod_secret`). Earlier text in this ADR and in research M42 said five.

What was read: the README in full, `frida/zeekr_runtime_keys_3x.js` in full (95 lines), and `zeekr_extract_secrets.py` in full (869 lines, read in a second pass the same day). The tests folder and the two linked third-party pages were not read.

**Result of reading the Python script in full.**
- It makes **no network calls and starts no other programs**. Its only imports are `argparse`, `json`, `os`, `re`, `struct`, `sys`, `tempfile`, `zipfile`, `pathlib`, plus `capstone` and `pyelftools`.
- It opens the two APK files you give it for reading. It unzips only `.dex` files and ARM64 `.so` files into a temporary folder that is removed afterwards, and searches them with patterns.
- It prints every value it finds to the terminal in full, and writes them in plain text to `zeekr_secrets.json` **in the same folder as the base APK**. That is the only file it writes.
- The host names it matches are Zeekr gateway names held in the app. The `SEA` region matches a Singapore-hosted gateway and `EM` matches an emerging-markets gateway. Which one a Malaysian account uses is unknown.
- It may print several `prod_secret` candidates and says to try each if the first fails. Trying them means repeated logins, which conflicts with the one-attempt rule in Proposal 7. Each candidate would need the owner's go-ahead.
- Nothing in the script touches the phone or the Zeekr servers. The risk is in the inputs (pulling the APK) and the plain-text output, not in hidden behaviour.
- This is a read by an agent, not a security audit. Dependencies `capstone` and `pyelftools` were not reviewed.

- **What it does.** A Python script reads two APK files you pull from an Android phone with `adb`, and recovers the HMAC keys, the password public key and (on older builds) the other secrets from the app's code and its native library. A Frida script reads the other three values from the running app.
- **Network and code execution.** The Python script's imports are `argparse`, `json`, `os`, `re`, `struct`, `sys`, `tempfile`, `zipfile` and `pathlib`, plus `capstone` and `pyelftools` per `requirements.txt`. The search found no network, `subprocess`, `eval` or `exec` calls. This is a search, not a read of the logic.
- **Output.** It prints the values and writes them in plain text to `zeekr_secrets.json` next to the APK. That file must never enter this repo, a backup or chat.
- **The Frida part is invasive.** It needs a rooted phone or an emulator, matching Frida versions, and the Zeekr app running and logged in. It hooks the live app. The script only prints three values to the console; I saw no network code in it.
- **Which route applies is unknown.** The README says the static route works on some app versions and not others, and that the newest EU build needs the Frida route for three values. Which app package and version a Malaysian phone has is **not known**; the README names `com.zeekr.global` for Singapore, Australia and SEA. The region flag (`SEA` or `EM`) that matches a Malaysian account is also unknown.
- **Terms and risk.** The README says reverse engineering may be restricted in the owner's jurisdiction. Decompiling the app may breach Zeekr's terms, and this is part of the open terms question.
- **The README's own example** sets the username as an email and calls `login()`, the same as the library.
- **Two more third-party links** appear (a Home Assistant walkthrough). They were not opened.

**Gate 4 run (owner, 2026-10-30, reported).** The owner ran the extractor on the Mac against `com.zeekr.global` **v1.5.5** (build 10552) from a third-party APK mirror, region flag `EM`. All six values were found. Seven `prod_secret` candidates were printed. The values are not recorded here. Not established: whether the mirror file is genuine (no known-good certificate was found to compare), whether the v1.5.5 values match the app version on the owner's iPhone, which region fits a Malaysian account, and which of the seven `prod_secret` candidates is right, if any. Only a login can show that. Each candidate tried is a login attempt and needs the owner's go-ahead (Proposal 7). The owner pasted the extractor output into the agent chat, so the values appear in that session's transcript; the README describes them as app-global constants, not account secrets. The working folder is under the owner's Desktop, which may sync to iCloud (unconfirmed).

Gate 4 is **partly done: values extracted, not yet shown to work.** If the owner chooses to run this, the safest shape is: run it on the Mac, never on the host; keep the APKs and `zeekr_secrets.json` outside the repo; and delete both after the values are in the host `.env`.

## Gate 6 helper: `app/cli/zeekr_login_check.py` (written 2026-10-30; not run)

A one-off command for the owner, not part of the running app and not wired into `docker-compose.yml` or `infra/.env.example`.

- **One attempt.** It refuses to run unless `ZEEKR_LOGIN_CHECK_CONFIRM=one-attempt` is set, makes a single `login()` with `max_retries=0`, and does not retry on failure.
- **Calls only** `login`, `get_vehicle_list` and, with `--status`, one `get_status` on the first vehicle. A test fails if the file names a write method, `export_session` or `load_session`.
- **Prints names and types only**, for example `$.soc: float`. No value, VIN or token. On failure it prints only the exception class, because the library puts server responses into exception text. The library's logger is silenced.
- **Settings are read from environment variables only**, never from a file. Proposed names (not found elsewhere in the repo, taken from the library's constructor arguments): `ZEEKR_USERNAME`, `ZEEKR_PASSWORD`, `ZEEKR_COUNTRY_CODE`, `ZEEKR_HMAC_ACCESS_KEY`, `ZEEKR_HMAC_SECRET_KEY`, `ZEEKR_PASSWORD_PUBLIC_KEY`, `ZEEKR_PROD_SECRET`, `ZEEKR_VIN_KEY`, `ZEEKR_VIN_IV`.
- **Tested with a fake client** and canary values (`tests/test_zeekr_login_check.py`, 10 tests). No Zeekr call has been made.
- **Owner decisions for the first attempt (2026-10-30):** use `prod_secret` candidate 1 (the extractor's primary), country code `MY`, and the owner accepts that a failed attempt may count against the second account. The owner runs it from the Mac, with the values read from the extractor's JSON into the shell at run time. One attempt per go-ahead; a further candidate or country code needs a new go-ahead. This is not gate 5: nothing goes in the host `.env`.
- **Attempt 1 result (owner, 2026-10-30, reported): `Login failed: AuthException`.** One attempt, `prod_secret` candidate 1, country `MY`, v1.5.5 values. The helper hides the message, so the failing stage is not known. From the library source read earlier: the region lookup raises the base `ZeekrException`, not `AuthException`, so the failure was probably after that lookup (user check, password login or bearer login), but this is an inference, not an observation. No retry was made. Next attempts need a new go-ahead, and the helper should first report the failing stage (function name only) so an attempt is not wasted.
- **Stage reporting added (2026-10-30).** A failure now prints the exception class plus the innermost library function and line (for example `AuthException in _bearer_login (line 410)`), taken from the traceback. No message text is printed. Tests with a canary cover this. Fake-client tests only; no Zeekr call was made. The stage is read from the traceback frames, so it names where the library raised, which is not always the step that caused it.
- **Attempt 2 result (owner, 2026-10-30, reported): `AuthException in _bearer_login (line 412)`.** Same inputs as attempt 1. Line 412 in `client.py` 0.1.15 is `raise AuthException(f"Bearer login failed: ...")`, raised when the bearer login response has `success` false. In the library, the region lookup, `_check_user`, `_do_login_request` and `_get_tsp_code` each raise if their response is not a success, so by inference they passed: country `MY` resolved to a region, the HMAC keys were accepted, the account exists and the password and public key were accepted. That is an inference from the source order, not something the server confirmed. The bearer login is the only step signed with `prod_secret`, and the extractor README describes a wrong `prod_secret` as failing exactly here (`079025 Signature authentication failed`). It could also be the stale app identity (issue #45) or a server rule against the emulator device identity. The server's message was not seen. Six other `prod_secret` candidates remain untried; each costs a full login chain on the second account. No retry was made.
- **`--show-code` added (2026-10-30, owner chose option 2 after attempt 2).** With the flag, a failed login also prints `Server hint:` with (a) up to three numbers that follow a key named like `code`, `errCode`, `errorCode`, `resultCode` or `status` in the exception text, and (b) any phrase from a fixed list of four (`Signature authentication failed`, `Decrypt X-VIN failed`, `Invalid access key`, `Token expired`) that the text contains. The phrase printed is ours, never copied from the text. Without the flag nothing changes. Canary tests cover tokens, unknown text and digits inside a token (21 tests pass). The key names and the list come from the extractor README's debugging table, not from a captured response, so a real reply in another shape would print "no known code or message found". No Zeekr call was made by the agent.
- **Attempt 3 result (owner, 2026-10-31, reported, run with `--show-code`):** `AuthException in _bearer_login (line 412)` with `Server hint: code 079025 | message matches: Signature authentication failed`. Same inputs as attempts 1 and 2 (`prod_secret` candidate 1, country `MY`, v1.5.5 values). The extractor README gives `079025 "Signature authentication failed"` at `_bearer_login` as the symptom of a wrong `prod_secret`. That fits, but the server did not say which input was wrong, so a signature built from the wrong app identity or headers is not ruled out. By inference from the library's step order, the region lookup, account check, password login and TSP code passed. Three attempts have now been made on the second account. No further attempt was made. Untried: six other `prod_secret` candidates (each a full login chain), and a runtime extraction of the secrets from the app version the owner's account uses, which needs a rooted Android device or an emulator and a logged-in app (not done, and not assessed for this account).
- **Owner decision after attempt 3 (2026-10-31):** up to six more attempts, one per remaining `prod_secret` candidate (2 to 7), country `MY`, same other inputs, run by the owner. The agent advised a smaller cap (two) because each attempt is a full login chain on the second account; the owner chose six and had already accepted that failed attempts may count against the account. Stop rules, **accepted by the owner 2026-10-31**: stop at the first success; stop at the first failure that is not code `079025`; wait a few minutes between attempts. Beyond these six, nothing is approved.
- **Attempt with `prod_secret` candidate 3 (owner, 2026-10-31, reported as "N=3 worked"):** the owner reports the login worked with candidate 3 (country `MY`, other inputs as before). The result lines were not pasted yet, so what the helper printed (field names and types) is not recorded. The result of the candidate 2 attempt was not reported to the agent. Per the accepted stop rules the run stops at the first success, so candidates 4 to 7 are not to be tried. The working candidate is identified by its position in the owner's private `zeekr_secrets.json`, not by value. It is not established that the same value is stable across app versions or that it matches the owner's iPhone app. No `--status` read has been made; it needs a separate go-ahead.
- **Login output (owner, 2026-10-31, reported):** `Login worked.` then `Vehicles visible to this account: 0`. The helper printed its empty-list note pointing at library issue #2. So login works with candidate 3 and country `MY`, but `get_vehicle_list` returns no vehicles for the second account. Possible causes, none established: the car share to the second account (gate 3, owner-reported and never checked from the account's side) is not active or was not accepted; the share is not returned by this endpoint; or the endpoint no longer returns vehicles on the current app (issue #2, which the maintainer cannot test). `--status` was not run: it needs a vehicle and has no go-ahead. The live provider has no data source until this is resolved.
- **Login output, second run (owner, 2026-10-31, reported):** `Login worked.` then `Vehicles visible to this account: 1`. The vehicle record has 21 fields (names and types only, no values were shared): `appInnerCode`, `appModelCode`, `appYearCode`, `bleProt`, `displayOSVersion`, `engineType`, `marketCode`, `nickName`, `plateNo`, `source`, `tboxPlatform`, `temId`, `vehicleDirection`, `vin` (all str); `createTime`, `defaultVehicleSetTime`, `userVehId` (int); `defaultVehicle`, `isOwner` (bool); `proprietaryPlatform` (null). This contradicts the earlier run that showed 0 vehicles. The cause of the change was not reported: it is not known whether the share was accepted in between or whether the endpoint is inconsistent, so issue #2 is not ruled out for later calls. Three of these fields are personal identifiers (`vin`, `plateNo`, `nickName`); the provider must drop them and never log or store them. The values of `isOwner` and `marketCode` were not printed, so it is not known whether the share shows as non-owner. `--status` was not run and has no go-ahead.
- **`--status` read (owner, 2026-10-31, reported; one run, names and types only):** login worked, 1 vehicle, and one `get_status` returned a large nested object. The owner pasted it; the last 8 lines were cut off in what reached the agent, so the tail is unseen. No values were shared. Top-level groups seen: `additionalVehicleStatus` (with `climateStatus`, `drivingBehaviourStatus`, `drivingSafetyStatus`, `electricVehicleStatus`, `maintenanceStatus`, `pollutionStatus`, `runningStatus`) and `basicVehicleStatus`. Many fields are `null` (NoneType), so a field existing is not evidence that the car reports it. Most numbers come back as strings (`stateOfCharge`, `chargeLevel`, `distanceToEmpty`, `interiorTemp` and similar), so the mapping must parse them and treat parse failure as "no reading". Fields that look useful for this app (names only; **unverified**, meaning and units not yet checked against the car): `maintenanceStatus.odometer` (int), `daysToService` (int), `distanceToService` (int), `serviceWarningStatus`, `mainBatteryStatus.stateOfHealth`, tyre pressure and temperature groups, `electricVehicleStatus.stateOfCharge`, `chargeSts`, `isCharging`, `isPluggedIn`, `timeToFullyCharged`, `distanceToEmptyOnBatteryOnly`, and `basicVehicleStatus.distanceToEmpty`. **Location:** `basicVehicleStatus.position` exists with `altitude`, `latitude`, `direction` and `carLocatorStatUploadEn` visible (the longitude and anything after it were in the cut-off lines); all of it is dropped on arrival under decision 6. **Security state:** `drivingSafetyStatus` holds lock, door, trunk and `privateLockStatus` fields. These say whether the car is locked or open, so they are not stored, not logged and not sent to the model; the allow-list excludes them unless the owner approves a specific field. The `--status` read was a single call; no polling pattern, rate or freshness (`updateTime`) has been observed, so the back-off design is still untested against the live service.
- **`--values` added (2026-10-31, for the value check the owner chose as the next step).** With `--values` (which implies `--status`), the helper prints `path = value` for 24 fixed paths instead of the field tree: odometer, service days and distance, service warning status, battery state of health, the four tyre status and temperature fields, state of charge, charge level and status, charging and plugged-in flags, time to full, electric range, `distanceToEmpty`, exterior and interior temperature, and the climate `updateTime`. Strings are cut to 24 characters, nested values are never printed, and a missing or null field says so. The list has no position, lock, door, trunk, VIN, plate or nickname path, and a test fails if one is added. Values are for the owner's screen only and must not be pasted into the repo. Fake-client tests with canary values cover it (25 tests pass); no Zeekr call was made by the agent. The tyre values are printed raw, so their units are unknown until compared with the car.
- **`--values` run (owner, 2026-10-31, reported; readings deliberately not copied into the repo).** Login, vehicle list and one status read worked. Observations from the output, **unverified** until the owner compares them with the car:
  - **Fresh:** the climate `updateTime` is epoch milliseconds and converted to about ten minutes before the check, so the reading was not stale.
  - **Empty or zero where a value is expected:** `electricVehicleStatus.stateOfCharge` is an empty string, `mainBatteryStatus.stateOfHealth` is `'0'`, `basicVehicleStatus.distanceToEmpty` is `'0'`, `climateStatus.exteriorTemp` is an empty string and `serviceWarningStatus` is an empty string. The mapping must treat empty strings as "no reading", and `0` for health and for `distanceToEmpty` as "not reported" rather than a real zero, until checked.
  - **Battery level source:** `electricVehicleStatus.chargeLevel` (string, one decimal) carries a plausible percentage while `stateOfCharge` is empty, so `chargeLevel` is the candidate for battery percent. Range is carried by `distanceToEmptyOnBatteryOnly`, not `distanceToEmpty`.
  - **Charging:** `isCharging` and `isPluggedIn` were false; `chargeSts` and `timeToFullyCharged` had numeric strings that look like codes or sentinels (the time is far too large to be minutes to full), so neither is used until their meaning is known. **Superseded 2026-11-08:** see "Charging and plugged in fix" at the end; the two flags do not track charging on this car.
  - **Service:** `odometer` is an integer. `distanceToService` plus `odometer` gives a round number, which suggests `distanceToService` counts down to a fixed service distance; `daysToService` is a count of days. Both fit the app's reminders but are not confirmed against the service booklet.
  - **Tyres:** the four `tyreStatus*` strings are three-digit numbers in a range that fits kPa for a normal tyre (not bar or psi), and the four `tyreTemp*` ints are plausible degrees Celsius. Units are **inferred, not confirmed**; the owner should compare with the car's tyre screen.
  - **Interior temperature** is a decimal string and looked plausible for a parked car.
  **Owner comparison (2026-10-31, reported):** the owner answered "yes" to all five comparison questions: battery percent and range, odometer, tyres, service countdown and interior temperature match the car. The agent reads that as "match"; the tyre unit (kPa, bar or psi) was not stated, so the kPa inference is still unconfirmed. The empty and zero fields listed above were not compared. With that, the allow-listed fields below are **confirmed as readable and consistent with the car on one reading**: odometer, `chargeLevel`, `distanceToEmptyOnBatteryOnly`, `distanceToService`, `daysToService`, the four tyre status fields, the four tyre temperatures, `interiorTemp`, `isCharging` and `isPluggedIn`. One reading proves the fields and units, not stability over time. Nothing is mapped, stored or deployed.
- **Tyre unit confirmed (owner, 2026-10-31): kPa.** The earlier inference holds.
- **Wrapper and mapping built (2026-10-31, owner approved code and tests only; no deploy, no host change, no Zeekr call).** `app/adapters/zeekr_live.py`, tests in `tests/test_zeekr_live.py` (fake client with canary values).
  - **Port:** `VehicleTelemetryProvider` now declares eight `read_*` methods: odometer, battery percent, range in km, days to service, distance to service in km, tyre pressures in kPa (named by the driver's side, so they hold for right-hand drive), charging and plugged in. `RecordsTelemetryProvider` still serves only the odometer and returns "no reading" for the rest.
  - **Mapping:** `map_status` reads 9 allow-listed fields and produces a `Snapshot` that has no other field, so position, locks, doors, VIN, plate and nickname cannot be carried. Empty strings, non-numbers, `nan`, infinity, a range of 0, a battery outside 0 to 100 and tyres outside 50 to 500 kPa become "no reading". Flags must be real booleans. Battery comes from `chargeLevel` and range from `distanceToEmptyOnBatteryOnly`, as the value check showed.
  - **Source:** `ZeekrStatusSource` calls only `login`, `get_vehicle_list` and `get_status`, passes a silent logger and `max_retries=0`, and on any failure raises a fixed message with the cause suppressed, so no server text, token or credential reaches an exception or a log. It logs in once and logs in again after a failure.
  - **Provider:** `ZeekrLiveTelemetryProvider` serves all reads from one cached snapshot, spaces calls by at least 5 minutes, doubles the wait after each failure up to an hour, and stops after 5 failures until the app restarts. Only warning-level lines with counts are logged.
  - **Bug found by the tests:** `nan` and `1e999` crashed the number parser. Fixed; they now give "no reading".
  - **Not done:** nothing builds this provider, there are no settings or `.env` entries, nothing is wired to a route, compose or the model, and the pinned library is still not imported by any running code path. The back-off numbers are defaults chosen by the agent, not observed from the live service. Full backend suite: 1842 passed, 5 expected failures; ruff, format, mypy and pip-audit clean.
- **Settings and wiring in code (2026-10-31, owner chose option A; no host change, no deploy, no Zeekr call).**
  - **Settings:** `ZEEKR_LIVE_ENABLED` (false by default) and nine value settings (`ZEEKR_USERNAME`, `ZEEKR_PASSWORD`, `ZEEKR_COUNTRY_CODE`, `ZEEKR_HMAC_ACCESS_KEY`, `ZEEKR_HMAC_SECRET_KEY`, `ZEEKR_PASSWORD_PUBLIC_KEY`, `ZEEKR_PROD_SECRET`, `ZEEKR_VIN_KEY`, `ZEEKR_VIN_IV`) in `app/config.py`. The eight secrets are `SecretStr`. Empty strings count as unset. If the flag is true and any value is missing, the API **refuses to start** and names the missing settings, never a value.
  - **Compose and example file:** `infra/docker-compose.yml` passes the ten variables to the api container with empty or `false` defaults; `infra/.env.example` lists them empty with a comment. Neither holds a value. With nothing set, behaviour is unchanged.
  - **Wiring:** `create_app` stores `app.state.live_telemetry`, which is `None` unless the flag is on. Building the provider makes no network call: the library is built and the login happens on the first `read_*`, and **no route, service or model prompt calls one**. So even when switched on, nothing contacts Zeekr until a later change reads it.
  - **Test guard:** an autouse fixture in `tests/conftest.py` makes any test that tries to build the real Zeekr client fail. Settings and wiring tests cover: off by default, refusal to start with a missing value (no value in the message), empty means unset, secrets hidden in `repr`, no library call while building, and the settings reaching the library only once a read happens.
  - **Checks:** full backend suite 1848 passed, 5 expected failures; ruff, format, mypy, `pip-audit` clean; `docker compose config` resolves the new variables with the flag `false`.
  - **Not done, needs the owner:** gate 5 (putting real values in the host `infra/.env`), the deploy, any route or screen that shows a reading, and any use of the readings by the advisory checks or the model prompt.
- **Live card backend (2026-10-31, build step 1; not deployed, no Zeekr call).** Migration `0008` (`live_reading`), `GET /api/v1/live-vehicle`, `GET` and `DELETE /api/v1/live-vehicle/history`, and `ZEEKR_LIVE_INTERVAL_MINUTES` (default 5, refuses to start below 5), as in the approved contract. The provider gained read-only properties (`failures`, `fetches`, `snapshot`) and its spacing now comes from the setting. A lock makes a read and its store one step. Tests use a fake source only; the autouse guard still blocks the real client. Web card, history screen, QA and security review are not done. Gate 5 is still a separate approval, and with the flag off the card endpoint returns `off` and makes no call.
- **Live card web (2026-10-31, build step 2; not deployed, no Zeekr call).** Card on the Vehicle page, history screen at `/vehicle/live`, pull-down refresh, visibility-aware timer, "Needs a connection." offline state, fixed wording only. Web tests (23 new, fake API only) and one e2e for the flag-off state, which also checks Cache Storage holds no `/api/` entry. QA, security review and deploy are not done; Gate 5 is still a separate approval.
- **QA and security review of the live card (2026-10-31).** Two independent reviews of `f32a7f1` and `72506e7`: no blockers. Majors found by QA and fixed: (a) a car value inside the mapper's range but outside the table's CHECK range (for example an odometer over 10,000,000 or service days over 100,000) made the card a 500, and the cached snapshot kept it broken; (b) an extreme `since` raised `OverflowError` (500, contract says 400). Fixes and owner-approved refinements are listed in `api-contracts.md`; the limits now live in one file, `app/live_limits.py`, and a test inserts every bound into the real table. Other fixes: lock wait of 5 seconds, delete not behind the lock, back-off never shorter than the interval, pruning on history reads, a read-only test that allows only `login`, `get_vehicle_list` and `get_status`, `no-store` asserted on 200 responses. Facts checked: the library's default timeout is 10 seconds to connect and 30 to read (`const.REQUEST_TIMEOUT`); the container starts one uvicorn process (`services/api/docker-entrypoint.sh`), and nothing enforces that, so the lock and the spacing clock are per process and a second worker would multiply Zeekr calls. Accepted, not changed: a wrong password can cause up to 5 login attempts on the second account (spaced by back-off) before the provider stops until restart, which could lock that account on Zeekr's side; a reading that fails to store is not retried; `served_from` is `zeekr` for any attempt, including a failed one. Not verified by either review: real-browser behaviour (pull-down, tab visibility, the service worker at runtime), CORS and the production CSP.
- **Not known:** the right `ZEEKR_COUNTRY_CODE` for a Malaysian account (the library's default is `AU`), and whether the account's username is the email the login expects.

## Amendment (APPROVED by the owner, 2026-11-03): a daily read before a service

The owner asked (2026-11-03) for the odometer to be refreshed daily from 30 days before a service is due until it is done, and accepted an unattended daily Zeekr login. This reverses the card's "the server never polls" rule for one narrow case.

- **What changes:** a background task in the API process reads the car once per Kuala Lumpur day, at or after 08:00, only while an open service reminder is within 30 days of its due date or past it. It stops when the service is completed. The contract is in `api-contracts.md`, "Complete service and daily odometer".
- **What does not change:** read-only calls only, the same allow-list, the same dropped fields, the same lock, spacing, back-off and stop-after-failures, the same retention and delete-all, nothing to the model, off when `ZEEKR_LIVE_ENABLED` is false.
- **Risks the owner accepts with this:**
  - Logins happen while nobody is looking. A wrong password or a restriction on the second account could cause up to 5 attempts before the provider stops, which could lock that account on Zeekr's side. The back-off numbers are defaults, not observed.
  - One read a day is the lowest-risk setting, but the effect of status reads on the car's 12 V battery is still unverified.
  - The design assumes one uvicorn process. A second worker would read twice.
  - A restart resets the failure count and the daily task simply retries at its next check.
  - Zeekr's terms for this use are still unanswered (the enquiry is unsent by the owner's choice).
- **Build record (2026-11-03, local commits only, not pushed or deployed):**
  - Backend: `POST /reminders/{id}/complete-service` (one all-or-nothing transaction), `read_reminder_odometer` (reminders only; warranty unchanged), and `app/services/daily_read.py` (starts only when `ZEEKR_LIVE_ENABLED`, first check 60 s after startup, then every 15 minutes, at most one attempt per KL day at or after 08:00 KL). 08:00 is a constant, not a setting.
  - Web: a "Complete service" form at `/reminders/:id/complete`. The detail page shows it for open service reminders and keeps "Mark complete" for insurance and road tax. It is online only and is disabled offline with an explanation; it is never queued, so a replay cannot create a second next reminder. The odometer note says "from the car's reading" when the server's value is a live reading larger than any record.
  - Limits: the daily task assumes one uvicorn process; a failure is logged without values; offline status on the device can lag the server; the task has not run against a real car.
  - No QA or security review agent has been run on this feature yet.

## Not decided

- Which fields the app should read first. That depends on the real field names from gate 6.
- The polling interval, and whether the data is stored or only shown live.
- New data model and screens for live readings. Each needs its own design before code, as with ADR-008. A first proposal, a read-only live vehicle card, is in `docs/product/live-vehicle-card-proposal.md` (approved as a proposal 2026-10-31). Its contract ("Live vehicle card and history" in `api-contracts.md`) and data model (`live_reading` in `architecture.md`) were approved by the owner on 2026-10-31. No code, migration or deploy is approved yet.
- Whether a supported route appears. If Zeekr Malaysia ever offers one, it replaces this proposal.

## Build record: live card additions (2026-11-03, not deployed)

Owner-approved: 12 V voltage, four tyre temperatures and five read-only on/off indicators (trip meters rejected). Migration `0009` adds 10 nullable columns and two CHECK constraints. `map_status` reads `mainBatteryStatus.voltage`, `tyreTemp*` and five indicator keys. The card and history gain `battery_12v_volts`, `tyres_celsius` and `indicators`. The indicators are drawn as read-only switches that send nothing. Meanings are `unverified`.

- Gates: backend 1958 passed, 5 xfailed; web tests 589 passed, 7 expected fail; e2e 39 passed; ruff, mypy, gitleaks, shared-types drift and `npm audit --audit-level=high` clean. `pip-audit` could only report that the project's own package is not on PyPI.
- One web test (`reminders.test.tsx`, create/edit/complete) failed once in a full run and passed on 4 reruns; it is undiagnosed, like the earlier flaky warranty test.
- Not checked: the screens in a real browser or on the iPhone. Reading the new values from a real car through the app has not been done.

## Build record: review follow-ups (2026-11-03, not deployed)

Two read-only review agents (security, QA) reported no High finding. Actioned, with the owner's answers:

- **Odometer guard (owner: reject).** Complete service returns `400` on field `odometer` when the figure is lower than the current odometer for reminders. No override.
- **Login cap (owner: in-memory daily cap, not a database flag).** The status source makes at most 10 logins per Kuala Lumpur day per process. After that a read fails with fixed text and no call goes out. The counter is in memory, so an API restart resets it; this is a partial guard only. Accepted risk: a crash loop with a polling page can still reach 10 logins per restart.
- **Library logging.** The `zeekr_ev_api`, `urllib3` and `requests` loggers are set above CRITICAL and do not propagate. The library writes request headers at DEBUG, so this matters if the root level is ever lowered.
- **History GET no longer deletes.** It hides rows older than 12 months; the next stored reading prunes them.
- **Lock release.** The next-reminder calculation now runs inside the block that releases the row lock on error.
- **Web.** The Complete service form refuses to submit while offline or already busy (the Enter key bypassed the disabled button). The read-only switches take keyboard focus.
- **`reminder_id` on the service record (owner: add it; migration `0010`).** A nullable foreign key (`ON DELETE SET NULL`). The replay now also compares it, so the same ids sent to a different reminder return `409`. Existing records keep null.
- **Tests added.** Concurrency (same and different ids), KL midnight in the daily task, 29/30/31-day window edges, migration `0009` downgrade with bounds, overflow edges, month-end and Feb 29, mapper edges, the login cap, per-field null display, the offline submit and a double click.

## Build record: Sentry indicator (2026-11-03, not deployed)

- Owner approved the data model and contract, the name "Sentry" with an `unverified` label, a second Zeekr read per refresh, and the column name `sentry_active` (migration `0011`).
- `ZeekrStatusSource` makes one extra read in the same session and keeps only one key of its reply; the rest is dropped at the source. A failed or odd second read gives "no reading", is not a provider failure, and forces no new login. The daily service-reminder read also makes the second call.
- Only the text `'1'` (on) and `'0'` (off) are accepted. The meaning was `unverified` after one on/off cycle; the owner later reported it verified against the car, and the label was dropped (owner-reported; method not stated).
- Display only. Nothing is sent to the model. Needs a fresh encrypted export before the migration is deployed.

- **`--show-all` added (2026-11-05, owner request).** The dump hides position, VIN, plate, name, key, token, lock and door values by key name. With `--show-all` (on `--dump` and `--remote-state`) nothing is hidden or shortened, and the vehicle record's values are printed too. The default is unchanged and still hides them. The output can hold the position, VIN and plate, so it is for the owner's screen only and must not be pasted into chat or the repo. It still calls only the same read methods, and sends no command. Tests use canary values (2 new tests, 65 in the file). No Zeekr call was made by the agent.

## Build record: charging and plugged in fix (owner approved 2026-11-08, not deployed)

- **confirmed (owner report, 2026-11-08):** the Vehicle card showed "Plugged in: No" and "Charging: No" while the car was plugged in and charging.
- **confirmed (owner `--dump` readings, 2026-11-08, one charging and one stopped by the wall charger with the cable still in):** `isCharging` and `isPluggedIn` were `False` in both, so they do not track charging on this car. `chargerState` was `"2"` while charging and `"3"` once stopped, and the charging current and voltage fields agreed (non-zero while charging, zero when stopped). No reading value is copied into the repo; only the code meanings are recorded.
- **Decision (owner "yes", 2026-11-08):**
  - Charging comes from `electricVehicleStatus.chargerState`: `"2"` true, `"3"` false, anything else (other codes, numbers, empty, missing) no reading. The two codes are owner-observed on one pair of readings; other codes are unknown.
  - Plugged in: no field is known yet that says the cable is in when not charging. `statusOfChargerConnection` and `disChargeConnectStatus` changed between the two readings with the cable still in, and `chargeLidAcStatus` did not change, so none is a confirmed plug flag. Interim rule: charging means plugged in (true); otherwise no reading, never a guessed "no".
  - `isCharging` and `isPluggedIn` are no longer read. The allow-list gains `chargerState` only.
- **Not used:** `timeToFullyCharged` (it read `2047`, which looks like a "not available" value, during one charging reading and a minute count in another), `chargeSts` (same value in both), and the current and voltage fields.
- **Code:** `app/adapters/zeekr_live.py` (`_charging`, `_plugged_in`; the unused `_flag` removed). Columns, API shape and the card are unchanged, so there is no migration and no web change. Stored rows keep the values they were stored with.
- **Open:** one reading with the cable unplugged, to find a real plugged-in field. Until then "Plugged in" shows "no reading" whenever the car is not charging.

## Build record: plugged in from the cable field (owner approved 2026-11-08, not deployed)

- **confirmed (owner `--dump` reading with the cable unplugged, 2026-11-08; codes only, no values copied):** with the earlier charging and stopped readings, three states are now seen:

  | Field | Charging | Stopped, cable in | Unplugged |
  |---|---|---|---|
  | `chargerState` | `"2"` | `"3"` | `"0"` |
  | `statusOfChargerConnection` | `"3"` | `"1"` | `"0"` |
  | `disChargeConnectStatus` | `"3"` | `"1"` | `"0"` |
  | `chargeLidAcStatus` | `"2"` | `"2"` | `"2"` |
  | `chargeLidDcAcStatus` | `"1"` | `"1"` | `"2"` |
  | `isPluggedIn` | `False` | `False` | `False` |

- **Decision (owner "yes", 2026-11-08):**
  - Plugged in comes from `electricVehicleStatus.statusOfChargerConnection`: `"0"` false, `"1"` or `"3"` true, anything else no reading.
  - `disChargeConnectStatus` is a cross-check, read with the same codes. If both give an answer and they differ, plugged in is no reading. If the cable reads "no" while `chargerState` says charging, plugged in is no reading. With no cable reading, charging still means plugged in (the earlier rule).
  - Charging: `chargerState` `"0"` is now false as well (`"2"` true, `"3"` false, else no reading).
  - The allow-list gains `statusOfChargerConnection` and `disChargeConnectStatus`.
- **Limits (unverified):** one reading per state, all AC charging at home. DC fast-charging codes are not seen, so unseen codes show no reading. The lid fields are not used.
- **Code:** `app/adapters/zeekr_live.py` (`_charging`, `_connection`, `_plugged_in`). Columns, API shape and the card are unchanged: no migration, no web change. Stored rows keep their stored values.

## Amendment (APPROVED by the owner, 2026-11-15): central locking on the Vehicle card, live only

- **Owner decision:** show whether the car is centrally locked on the Vehicle card. This is the one lock field the owner approves under the "Security state" note above. Door, trunk, window and `privateLockStatus` fields stay excluded.
- **Field and codes (confirmed on the owner's car, 2026-11-15, owner-run `--dump --include-lock-door` piped to `grep`; only the lock line was shared):** `additionalVehicleStatus.drivingSafetyStatus.centralLockingStatus`. `"1"` is locked and `"0"` is unlocked. Any other value is no reading.
- **Live only:** `map_central_lock` reads it into the provider's memory with each successful read, and a failed read clears it. It is not part of `Snapshot`, so it cannot reach the `live_reading` table. No column and no migration. It is never logged, never in the history, never sent to the model, and never stored on the device.
- **Shown:** the card's top-level `central_locking` field (`locked`, `unlocked` or `null`; see `api-contracts.md`). It is set only when `status` is `ok` and it comes from the same read as the row shown. The card shows "no reading" after any failed read, while paused, after an API restart and when live readings are off.
- **Unchanged:** read-only calls only, no command is sent to the car, and the app still cannot lock or unlock it.
- **Limits:** the lock state is only as fresh as the last read (every `interval_minutes` while the page is open). Codes other than `"1"` and `"0"` have not been seen.

## Amendment (APPROVED by the owner, 2026-11-21): `engineStatus` mapping, not yet wired in

- **Owner decision:** map `basicVehicleStatus.engineStatus` for use by the planned notification rules. The owner approved the mapping and said no dump is needed first.
- **Values (`unverified`):** `engine-off` Parked, `engine-running` Driving, `ready` Ready, `charging` Charging. The labels are the public Home Assistant integration's. Anything else is no reading.
- **Spelling:** that integration expects hyphens, while evcc traces from another Geely-group car show underscores. The value is trimmed, lowercased and `_` becomes `-` before the lookup. Which form the owner's car sends has not been seen.
- **Not seen on the owner's car.** No reading of this field is recorded.
- **Code:** `map_engine_status` and `ENGINE_STATUS_LABELS` in `app/adapters/zeekr_live.py`; tests in `tests/test_zeekr_live.py`. The code tables are in `docs/architecture/vehicle-status-codes.md`.
- **Not wired in:** nothing calls the function yet. It is not in `Snapshot` or `GeofenceInput`, is not stored, logged or shown, and adds no column, no API field and no migration. Using it in a rule still needs the rules data model and API contract to be approved.
- **Unchanged:** read-only calls only, and no command is sent to the car.

## Amendment (APPROVED by the owner, 2026-11-21, with ADR-015; built, not released): values used by notification rules

- **`engineStatus` in memory:** the mapping of 2026-11-21 may be read for rules. It is held in memory with the last good read, like central locking, and never stored, logged or sent to the model.
- **Position as a result:** a rule's `location` condition works out inside or outside the geofence in memory and keeps only true or false. The position and the distance are never stored, logged, returned or sent.
- **Central locking in a push:** the fixed text "Central locking: Locked.", "Central locking: Unlocked." or "Central locking: no reading." may be sent to the saved phones. It passes through the phone maker's push service. This widens the 2026-11-15 approval, which was for the Vehicle card only.
- **Unchanged:** read-only calls, no command to the car, no door, trunk or window lock fields. See ADR-015 and `docs/architecture/vehicle-status-codes.md`.

## Amendment (APPROVED by the owner, 2026-12-03; built, not released): the failed read says where and how it failed

- **Why:** from 2026-12-02 the login failed at the library's `_check_user` step on the host and on the Mac, and the log said only "1 of 5". The library raises a fixed `AuthException("User check failed")` and drops Zeekr's reply, so the cause could not be read.
- **Log line (released as `v0.9.35`):** the failed-read line and the login helper now end with the exception class, the library function and line, and a server code only when one follows a key like `code`. No message text.
- **Reply shape (this change):** `build_client_class` in `app/adapters/zeekr_error.py` returns the library client with one override, `_check_user`. It makes the same single call and raises the same exception, and keeps a summary of the reply: whether `success` was true, false or missing; the HTTP status when the body was not JSON; a code only when it is 3 to 7 digits; and the top-level key names that are plain words (up to 12). Both the app and the helper build their client through it.
- **Never kept:** any message text, the account, a token, a header or any other value. A test with canary values checks this.
- **Limits:** it depends on the private name `_check_user` in `zeekr-ev-api` (the pin is now 0.1.16). If the library has no such method, the plain client is used and the log line is as before. What the key names and codes mean is `unverified`. It adds no Zeekr call and does not fix the login.

## Amendment (APPROVED by the owner, 2026-12-03; built, not released): pin raised to `zeekr-ev-api` 0.1.16

- **Why:** the user check answered `success` false with code `1001` from 2026-12-01. Public library issue #48 reports the same code from several regions and traces it to the gateway refusing the library's fixed request fingerprint (the app user-agent and the device name). The library owner changed both values and published 0.1.16 on 2026-12-02. The public Home Assistant integration now requires `>=0.1.16`, and the owner's second account signs in there. All of this comes from third-party posts, so it is `unverified` until the host logs in.
- **What changed:** the pin in `services/api/pyproject.toml`. The 0.1.16 wheel was downloaded to a scratch folder and compared with 0.1.15: only `const.py` differs (the `device-name` and `user-agent` header values). `client.py` and the other modules are identical and the dependencies are unchanged. No app code changed.
- **Accepted change:** the client now presents itself as a different phone and app build than before. ADR-009 already accepts that the client poses as the app.
- **Limits:** Zeekr can block this fingerprint too, and the fix depends on the one maintainer. No data change, so no export is needed.

## Amendment (APPROVED by the owner, 2026-12-04; built, not released): readings used as rule conditions

- **Central locking, battery, tyre pressure and 12 V** may be compared in memory by notification rules (ADR-015 amendment of 2026-12-04). Each value is read from the same successful read, used for the check and dropped. It is never stored, logged, returned or sent to the model.
- **Stored:** only the owner's choice, such as a lock code or `below 20`. Not a reading.
- **Central locking in a push:** unchanged from the 2026-11-21 amendment: the fixed text only.
- **Unchanged:** read-only calls, no command to the car, no door, trunk or window lock fields, and no new Zeekr call.

## Amendment 2 (APPROVED by the owner, 2026-12-04; built, not released): readings sent in a push

- **Battery %, one tyre pressure, 12 V and central locking** may be sent in a notification, only when a rule's message is `matched_values` (ADR-015 amendment 2). This is the first time readings leave the host.
- **Still not sent, stored or logged:** position, distance, status, engine, gear, the VIN and the plate. Readings are never stored or logged.
- **Unchanged:** read-only calls, no command to the car, no new Zeekr call.
