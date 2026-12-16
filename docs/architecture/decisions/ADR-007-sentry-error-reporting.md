# ADR-007: Optional Sentry error reporting

Status: **superseded on 2026-12-14: error reporting was removed (see the last section).** Earlier status: accepted by the owner on 2026-10-28; code written and tested; Sentry projects created 2026-10-28 (org `unlimited-limited`, EU region `de.sentry.io`). **Deployed and delivery verified 2026-10-30 for both the API and the web client (owner-reported, step 5).**

## Context

The owner wants crash and error reports for the API and the PWA. Sentry is a new external service (approval gate), so the owner approved hosted Sentry on the free tier, under an organisation the owner controls, with two projects: one for the API and one for the web client. The app holds personal records (service history, expenses, warranty claims, a login), so reports must carry as little as possible.

## Decision

- Hosted Sentry, free tier only. No paid plan, no session replay, no performance tracing, no user feedback widget, no profiling.
- **Off by default.** Nothing is initialised unless a DSN is set: `SENTRY_DSN_API` in the host `infra/.env` (passed to the API as `SENTRY_DSN`), and `VITE_SENTRY_DSN` when the web client is built on the owner's Mac. Tests and local runs send nothing.
- **Allow-list scrubbing on both sides.** Each event is rebuilt from a short list of fields before it leaves: event id, time, level, platform, release, environment, the request method and URL path (no query string, headers, cookies or body), and for exceptions only the type and the stack frames (file, function, line). Exception messages are dropped because database and validation errors can echo submitted values. User, tags, extra data, breadcrumbs, local variables and the server name are never sent. Log messages are replaced by a fixed string.
- The SDK options also switch off default personal data, cookies, headers, bodies, query strings and breadcrumbs, so the scrubber is a second layer.
- The web CSP gains `connect-src 'self' https://*.sentry.io`. This is the only outbound allowance. `infra/Caddyfile`, `apps/web/csp.ts` and `infra/smoke.sh` change together, and the CSP drift test guards the first two.
- A DSN is not a password: it only lets a sender submit events. It still stays out of the repo. Because the web DSN is readable in the shipped JavaScript, the owner should set an inbound rate limit on the Sentry project to protect the quota.

## Consequences

- Debugging is harder than with full reports: no request data and no exception messages. That is deliberate.
- Frames show bundled file names and line numbers. Readable web stack traces would need source maps uploaded with an auth token at build time. Not done; revisit only if needed.
- The browser SDK adds about 100 KB to the bundle when built.
- The free-tier quota can run out; Sentry then drops events and the app is unaffected.
- Reports go to Sentry's servers. The owner chooses the data region when creating the organisation.
- A `before_send` bug could leak data, so both scrubbers have tests with fake secrets.

## Provenance

The Sentry setup in steps 1 and 2 below (project creation, rate limits and the setup-check event) was run from Claude, outside the session that wrote the code, and is not logged in that session. The owner confirmed on 2026-10-28 that it was run from Claude and chose to keep it as is. The commits that record it (`90e1fcb`, `ca61ba4`) carry the owner's git identity. The session that wrote the code did not run these steps and cannot verify them. The state of the Sentry projects, their rate limits and the test issue has not been checked from this repository.

## Owner steps

1. Done 2026-10-28 (run from Claude, at the owner's request; see Provenance): projects `zeekr-companion-api` (FastAPI) and `zeekr-companion-web` (React) created under team `unlimited-limited`.
2. Done 2026-10-28 (run from Claude, see Provenance): inbound rate limit of 50 events per hour on each project's default key.
   A setup check sent one test exception from the API scrubber to `zeekr-companion-api` from the owner's Mac (environment `setup-check`); it arrived as issue `ZEEKR-COMPANION-API-1` titled only `RuntimeError`, with the message stripped.
3. Put the API DSN in the host `infra/.env` as `SENTRY_DSN_API`, recreate the API container.
4. Build the web client on the Mac with `VITE_SENTRY_DSN` set, copy `dist` to the host as usual.
5. After deploying, trigger a test error and confirm it arrives with no request data or message.
   - **API (2026-10-30, owner-run, owner-reported):** the host `api` container started the SDK (`init_sentry` returned `True`, so `SENTRY_DSN_API` reached it) and sent one `RuntimeError` in environment `deploy-check`. `sentry_sdk.flush()` printed `None`; the agent had expected `True` and did not check what `flush` returns. The owner then re-ran the script with the event ID printed (the agent had not checked that `capture_exception()` returns it) and reported that the event ID matched the event in `zeekr-companion-api`, and that the canary message, user, headers, cookies and breadcrumbs were absent. **Verified (owner-reported).** The event was sent by a one-off script in the container, not by the running server, so it proves the DSN, the `egress` network and the scrubber, not the live request path.
   - **Web (2026-10-30, owner-run, owner-reported):** the first web build had no DSN (a `grep` of `dist` for the ingest host found nothing; no `envelope` request appeared). The owner rebuilt on the Mac with `VITE_SENTRY_DSN` set in the shell only (nothing written to the repo), copied `dist` to the host and cleared the service worker. A console-thrown error produced an `envelope` request that returned 200, and the issue in `zeekr-companion-web` shows the exception type and stack frames. The owner later reported that the canary message, user, headers and breadcrumbs were absent. **Verified (owner-reported).** Not checked: web source maps (not uploaded by design, so frames show bundled file names).

## Amendment (owner decision, 2026-12-14): error reporting removed

The owner removed error reporting for both the API and the web client. The code, the tests, the settings (`SENTRY_DSN_API`, `VITE_SENTRY_DSN`, `sentry_dsn`, `sentry_environment`), the build argument, the third-party entries for `sentry-sdk` and `@sentry/browser`, and the `https://*.sentry.io` allowance in the web CSP are gone. The CSP is now `connect-src 'self'`. The car's Sentry mode (ADR-010 and ADR-011) is a different feature and is unchanged.

- **Owner to do. Done 2026-12-16 (owner-reported in chat; nothing shown to the agent).** Remove `SENTRY_DSN_API` and `VITE_SENTRY_DSN` from the host `infra/.env` if set, and delete the two projects (or revoke the DSNs) in the Sentry organisation. The owner reports both: the lines are removed and the projects are deleted.
- **Deployed 2026-12-16** in `v0.9.45` with `./update.sh --restart` (owner-run, owner-reported; deploy plan). That release ships rebuilt `api` and `web` images without the SDK and the CSP allowance, and the owner reports the containers are on `v0.9.45` (2026-12-16, nothing shown to the agent), so they are gone from the running containers.
