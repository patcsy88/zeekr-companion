# Test Strategy

Status: **proposed**, updated 2026-10-23 for the Expenses slice (accepted by the owner), previously 2026-10-22 for the Reminders slice. Commands are the gates. The initial-slice gates were run independently by QA on commit `3297776` and passed (2026-10-14/15, see `docs/testing/qa-report-2026-10-14.md`). The Reminders slice gates were run by the Engineering Lead on 2026-10-22 (see `docs/testing/qa-report-2026-10-22-reminders.md`); an independent QA pass is still to do. The AC-6, AC-7 and AC-27 iPhone checks and the ADR-003 remote-access checks are deferred and optional (owner decision 2026-10-22): they no longer gate a slice, but they are not passed and are reported as deferred.

## Test layers

| Layer | Tooling | Scope |
|---|---|---|
| Backend unit | pytest | Services and validation |
| Backend integration | pytest + disposable PostgreSQL | Routers, repositories, migrations |
| Web unit and component | Vitest + Testing Library + `fake-indexeddb` + MSW | Components, hooks, cache, sync queue |
| End to end | Playwright against the production build on `localhost` | Slice flows. Chromium for offline tests, WebKit as a rough smoke test only (not iOS Safari) |
| Compose / proxy smoke | shell + curl | Stack starts, `/health` through the proxy, security headers |
| Manual | Physical iPhone, installed PWA | Offline behaviour, install, storage. **Deferred and optional until an HTTPS origin exists (ADR-003); not a gate** |

## Quality gates

Run from the repository root.

| Gate | Command |
|---|---|
| Backend format and lint | `cd services/api && ruff check . && ruff format --check .` |
| Backend types | `cd services/api && mypy app` |
| Backend tests | `cd services/api && pytest` |
| Backend coverage | `cd services/api && pytest --cov` (`pytest-cov`; config in `pyproject.toml`). Line and branch coverage of `app/`, excluding the owner-run scripts in `app/cli/`. Fails below 95% (baseline 96.01% on 2026-11-10). |
| Migrations on a clean DB | `cd services/api && alembic upgrade head` against a new test database, run twice |
| Backend dependency audit | `cd services/api && pip-audit` |
| Web lint | `cd apps/web && npm run lint` (ESLint: typescript-eslint, react-hooks, jsx-a11y) |
| Web format | `cd apps/web && npm run format:check` |
| Web types | `cd apps/web && npx tsc --noEmit` (strict) |
| Web tests | `cd apps/web && npm test` |
| Web coverage | `cd apps/web && npm run test:coverage` (`@vitest/coverage-v8`; config in `vitest.config.ts`). Coverage of `src/` from the unit tests, excluding `src/main.tsx`; Playwright runs are not counted. Fails below statements 87%, branches 82%, functions 84%, lines 90% (baseline 87.57 / 82.56 / 84.7 / 90.71 on 2026-11-10). |
| Web build | `cd apps/web && npm run build` |
| Web end to end | `cd apps/web && npm run e2e` |
| Web dependency audit | `cd apps/web && npm audit --audit-level=high` |
| Shared types drift | Regenerate from the OpenAPI schema and fail on any diff |
| Secret scan | `gitleaks detect --no-git --source . --redact` from the repo root (approved by the owner 2026-10-11; `brew install gitleaks`). Config: `.gitleaks.toml`, which allowlists only named test-only fixtures. Never scan `zeekr-private-docs`. Run with git history too once the first commit exists. On a host without the binary, run the image pinned by digest in `docs/third-party/containers-and-ci.md` (owner decision 2026-12-15). |

Coverage floors (owner decision 2026-11-10, option B): each floor sits just below the measured baseline, so a drop fails the gate. Raise a floor when coverage rises; never lower one to get a pass. Coverage shows which code ran, not that it was checked well.

A failed gate blocks completion. Gates are never skipped to obtain a pass. A gate that cannot run is reported as not run, with the reason.

Image scan on GitHub (added by the owner 2026-11-09; not a local gate): `.github/workflows/trivy.yml` builds the api and web images from their real Dockerfiles and scans each with Trivy for CRITICAL and HIGH findings, on every push and pull request to `main` and weekly. Findings appear in the repository's Security tab under `trivy-api` and `trivy-web`; they do not fail the run. Every action is pinned to a commit hash; never pin `trivy-action` to a tag (its tags were force-pushed to malicious code in March 2026). API image hardening (owner approved 2026-11-16): `services/api/Dockerfile` runs `apt-get upgrade` so Debian security fixes newer than the base image are included, and removes pip after `pip install .`, because nothing runs it later and its bundled packages carried findings. Checked on the Mac with Trivy 0.70.0 (container image): 54 HIGH findings on `v0.9.9` became 47, with the zlib, msgpack, urllib3 and setuptools findings gone; the rest have no Debian fix yet.

## Rules

- Tests use disposable data and a disposable database. They never touch real records.
- Each acceptance criterion in `docs/product/requirements.md` maps to at least one test or a named manual check.
- Bugs get a regression test before the fix.
- The same agent does not both implement and sign off a feature. The QA agent verifies.

## Traceability for the slice

| Criterion | Verification |
|---|---|
| AC-1 | Compose smoke test |
| AC-2 | Migration gate |
| AC-3 | Backend integration test |
| AC-4 | Backend integration test |
| AC-5 | Backend unit and integration tests |
| AC-6 | Playwright on `localhost` (reload, reopen, second browser profile reads from API). Manual iPhone check: **blocked on HTTPS** |
| AC-7 | Vitest cache test and Playwright cold start with the API stopped (amended 2026-11-07: shows only the sign-in form, then the cached data after sign-in; `test/signed-out.test.tsx`). Manual iPhone check: **blocked on HTTPS** |
| AC-8 | All gates |
| AC-9 | Vitest queue tests and Playwright offline create then reconnect, asserting exactly one record on the server |
| AC-10, AC-11, AC-12, AC-13, AC-14 | `services/api/tests/test_reminders.py` (create, replay 200, conflict 409, both-due-fields rule, validation cases, patch, delete). Web: `apps/web/test/reminders.test.tsx` |
| AC-15 | `reminders.test.tsx` (kinds, "Road tax (JPJ)" label, no due odometer for non-service kinds) |
| AC-16 | `test_reminders.py` (current odometer and its basis) and `reminders.test.tsx` (basis shown next to odometer reminders) |
| AC-17 | Shared vectors `packages/shared-types/test-vectors/reminder-status.json`, run by `test_reminders.py` and `apps/web/test/reminder-status.test.ts` |
| AC-18, AC-19 | `reminders.test.tsx` and Playwright `e2e/reminders.spec.ts` (groups, Completed filter, complete, reopen) |
| AC-20, AC-21, AC-22, AC-23 | `test_reminders.py` (template content, GET creates nothing), `reminders.test.tsx` (cancel and app start create nothing, preselect, baseline required, one POST per selected item), Playwright template test |
| AC-24, AC-25 | `reminders.test.tsx`, `reminder-queue.test.ts` (coalescing, exactly once, per-item failure) and Playwright offline create |
| AC-26 | `test_reminders.py` 401 test for every reminder and template route |
| AC-27 | Playwright (second profile reads from the API, reload). Manual iPhone check: **blocked on HTTPS** |
| AC-28 | `reminders.test.tsx` and Playwright with the title `<img src=x onerror=alert(1)>` |
| AC-29 | `test_migrations.py` (apply, re-run, downgrade) and all gates |
| AC-30, AC-31, AC-32, AC-33 | `services/api/tests/test_expenses.py` and `test_expenses_qa.py` (create, replay 200, conflict 409, validation cases, patch, delete). Web: `apps/web/test/expenses.test.tsx`, `expenses-qa.test.tsx` |
| AC-34 | `expenses.test.tsx` (all categories selectable, readable labels, "Road tax (JPJ)") and `test_expenses.py` (enum) |
| AC-35, AC-36 | `test_expenses.py`, `test_expenses_qa.py` (ordering, cursor paging, filters, invalid cursor and limit, `from` later than `to`). Web filters in `expenses.test.tsx` |
| AC-37 | `test_expenses.py` (summary) and shared vectors `packages/shared-types/test-vectors/expense-totals.json` |
| AC-38 | `expenses.test.tsx` (KL default date, MYR to sen parser, field errors) and `expenses-qa.test.tsx` (parser edge cases) |
| AC-39, AC-40 | `expenses.test.tsx`, `expense-queue.test.ts` (coalescing, delete of an unsent create, exactly once, per-item failure) and Playwright `e2e/expenses.spec.ts` offline flow |
| AC-41 | `expense-totals.test.ts` (same vectors as the server) and `expenses.test.tsx` (partial warning) |
| AC-42 | `test_expenses.py` 401 test for every expense route |
| AC-43 | Playwright `e2e/expenses.spec.ts` (second profile reads from the API, reload). Manual iPhone check: **deferred, not run** |
| AC-44 | `expenses.test.tsx`, `expenses-qa.test.tsx` and Playwright with a script-like note |
| AC-45 | `test_expenses.py` (cap of 5,000, replay accepted at the cap) |
| AC-46 | `test_expenses.py` (no link to service records, service costs not in totals) |
| AC-47 | `test_migrations.py` (migration `0003`) and all gates |

| AC-48, AC-49, AC-50 | `services/api/tests/test_warranty.py`, `test_warranty_qa.py` (replay, conflict, each validation case, "end or km" rule after a patch, cascade delete). Web: `warranty.test.tsx`, `warranty-forms-qa.test.ts` |
| AC-51, AC-52 | Shared vectors `packages/shared-types/test-vectors/warranty-status.json`, run by pytest and by `warranty-status.test.ts`; `warranty-status-qa.test.ts` (boundaries, date math). Backend test that reminders and warranty report the same current odometer |
| AC-53, AC-66 | `warranty.test.tsx`, `warranty-qa.test.tsx` (wording scan, plain-text rendering with a script-like name) |
| AC-54, AC-55, AC-56, AC-57 | `test_warranty.py` (template content, GET creates nothing, future-start extended coverage), `warranty.test.tsx` and `warranty-qa.test.tsx` (suggestion only, baseline required, one POST per selected item, cancel creates none), Playwright `e2e/warranty.spec.ts` |
| AC-58, AC-59, AC-60 | `test_warranty.py`, `test_warranty_qa.py` (parent must exist, validation, `coverage_id` immutable, ordering, no expense side effect) |
| AC-61, AC-62, AC-63 | `warranty-queue.test.ts`, `warranty-queue-qa.test.ts` (coalescing, dependency order, blocked claims, cancel with unsent coverage, exactly once, reload), `warranty.test.tsx`, Playwright offline create of a coverage and a claim |
| AC-64 | `test_warranty.py`, `test_warranty_qa.py` (401 on every warranty route) |
| AC-65 | Playwright `e2e/warranty.spec.ts` (second profile reads from the API). Manual iPhone check: **deferred, not run** |
| AC-67 | Review checklist and a schema test that no provider, certificate or document field exists |
| AC-68 | `test_migrations.py` (migration `0004`: apply, re-run, downgrade) and all gates |
| AC-75, AC-76, AC-77, AC-78 | `test_tyre_events.py` (create, replay 200, conflict 409, every validation case, wheel order, kind rules on patch, Kuala Lumpur future date, delete then 404); `tyres.test.tsx` (form validation, edit with one PATCH, delete confirmation, DELETE 404 treated as done) |
| AC-79 | `test_tyre_events.py` (newest first, cursor paging, `current_odometer` from a service record, a larger live reading, provider off); `test_openapi_contract.py` (`TYRE_ROUTES`) |
| AC-80 | `tyre-status.test.ts` (`currentTyres`, tie-break, unknown or lower odometer) and `tyres.test.tsx` (Current tyres, multi-page fetch, partial warning) |
| AC-81 | `tyre-queue.test.ts` (coalescing, cancel, one DELETE), `tyre-status.test.ts` (overlay), `tyres.test.tsx` (offline create, reload, one POST), Playwright `e2e/tyres.spec.ts` (offline create then reconnect, exactly one event on the server) |
| AC-82 | `test_tyre_events.py` (no expense created or changed); `tyres.test.tsx` (the not-in-Expenses note, no expense POST) |
| AC-83 | `tyres.test.tsx` (Add reminder prefilled with Service, "Rotate tyres", odometer + N; nothing saved until Save; offered only on Rotate) |
| AC-84 | `tyres.test.tsx` (current odometer, all four wheels, size from the tyre specification only when at most 50 characters) |
| AC-85 | `test_tyre_events.py` (401 on every route, cap 1,000 with replay at the cap, concurrent creates at the cap, text stored verbatim); `tyres.test.tsx` (plain-text rendering) |
| AC-101 | `test_geofence_settings.py` (required field, bad values, rounding, saved and reset, old row uses the host value), `test_geofence_map.py` (saved radius), `test_migrations.py` (`0018` null and check, downgrade), `geofence.test.tsx` (field, validation, PUT body). Real-car check: **deferred, not run** |
| AC-102 | `sheetDrag.test.tsx` (7 tests: long drag, fast flick, short drag springs back, follows the finger and never goes up, off while busy, pointer cancel, stray move and release). Real iPhone check: **deferred, not run** (jsdom cannot show the gesture) |
| AC-103 | `warranty-list-layout.test.tsx` (badges sit in a row under the text, not beside it; the long status label can wrap). Width on a real iPhone: **deferred, not run** (jsdom cannot measure it) |
| AC-104 | `test_push.py` (token required; config off and on; the three host values; 201, 200 and the sixth-phone `409`; 13 bad bodies are `400`; unsubscribe repeatable; test message `409` when off; fixed text to every phone; gone and repeated-failure removal; a raising sender; no endpoint or key in logs; repository edges) and `test_migrations.py` (`0019` checks and downgrade). The test notification on a real iPhone: **received 2026-11-21 (owner-reported)**. A live geofence alert: **deferred, not run** |
| AC-105 | `test_push_alert.py` (text per result; once per new alert; none for no alert, an open alert or push off; a raising sender and a broken notify step never break the check or the automatic send; the real sender with `webpush` patched: VAPID values, timeout, payload, status mapping, no secrets in logs). A live geofence or automatic-send notification on an iPhone: **deferred, not run**; the Send a test notification arrived (owner-reported, 2026-11-21) |
| AC-106 | `push.test.tsx` (three push paths only; payload parsing and safe fallbacks; allowed pages; a tap focuses, navigates or opens; the key decoder; the card (now on `/setup/notifications`) with a fake `serviceWorker`, `PushManager` and `Notification`: host off, unsupported, blocked, turn on, refusal, no keys, sixth phone `409`, test counts, test refusal, turn off server-first and a refused removal, load error). `src/sw.ts` runs only in the worker and is excluded from coverage. On an iPhone Home Screen app, Turn on alerts and Send a test worked (**owner-reported, 2026-11-21**; the worker ran there). Desktop browsers and a live alert: **deferred, not run** |
| AC-107 | `navigation.test.tsx` (tab order; every route keeps one tab highlighted; sub-tabs on list pages and not on forms; Setup, Geofence pointer; Vehicle pointer to Setup), `live-vehicle.test.tsx` (each reading on one page only), `phone-tabs.spec.ts` (six tabs fit at 320, 375, 390 and 430 px). The real iPhone: **deferred, not run** |
| AC-108 | `test_reminders_renewal.py` (round trip, wrong-kind `400`, bounds, replay and conflict, patch set and clear, kind change, database checks), `test_migrations.py` (`0020` checks and downgrade), `renewals.test.tsx` (form fields per kind, privacy line, null for fields that do not apply, detail view, Renewals page and sub-tabs). The real iPhone: **deferred, not run** |
| AC-109 to AC-124 (FR-13, home charger sessions, Phase A) | API: `test_charge_sessions.py` (token and `no-store` on every route; replay, changed and batch rules; all-or-nothing rows with the row-addressed field; odometer anchor with tie, 2 h boundary, none and live readings off; Kuala Lumpur months, paging, summary and efficiency; caps; delete one and all; no serial, cost, duration, card, user or email in the table or any response; no expense touched and the advisory charging-cost inputs unchanged; no outbound request), `test_charging_rates.py` (token, replay `201` then `200`, `409` cases, cap, deletion changes computed costs, no expense touched), `test_charging_math.py` (every contract vector) and `test_migrations.py` (`0025` checks and downgrade). Web: `charger-csv.test.ts` (AC-111, AC-112, AC-113, AC-124: header, BOM, CRLF, quoted fields, embedded commas and line breaks, times, energy, the Duration check at 60 s and 61 s, serials), `charging-import.test.ts` and `charging-import-page.test.tsx` (AC-110, AC-113, AC-114, AC-115: preview sends nothing, batches, failure words, the serial never in a request, storage or the DOM), `charging-sessions.test.tsx` and `charging-rate.test.tsx` (AC-109, AC-118 to AC-120, AC-122, AC-123: online only, list, deletes with confirmation, summary for each efficiency status and the coverage warning, rate form bounds, only this API called) and `home-charging.test.ts` (integer kWh and rate formatting). Playwright `e2e/charging.spec.ts` (10 tests, made-up files from `e2e/charging-fixtures.ts`, API as a second profile): the Energy entry and the six tabs (AC-123); `401` without a token and `no-store` (AC-109); a wrong header, the preview with rejected rows and cancel saving nothing (AC-110 to AC-112); confirm storing UTC instants, exactly three keys per session in the request, no serial in any request or page, no expense created, only this origin (AC-113, AC-116, AC-121, AC-122); importing again and a changed row (AC-114); two chargers (AC-113); Kuala Lumpur months, month filter, delete one and all (AC-118); the rate form, the rate in force, costs by Kuala Lumpur start date, rounding and deleting a rate (AC-119); offline (AC-109). `e2e/csp.spec.ts` also walks import, rate and deletes under the production CSP. The tests were checked by breaking the code on purpose: using the UTC date for months and rates, and reading file times as UTC, each made them fail. Not run: a real ChargerSync file, `infra/smoke.sh`, the `webkit-smoke` project and a real iPhone: **deferred, not run** |
| AC-97, AC-98, AC-99, AC-100 | `test_geofence_office.py` (28 tests: rule at home, office and both, office not set, bad or half-set values, own file and hash, lookup failure with home working, alert closing at the office, no automatic send, map `place`, `office` and `outside`, far office, `office_set`) and `geofence-map.test.tsx` (office circle, edge arrow, wording). Real-car check at the office: **deferred, not run** |
| AC-87, AC-88, AC-89, AC-90 | `vehicle-profile.test.tsx` (variant and year lists, required fields, year appended, tyre default and override, drive follows the variant until changed, existing and older values kept; 10 of 11 fail on the old form) and Playwright `e2e/slice.spec.ts` (create and edit with the dropdowns). Manual iPhone check: **deferred, not run** |
| AC-86 | `test_migrations.py` (migration `0017`: constraints, apply, re-run, downgrade to `0016`) and all gates. Manual iPhone check: **deferred, not run** |

Warranty security review: `docs/security/review-2026-10-23-warranty.md`. SEC-W3 and SEC-W4 fixed (`warranty-sec.test.tsx`); SEC-W1, W2, W5, W6 open.

Warranty independent QA: `docs/testing/qa-report-2026-10-23-warranty-backend.md` and `qa-report-2026-10-23-warranty-web.md`. Open limits: W1 (Info), WW4, WW5, WW6 (Low).

Expenses independent QA: `docs/testing/qa-report-2026-10-22-expenses-backend.md` and `qa-report-2026-10-22-expenses-web.md`. Open limits: E2, E5, W3, W4, W6 (all Low or Info, accepted by the owner on 2026-10-23).

Remote-access checks from ADR-003 (manual, owner holds the iPhone; reports use placeholder names only): HTTPS smoke from the iPhone on cellular; headers present exactly once; rate-limit keying behind Tailscale Serve and Caddy; Tailscale identity headers never reach the API; no public port and Funnel off.

Additional checks from ADR-002: auth rate limit keys on the real client address behind the proxy; security headers and CSP present; the service worker never caches `/api/*`.

Owner account login (ADR-006): `services/api/tests/test_owner_account.py` covers username trimming and case-insensitivity, validation (length, control characters), identical 401 for an unknown username and a wrong password, one scrypt check on the unknown-username path, no username in failure logs, unknown usernames counting towards lockout, the no-account 401 and warning, reset without restart, tokens surviving a reset until expiry, the single-row and username constraints, and `set_owner` (create, reset, bad input, no password in output). Web: three SignIn tests in `components.test.tsx`. E2E: wrong username and wrong password are both refused. `infra/smoke.sh` seeds the account in the real Compose stack. The smoke check "api not reachable from host" is skipped when another process holds port 8000.

Date rule (owner decision 2026-10-22): calendar-date checks use the Asia/Kuala_Lumpur date. Covered by `test_service_records.py`, `default-date.test.tsx`, `qa-task5.test.tsx` and the Playwright default-date test.

## Not yet covered

Performance, backup restore, push notification delivery, and CSP/XSS testing beyond header checks. Accessibility is covered only by `jsx-a11y` lint until a fuller check is added.
