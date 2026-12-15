# Build host checklist (open items, 2026-12-14)

What is still to be run on a glibc Ubuntu or Debian machine with Docker. The development host is Alpine (musl): Playwright does not support it, and the Docker builds and `gitleaks` were not run there. Owner-run. Nothing here has been run yet.

Commands come from `docs/testing/test-strategy.md`, `.github/workflows/trivy.yml`, `infra/smoke.sh` and `apps/web/README.md`. A command marked **proposed** is not in the repo: check it before you run it.

## State at the time of writing

- Code: pushed to `origin/main` on 2026-12-14 (`af04325..3d964e1`), including `d7250b2`, `96feff3`, `87a663a`, `5fc1e4d` and the commit that adds this file. The first two push attempts were rejected for a missing `workflow` token scope; the third was accepted. Nothing was released or deployed.
- Passed on the Alpine host with Python 3.14 and Node 26.15:
  - API: 2954 passed, 5 xfailed, coverage 96.48% (floor 95%); `ruff check`, `ruff format --check`, `mypy app` and `pip-audit` clean; `alembic upgrade head` twice (head `0024`).
  - Web: `lint`, `format:check`, `tsc --noEmit` and `build` clean; `test:coverage` passed 3 of 3 runs (881 passed, 7 expected fail; 88.9% statements, 83.7% branches, 85.9% functions, 91.8% lines); `npm audit --audit-level=high` passes (4 moderate build-time findings).
  - `packages/shared-types`: `node scripts/generate.mjs --check` reports no drift; typecheck clean.
- **Not run:** Playwright e2e, `gitleaks`, both Docker builds, `infra/smoke.sh`.
- Not run on the target Python: the repo targets 3.12+ and the API image uses `python:3.13-slim`; the tests ran on 3.14.

## 0. Push (done)

The first two attempts were rejected because the GitHub token had no `workflow` scope and `.github/workflows/release-images.yml` changed (the Sentry build arguments were removed). The third attempt was accepted, so the token now allows it. After a `git pull` on the build host, `git log origin/main..HEAD` should be empty.

GitHub reported 2 moderate Dependabot findings on the default branch (`https://github.com/patcsy88/zeekr-companion/security/dependabot`). Read on 2026-12-15 through the GitHub API: alert 9 (`minimatch`, GHSA-c859-jr93-m5j4) and alert 11 (`glob`, GHSA-c6wh-w8c3-cv3g), both dev only. They are the same chain as the 4 moderate `npm audit` findings (`vite-plugin-pwa`, `workbox-build`, `glob`, `minimatch`). Fixed by an npm override (`e367192`, pushed 2026-12-15; Dependabot marked both alerts `fixed` the same day), see `docs/third-party/web.md` (Overrides) and the 2026-12-15 entry in `docs/operations/deploy-plan.md`.

## 1. Tools on the build host

Needs Docker with Compose and buildx, `git`, `curl`, `openssl`, Node 26 (the web image uses `node:26.13-alpine`) and Python 3.12 or newer. `apps/web/e2e/stack.mjs` and `infra/smoke.sh` expect `services/api/.venv` (smoke also accepts `$PYTHON`). The repo does not say how to create it. Proposed: `python3 -m venv services/api/.venv && services/api/.venv/bin/pip install "services/api[dev]"`, then delete `services/api/build` and `services/api/zeekr_companion_api.egg-info`, which the install leaves behind.

## 2. Web end to end (Playwright)

```
cd apps/web
npm ci
npx playwright install chromium webkit
npm run e2e
```

- If Playwright reports missing system libraries, its own message names `sudo npx playwright install-deps`.
- `npm run e2e` builds the client, starts a throwaway `postgres:17-alpine` container and the real API, and runs the `chromium`, `chromium-csp` and `webkit-smoke` projects (`playwright.config.ts`).
- `chromium-csp` is the first browser check of the tightened CSP (`connect-src 'self'`, the Sentry host removed). It fails on any CSP violation.
- Report the result as it is. A failing run is not a pass.

## 3. Secret scan

Gate (`docs/testing/test-strategy.md`): from the repo root, `gitleaks detect --no-git --source . --redact`. It reads `.gitleaks.toml`. Never scan `zeekr-private-docs`.

- Install: the doc names `brew install gitleaks` (Mac). On Ubuntu or Debian, use the image pinned by digest in `docs/third-party/containers-and-ci.md` (owner decision 2026-12-15: do not install the binary natively). Its command was run on 2026-12-15 and printed `no leaks found`.
- The README marks `detect` as deprecated and hidden; the current commands are `gitleaks dir` and `gitleaks git`. `detect --no-git --source . --redact` still runs in the pinned v8.30.1 image (2026-12-15). The flags of `dir` and `git` were not checked.
- Also scan the git history. The strategy doc asks for it once a commit exists, and the repo now has more than 400 commits.
- The local `infra/.env` is git-ignored. Do not copy it to the build host.

## 4. Docker builds

From the repo root (the same paths as `trivy.yml`, line 50). The `:local` tags are proposed:

```
docker build -t zeekr-companion-api:local -f services/api/Dockerfile services/api
docker build -t zeekr-companion-web:local -f infra/web.Dockerfile .
```

- Already built on GitHub's Ubuntu runners: `trivy.yml` built both images from `3d964e1` and `620208a` (steps "Build the api image" and "Build the web image" succeeded, as did the Trivy scan and upload). That covers `anthropic==2.20.0`, `opentelemetry-*==1.46.1` and the dependency set without `sentry-sdk`, `langchain-core` and `langsmith` inside `python:3.13-slim`. The workflow does not fail on Trivy findings, and `smoke.sh` was not run, so the local builds and the smoke test are still open.
- The web build runs `npm ci`, `npm run build` and `infra/check-dist.sh` (no dotfiles or source maps in the image).
- Then run `infra/smoke.sh`. It uses a throwaway compose project and removes everything it created. It checks the proxy, and the CSP header served by `infra/Caddyfile` against `apps/web/csp.ts`.
- `infra/check-release-compose.sh` fails if `docker-compose.yml` and `docker-compose.release.yml` drift. The Sentry error-reporting build arguments were removed from both. The car's Sentry mode settings (`SENTRY_CONFIRM_WAIT_SECONDS`, `GEOFENCE_AUTO_SENTRY_ALLOWED`) stay.

## 5. Checks on a fresh install

- `pip-audit` on the environment built from `services/api/pyproject.toml` (new image dependency: `anthropic`).
- GitHub Actions on the pushed commits (read 2026-12-14 through the public API): `trivy` succeeded on `3d964e1` and `620208a`. `Semgrep` has not run on them (it runs on a schedule and on pull requests; its last run was on `af04325`, success). `release-images.yml` runs only on a `vN.N.N` tag.
- Not readable without a token: the Trivy findings in the Security tab. Read them there. The 2 Dependabot alerts are the 4 moderate `npm audit` findings (`vite-plugin-pwa`, `workbox-build`, `glob`, `minimatch`); see section 0. The fix `npm audit fix --force` suggests (`workbox-build@7.3.0`) conflicts with the pinned `workbox-build` 7.4.1 and was not applied; an npm override is used instead.
- Optional, costs Anthropic credit, ask first: one `python -m app.cli.model_check` run against the new image, with `LITELLM_TRACING_KEY` set. A good run prints `Tracing: on.`, `Trace flushed to Lens: yes.` and a `trace_id=` line (`app/cli/model_check.py`, lines 49 to 61); the Lens receipt (`POST /v1/traces/receipt`, with the real `trace_id` and span ids) must return `received: true`.

## 6. Housekeeping (owner)

- Host `infra/.env`: remove `SENTRY_DSN_API` and `VITE_SENTRY_DSN` if set. Add `LITELLM_TRACING_KEY`, a dedicated Lens tracing key, never a model or admin key.
- Delete or revoke the two Sentry projects (org `unlimited-limited`, EU region).
- Revoke the old LangSmith key. Delete `infra/.env.bak` on the development host: it still holds that key.
- Older commits (including `d7250b2`) still mention LangSmith. Removing it from history needs a rewrite, which was not approved.

## 7. Approval gates

A release (tag `vN.N.N`) and a deploy to the host need the owner's approval. The deployed host runs the old build (LangSmith and Sentry) until then, and it stays on the old CSP until the new `web` image is installed.
