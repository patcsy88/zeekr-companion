# Deploy and configure Zeekr Companion

How to run the whole app from three Docker containers on one Ubuntu host. Placeholders only: the real host name, addresses, tailnet name, keys and passwords never go in this repo.

Related: `infra/README.md` (stack details and the Tailscale runbook), `infra/backup/RESTORE.md` (backup and restore), `docs/operations/deploy-plan.md` (the deploy record).

## What runs

| Container | Image                                | What it does                                                                                               | Published port                                         |
| --------- | ------------------------------------ | ---------------------------------------------------------------------------------------------------------- | ------------------------------------------------------ |
| `db`      | `postgres:17-alpine`                 | PostgreSQL. Data lives in the `pgdata` volume.                                                             | none                                                   |
| `api`     | built from `services/api/Dockerfile` | FastAPI. Runs the database migrations each time it starts.                                                 | none                                                   |
| `web`     | built from `infra/web.Dockerfile`    | Caddy. The web client is built inside the image and baked in. It forwards `/api/*` and `/health` to `api`. | `WEB_BIND_ADDRESS:WEB_PORT` (default `127.0.0.1:8080`) |

Everything is in `infra/docker-compose.yml`. Nothing is mounted from the host except the named volumes. There is nothing to build or copy by hand any more: `docker compose up --build` builds the client too.

## Two ways to install

- **From a clone (what the owner's host runs today):** sections 2 to 10 below. It builds the images on the host.
- **From published images, one file (ADR-012):** the section "Install from published images" at the end. It needs no clone and no build.

## 1. Prerequisites

- Ubuntu Server 24.04 LTS with Docker Engine and the Compose plugin (ADR-004). Check with `docker compose version`.
- Internet access from the host while building. The build pulls base images (`node`, `python`, `caddy`, `postgres`) and runs `npm ci` and `pip install`, so it reaches the npm and PyPI registries. Running the stack afterwards needs no internet, except for the optional features below.
- Disk and memory for a Node build. How much the host needs has **not been measured**; if the build is killed, check `dmesg` for an out-of-memory kill.
- The port in `WEB_PORT` (default 8080) free on the host.

## 2. Get the code

```
git clone <repository-url> zeekr-companion
cd zeekr-companion/infra
```

## 3. Configure

```
cp .env.example .env
python3 -c "import secrets; print(secrets.token_urlsafe(24))"   # POSTGRES_PASSWORD
python3 -c "import secrets; print(secrets.token_urlsafe(48))"   # TOKEN_SECRET
```

**Shortcut:** from `infra/`, run `./install.sh --init` (a bare `./install.sh` only prints the help). It creates `.env` from `.env.example` with fresh random values for `POSTGRES_PASSWORD` and `TOKEN_SECRET`, never prints them, sets the file to mode 600, and refuses to run if `.env` already exists (a new database password would lock the API out of an existing database). Add `--start` to run `docker compose up -d --wait` straight after. The two commands above do the same by hand.

**After install:** `install.sh` has four maintenance flags. Each runs alone (combining one with another flag, `--init`, `--version` or `--start` is refused with the help), needs `.env`, a working Docker and a terminal, and skips the `.env`-exists refusal, the CPU check and the release lookup. With no terminal it prints what to run by hand and exits 1.

| Flag                 | What it does                                                                                                                                                                                                                                                                                                                                                                 |
| -------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--user-reset`       | Needs `api` running. Runs `set_owner`: creates the owner login or resets its username and password (you type both; there is no default login). Up to 3 tries; exit 0 on success, 1 otherwise.                                                                                                                                                                                |
| `--mfa-on`           | Needs `api` running and an owner login (if there is none, run `--user-reset` first). Asks `[y/n]`, then runs `set_mfa`, which sets up or replaces two-step sign-in. The QR code, key and recovery codes go to your terminal only.                                                                                                                                            |
| `--mfa-off`          | Needs `api` running. Asks `[y/n]`, then runs `set_mfa --off`; the password alone signs in again.                                                                                                                                                                                                                                                                             |
| `--deploy-tailscale` | Does not need `api`. Shows the current `TS_HOSTNAME` if there is one and asks `[y/n]` to change it (a second name also goes into the public logs, and the first stays there). Asks for a name with the same rules as step 4 (3 tries, then a confirmation), rewrites `.env` (mode 600) and runs `docker compose up -d` without `--wait`. The Tailscale login stays with you. |

Paste the two values into `infra/.env`. `.env` is gitignored. Never paste it, or any value from it, into chat, a ticket or the repo. Compose refuses to start while either is empty.

### Settings

Required:

| Setting             | Meaning                                                                                                 |
| ------------------- | ------------------------------------------------------------------------------------------------------- |
| `POSTGRES_PASSWORD` | Database password. Avoid `@`, `/`, `:` and `%`, because it goes into a URL.                             |
| `TOKEN_SECRET`      | Signs access tokens. At least 32 characters, not a placeholder. Changing it signs everyone out at once. |

Access:

| Setting                      | Default                          | Meaning                                                                                                                                                                                                                                                                                                                                                      |
| ---------------------------- | -------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `WEB_BIND_ADDRESS`           | `127.0.0.1`                      | The address the web port is published on. Keep loopback unless you deliberately want other devices on your private network to reach the app over plain HTTP. There is no firewall in this stack and the password and token cross the network unencrypted, so never use `0.0.0.0` on a network you do not control, and never expose the port to the internet. |
| `WEB_PORT`                   | `8080`                           | The published port.                                                                                                                                                                                                                                                                                                                                          |
| `WEB_HSTS`                   | `off`                            | `on` adds `Strict-Transport-Security`. Turn it on only once the site is served over HTTPS.                                                                                                                                                                                                                                                                   |
| `CORS_ALLOWED_ORIGINS`       | empty                            | Not needed: the client is served from the same origin.                                                                                                                                                                                                                                                                                                       |
| `WEB_SUBNET`, `WEB_PROXY_IP` | `172.28.77.0/24`, `172.28.77.10` | A fixed network the API trusts for the client address. Change both together only if the subnet clashes with another Docker network.                                                                                                                                                                                                                          |

Optional, all off by default:

| Setting                                                                                                                           | Meaning                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| --------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `SENTRY_DSN_API`                                                                                                                  | API error reporting (ADR-007). Empty sends nothing.                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `VITE_SENTRY_DSN`                                                                                                                 | Browser error reporting. Read **when the web image is built**, so changing it needs `docker compose build web` and then `docker compose up -d`.                                                                                                                                                                                                                                                                                                                                    |
| `ADVISORY_MODEL_ENABLED`, `ADVISORY_MODEL_ID`, `ADVISORY_MONTHLY_CALL_LIMIT`, `ANTHROPIC_API_KEY`, `ADVISORY_MODEL_BASE_URL`      | Advisory explanations from a hosted model (ADR-008). Set the monthly spend cap in the provider console first. Only derived numbers and dates are sent.                                                                                                                                                                                                                                                                                                                             |
| `ADVISORY_TRACING_ENABLED`, `LITELLM_TRACING_KEY`, `LENS_TRACES_ENDPOINT`, `ADVISORY_AGENT_NAME`, `ADVISORY_AGENT_ENVIRONMENT` | Optional Lens tracing (replaces LangSmith, 2026-12-14). Each trace holds the prompt (derived numbers and dates only), the reply and token counts; no keys or model endpoint address. `LITELLM_TRACING_KEY` is a dedicated Lens tracing key (Lens Home > Set up manually > Create tracing key), never a model or Lens admin key. `LENS_TRACES_ENDPOINT` is the OTLP/HTTP address ending in `/v1/traces` and must be reachable from the api container. The agent name and environment default to `zeekr-companion` and `production`. |
| `ZEEKR_LIVE_ENABLED` and the nine `ZEEKR_*` values                                                                                | Live, read-only readings from a **second** Zeekr account the car is shared to (ADR-009). When enabled, every value must be set or the API refuses to start. `ZEEKR_LIVE_INTERVAL_MINUTES` (minimum 5) and `SENTRY_CONFIRM_WAIT_SECONDS` (5 to 30) tune it.                                                                                                                                                                                                                         |
| `GEOFENCE_ENABLED` and the `GEOFENCE_*` values                                                                                    | The away-from-home alert. Needs the live readings. Set `GEOFENCE_HOME_QUERY` or both `GEOFENCE_HOME_LAT` and `GEOFENCE_HOME_LON`. Optional second place: `GEOFENCE_OFFICE_QUERY` or both `GEOFENCE_OFFICE_LAT` and `GEOFENCE_OFFICE_LON`, with `GEOFENCE_OFFICE_RADIUS_KM` (default 2); inside it there is no alert and no automatic Sentry on. Radius, office radius, interval and stale limit can also be changed on the Geofence tab, and a saved value there wins over `.env`. |
| `GEOFENCE_AUTO_SENTRY_ALLOWED`                                                                                                    | Second lock for automatic Sentry on (ADR-011). Keep `false` until the geofence alert has been proven on a real stay.                                                                                                                                                                                                                                                                                                                                                               |
| `VAPID_PRIVATE_KEY`, `VAPID_PUBLIC_KEY`, `VAPID_SUBJECT`                                                                          | Phone alerts for the geofence alert and the automatic Sentry send (ADR-014). On only when all three are set. How to make them: "Optional: alerts on your iPhone" below. Host `.env` only.                                                                                                                                                                                                                                                                                          |

Leave the optional features off for a first start. Turn each on later, one at a time, and restart the API (`docker compose up -d`).

## 4. First start

```
cd infra
docker compose up -d --build --wait
```

The first build takes several minutes. `--wait` returns when all three containers are healthy. If your user is not in the `docker` group, put `sudo` in front of each `docker` command.

Create the owner login (it prompts for a username and a password of at least 12 characters, typed twice):

```
docker compose exec api python -m app.cli.set_owner
```

The same command resets a forgotten password. It takes effect at the next sign-in. Until it has run, every sign-in returns 401.

### Optional: a code from an authenticator app at sign-in (ADR-013)

Needs the owner login from above. Run it in a private terminal on the host, not in a shared session:

```
docker compose exec api python -m app.cli.set_mfa
```

It draws a QR code in the terminal, prints the same key as text, and asks for the 6-digit code now shown in the app (Google Authenticator or any app that reads time-based codes). It saves nothing until that code is right. It then prints 8 recovery codes once. Write them down and keep them off the phone. The QR code, the key and the recovery codes are secrets: do not paste them into chat, a ticket or a saved log.

Once it is on, every sign-in needs the password and a code, with no trusted devices. A recovery code works once, in place of the app code. On the sign-in screen the app code goes into six digit boxes; tap "Use a recovery code" to type a recovery code instead. To replace the setup (new key, new recovery codes), run the command again. To turn it off, for example if the phone is lost and the recovery codes are gone:

```
docker compose exec api python -m app.cli.set_mfa --off
```

Codes depend on the host clock being right to within about 30 seconds; check that the host clock is synchronised. Sessions already signed in stay valid for up to an hour. To end them at once, change `TOKEN_SECRET` and run `docker compose up -d`. From the release that adds migration `0024`, the authenticator secret is encrypted with a key derived from `TOKEN_SECRET`, so changing it also stops the authenticator code working: sign in with a recovery code, then run `set_mfa` again. The update that adds this runs a database migration (`0016`; `0024` later encrypts the secret, so take a fresh encrypted export first as well), so take a fresh encrypted export first (section 7). The `segno` QR library is installed into the `api` image by the normal build; there is nothing extra to install.

### Optional: alerts on your iPhone (ADR-014)

One notification for each new geofence alert, with a fixed text and no place in it. Up to 5 phones. Push goes through your phone maker's push service, which is not self-hosted, so a notification can arrive late or not at all. Do not rely on it as the only warning.

1. **Make the keys on the host.** The repo has no key command, so this one is **proposed, not found in the repo**. The Python it runs was tried in the current `api` image with `docker run --entrypoint python`; the `docker compose run` form was not run. It prints two lines. Treat the first as a password:

```
cd infra
docker compose run --rm --no-deps --entrypoint python api -c 'import base64 as a;from cryptography.hazmat.primitives import serialization as s;from py_vapid import Vapid02 as V;b=lambda x:a.urlsafe_b64encode(x).rstrip(b"=").decode();v=V();v.generate_keys();print("VAPID_PRIVATE_KEY="+b(v.private_key.private_bytes(s.Encoding.DER,s.PrivateFormat.PKCS8,s.NoEncryption())));print("VAPID_PUBLIC_KEY="+b(v.public_key.public_bytes(s.Encoding.X962,s.PublicFormat.UncompressedPoint)))'
```

2. **Put them in the host `.env`.** Paste the two lines as printed, and add `VAPID_SUBJECT=mailto:` followed by a contact address you control. Keep all three in the host `.env` only: never commit them, paste them into chat or save them in a log. The private key is one long line with no spaces or quotes.
3. **Restart the API:** `docker compose up -d --wait`. Until all three are set, Setup, Notifications says alerts are not set up on the host.
4. **On each iPhone** (iOS 16.4 or later): open the app in Safari, Share, Add to Home Screen, then open it **from the Home Screen icon**. Web push does not work in a Safari tab. Open the Setup tab, then Notifications, tap **Turn on alerts**, allow notifications, then tap **Send a test**.

Changing `VAPID_PUBLIC_KEY` later makes every phone turn alerts on again. A phone is removed automatically when the push service says it is gone, or after 5 failed sends in a row. The update that adds this runs a database migration (`0019`), so take a fresh encrypted export first (section 7). **Verified (owner-reported, 2026-11-21):** on an iPhone, Turn on alerts and Send a test worked, and the test notification arrived, using keys made with the command above. **Not verified:** a live geofence alert or automatic-send notification, and how late a notification can arrive.

If Turn on alerts shows "The string contains invalid characters", the `VAPID_PUBLIC_KEY` line in the host `.env` has a stray character (a space, a line break, a quote or one extra letter). A good key is 87 characters of `A-Z a-z 0-9 - _`. This read-only check is **proposed, not found in the repo**; it prints a length and a verdict, never the key: `grep '^VAPID_PUBLIC_KEY=' .env | cut -d= -f2- | awk '{print length($0), ($0 ~ /^[A-Za-z0-9_-]+$/ ? "valid characters" : "INVALID characters")}'`. Fix the line, then `docker compose up -d --wait`.

### Optional: notification rules (ADR-015)

Rules send one notification when the car's readings match, for example parked with the engine off and away from home, or the battery below 20%. A rule's message is either the fixed Central locking text the rule's own name, or the matched readings such as `Battery 18% (below 20%)` (both go to the saved phones through the phone maker's push service and can show on the lock screen, so keep places and plates out of the rule name). It never holds a place, and rules never send a command to the car. Up to 5 rules, set up under Setup, Notifications, Rules.

- **Needs alerts first.** Rules use the phones saved in the alerts section above. Without them the screen says nothing will be sent.
- **Needs live readings on.** The check runs on the same interval as live readings (5 minutes by default) and makes no extra call to the car's service. Location rules use the home and office points from the Geofence tab.
- **Migration.** The update that adds rules runs database migrations (`0021`, then `0022` and `0023` for the message choice), so take a fresh encrypted export first (section 7). `infra/update.sh` detects a migration and asks again before it goes on.
- **Labels are unverified.** The status, engine and gear names come from a public integration and are not yet confirmed on this car (`docs/architecture/vehicle-status-codes.md`). The screen marks them "unverified".
- **Verified:** the automated tests only. **Not verified:** a rule push on a real car and phone, how late it arrives, the engine status spelling on the car, and the screen on a real iPhone.

## 5. Check it

```
curl -s http://127.0.0.1:8080/health          # {"status":"ok"}
docker compose ps                              # db, api and web: healthy
docker compose exec api alembic current        # prints the newest revision, marked (head)
docker port zeekr-companion-web-1              # the address and port you set
```

Then open `http://<host-address>:<WEB_PORT>` in a browser and sign in. If `WEB_BIND_ADDRESS` is still loopback, that works from the host only.

Optional full check from a development machine with the repo checked out: `infra/smoke.sh` starts a throwaway copy of the stack (own project name, own secrets, removed afterwards) and tests routing, headers, the body cap, network isolation and the login rate limit. It never touches the real stack or its data.

## 6. Reach it from a phone

Over plain HTTP, Safari on iPhone will open the app but gives no service worker, so no offline shell and no install to the Home Screen. For that you need HTTPS. The runbook for private HTTPS is in `infra/README.md`, "Owner runbook: private HTTPS with the Tailscale sidecar" (owner choice 2026-11-08, ADR-003 amendment). It is an optional `tailscale` service in the same compose file, switched on with `COMPOSE_PROFILES=tailscale` in `.env`; nothing is installed on the host. It **has not been run** on the owner's host or the Pi, so treat that runbook as unverified.

## 7. Update

1. If the new version has a database migration, take a fresh encrypted export first. Migrations run automatically when `api` starts, and the export is the rollback point. How to take and check one is in `infra/backup/RESTORE.md`, section "Off-machine backup". A change with no migration does not need one.
2. `git pull`
3. `cd infra && docker compose up -d --build --wait`
4. Check `/health`, `docker compose ps` and `docker compose exec api alembic current`.

This rebuilds `api` and `web` from the new code. `db` is left running and its data is kept. The old steps of building the client on a Mac, running `check-dist.sh` and copying it with `rsync` are no longer needed: the image build runs `infra/check-dist.sh` itself and fails if the build has no `index.html`, or has dotfiles or source maps.

## 8. Back up

The only backup is an encrypted copy pulled to the owner's Mac (owner decision 2026-10-27). The setup and the scripts are in `infra/backup/RESTORE.md`. A backup that was never restored is not a backup: run the restore check before relying on it.

## 9. Stop and roll back

- Stop, keep the data: `docker compose down`.
- Back to the previous version: `docker compose down`, check out the previous commit, `docker compose up -d --build --wait`. A migration is not undone this way. Use the pre-update export, restored into a throwaway database first (`infra/backup/RESTORE.md`).
- Never run `docker compose down -v`, `docker volume prune` or `docker volume rm zeekr-companion_pgdata` unless you mean to delete all the data.

## 10. Moving a host that used the old web setup

The old `web` container mounted `infra/Caddyfile`, `infra/snippets` and a `WEB_DIST_DIR` folder. The new compose file bakes all three into an image.

- Run the usual update (section 7). Compose recreates `web` from the new image. `api` and `db`, the volumes and the port are unchanged.
- A leftover `WEB_DIST_DIR` line in `.env` is ignored. You may delete it.
- The `dist` folder you used to copy to the host is no longer read. You may delete it.
- `WEB_BIND_ADDRESS`, `WEB_PORT` and `WEB_HSTS` keep their meaning.

## Install from published images (one file, ADR-012)

Images are published for every release from `v0.1.0`; the newest is `v0.1.10`. Use a released tag; there is no `latest`. What has and has not been checked is at the end of this section.

Needs a host with Docker Engine and the Compose plugin, on **x86_64** or **aarch64** (the images are `linux/amd64` and `linux/arm64` from the first release after 2026-11-07; releases up to `v0.1.3` are `linux/amd64` only). Check with `uname -m`. A 32-bit ARM system (`armv7l`) is not supported. On a Raspberry Pi 3 (1 GB of memory, not tested), use these published images; building there with `--build` is very slow and may run out of memory. A Raspberry Pi 3 Model B or newer does not need the low-memory overlay (owner decision 2026-11-15). Only a Raspberry Pi Zero 2 W does: see "On a 512 MB host" below.

1. Make a folder and download four files into it from the repository: `infra/docker-compose.release.yml` (save it as `docker-compose.yml`), `infra/.env.example`, `infra/install.sh` and `infra/update.sh` (then `chmod +x install.sh update.sh`). Download the raw files, not GitHub's web page for them: a saved web page makes the script fail with `syntax error near unexpected token` on `<!DOCTYPE html>`. For example `curl -fsSL -o install.sh https://raw.githubusercontent.com/patcsy88/zeekr-companion/<release tag>/infra/install.sh` (`-f` makes curl fail on a 404 instead of saving the error page), and the same for the other three files (`docker-compose.release.yml` saved with `-o docker-compose.yml`). Check with `head -c 80 install.sh`: it should start `#!/usr/bin/env bash`. To see which release a script comes from, run `./install.sh --script-version` (or `./update.sh --script-version`); each script also prints its version as its first line, and adds a note with a `curl` line when the newest release is newer than the script.
2. Run `./install.sh --version v0.1.0` (use the released tag you want). If you give `--init` instead of `--version`, it reads the newest release tag from GitHub, shows it and asks `[y/n]`; only `y` goes on, and with no terminal or no network it stops and asks for `--version`. Before that it prints the system (distro from `/etc/os-release`, and `uname -m`) and checks that `docker`, `docker compose` and `docker compose up --wait` work, and that your user can reach the Docker daemon. A release install on a CPU other than x86_64 or aarch64 stops it with nothing changed. On Debian 12 and 13 and Ubuntu LTS 22.04, 24.04 and 26.04 it checks everything first, then prints one numbered plan of exact commands for what is missing, filled in with the host's release codename, CPU and your user name: (1) `su --login`, `apt install sudo` and `adduser <user> sudo` when sudo is missing or you may not use it (Debian Wiki, "sudo"); (2) `curl`, `ca-certificates` and `openssl` when absent; (3) removal of the distribution's own conflicting Docker packages when they are installed, then Docker's apt repository and `docker-ce`, `docker-ce-cli`, `containerd.io`, `docker-buildx-plugin` and `docker-compose-plugin` (Docker's install pages for Debian and Ubuntu); (4) `systemctl start docker` when the service is stopped; (5) `groupadd --force docker` and `usermod -aG docker <user>` when you are not in the `docker` group (Docker's Linux post-install page), with a note that the group gives root-level access. As root the `sudo ` prefix is dropped. It notes when `ufw` is active, because ports Docker publishes bypass it. After a missing tool or Docker it exits 1, and you run the commands, then the same `./install.sh` command again. On Alpine 3.24 and 3.25 the plan uses `su -`, `apk add sudo`, a `%wheel` line in `/etc/sudoers.d/wheel` checked with `visudo -c`, and `addgroup <user> wheel`; the community repository line in `/etc/apk/repositories` when it is switched off; `apk add docker docker-openrc docker-cli-compose`, `rc-update add docker boot`, `service docker start`; and `addgroup <user> docker` (package names checked against Alpine's package index; the service steps come from a third-party guide, labelled in the plan, and are not tried on a real Alpine host). The scripts start with a POSIX `sh` guard: with no `bash` (a bare Alpine) they print `su -`, `apk add bash`, `exit` and stop. On any other system, including Debian and Ubuntu derivatives such as Linux Mint and non-LTS Ubuntu releases, it prints only Docker's install guide link. It never runs `sudo` or installs anything itself. If the daemon is merely not reachable (stopped, or your user lacks permission), it prints the plan and still makes `.env`, but stops if you gave `--start`. `update.sh` names a missing `curl` with its `apt install` line on those same releases. It writes `.env` with random secrets and the version. Never paste `.env` anywhere, and keep a private copy.
3. `docker compose up -d --wait`. It pulls the images, so there is no build and no `npm ci`. **Shortcut:** `./install.sh --version <tag> --start` does steps 2 to 4. After writing `.env` it runs this command with a wait of `WAIT_SECONDS` (default 180, minimum 30). Compose gives up as soon as `api` reports unhealthy, so on a slow host the script keeps watching `api` (printing its state every 5 seconds), then runs `up` again. If `api` never gets healthy it prints `docker compose ps`, says to look at `docker compose logs --tail 50 api`, keeps `.env` and exits 1 (do not run `install.sh` again: it refuses while `.env` exists). Without `--start` it only makes `.env` and prints the next commands. With `--start` and no terminal it starts the stack and prints the step 4 commands for you to run.
4. Create the owner login: `docker compose exec api python -m app.cli.set_owner`. (With `--start`, `install.sh` runs this for you; you type the username and password. There is no default login, by design (ADR-006), and the script never makes up or prints a password. If it fails, for example because the two passwords differ, the script asks `Try again? [y/n]` (up to 3 tries). If you stop or the third try fails, it does not exit: it skips the MFA question (MFA needs an owner), still offers Tailscale, runs `docker compose ps`, prints the `set_owner` and `set_mfa` commands still to run, says you cannot sign in yet, and exits 0. After it, the script asks `[y/n]` about the next step and runs `set_mfa` only on `y`; the QR code, key and recovery codes go to your terminal only, so use a private one. If `set_mfa` fails, nothing is saved. Last, it asks `[y/n]` about the optional Tailscale sidecar (private HTTPS, needed for the iPhone service worker and Home Screen install). On `y` it warns that the machine name goes into public Certificate Transparency logs for good, asks for the name, lowercases it, refuses one that contains `zeekr` (the only rule it can check; a personal name, plate or city it cannot detect), one that is empty, or one with characters other than letters, digits and hyphens, says why and asks for another name (3 tries in all, then Tailscale is skipped), and asks you to confirm the name; answering `n` at that confirmation skips Tailscale. It then sets `COMPOSE_PROFILES=tailscale` and `TS_HOSTNAME=<name>` in `.env` (mode 600, `TS_AUTHKEY` left empty) and runs `docker compose up -d` without `--wait`, because the container stays unhealthy until you log in. You then run `docker compose logs tailscale`, open the login link in a browser signed in to your Tailscale account (do not paste it anywhere; if it stops working the container has restarted and printed a new one, so use the newest in `docker compose logs --tail 20 tailscale`) and run `docker compose up -d --wait`; the rest is `infra/README.md`, "Owner runbook: private HTTPS with the Tailscale sidecar", from step 5. Any other answer skips it.) Optional second step: `docker compose exec api python -m app.cli.set_mfa` (see section 4).
5. Check it as in section 5.
6. To update: first download `infra/docker-compose.release.yml` for the new tag and save it over your `docker-compose.yml` (the compose file can change between releases, for example a new service, image or setting). Keep your `.env`. Then change `ZEEKR_VERSION` to the new tag, `docker compose pull` and `docker compose up -d --wait`. To go back, restore the old compose file and set the old tag. A migration runs when `api` starts, so take a fresh encrypted export first when the release notes mention one (section 7). If you keep the low-memory overlay, also refresh `docker-compose.lowmem.yml` the same way.

   **Shortcut:** `./update.sh --restart` in the same folder does this step for you (a bare `./update.sh` only prints the help, and there is no flag to pick a version: it always goes to the newest release). It shows the version in `.env`, the version the `api` and `web` containers run, the newest release tag on GitHub, the releases in between and whether any of them adds a database migration. It then lists the settings `.env.example` gained between the version you run and the newest release (names only, with whether your `.env` has a line for each, plus the example's own comments; it never reads out a value of yours and never edits `.env`). `./update.sh --check-env` shows just that list and changes nothing. On `y` it also saves the newest `.env.example` next to `.env`, and keeps a different old one as `.env.example.<old tag>`, so you can open it (or `diff` the two) and copy any new setting name into `.env` yourself. `install.sh --init` does the same download when `.env.example` is missing on a release install, so the file no longer has to be fetched by hand. It then asks `[y/n]`; only `y` changes anything, any other answer exits. If there is a migration (or GitHub does not answer), it asks a second time whether a fresh encrypted export was taken. On `y` it pulls both images first, drawing a small braille bar such as `api v0.9.14 (1 of 2) [⣿⣿⣤⣀⣀⣀]` that fills as the image's layers finish (it counts layers, not bytes, so one big layer can hold it still for a while; stopping with nothing changed, and printing Docker's error, if a pull fails or an image is missing). `BAR_WIDTH` (default 6, 4 to 40) sets its width; the braille characters need a terminal font that has them. If the output is not a terminal, it prints one line per change instead of redrawing. It then downloads and checks the new compose file, keeps the old one as `docker-compose.yml.<old tag>` (and `docker-compose.lowmem.yml.<old tag>` if you have the overlay), changes only the `ZEEKR_VERSION` line in `.env`, then runs `docker compose up -d --wait` and `docker compose ps`. It waits up to `WAIT_SECONDS` (default 180, minimum 30) for the containers to be healthy. Compose stops waiting as soon as `api` reports unhealthy, so on a slow host such as a Raspberry Pi the script keeps watching `api` (printing its state every 5 seconds) until it is healthy or the time is up, then starts the rest. Change the number at the top of `update.sh`, or for one run: `WAIT_SECONDS=300 ./update.sh --restart`. If the time runs out it exits with an error and says what state `api` is in; check `docker compose logs --tail 50 api`, because a longer wait does not help if `api` is failing. There is no look-only mode: answer `n` to the first question and nothing changes. It refuses to go to a version older than the running one, and it cannot check that you really took the export it asks about. It never prints `.env` and never removes containers, volumes or images. To go back, copy `docker-compose.yml.<old tag>` over `docker-compose.yml`, set the old tag in `.env` and run `docker compose up -d --wait`; a migration that already ran is not undone that way. A host installed before this script existed can download `infra/update.sh` into its folder and `chmod +x update.sh`.

Browser error reporting (`VITE_SENTRY_DSN`) is **off** in the published web image. To have it, install from a clone.

### On a 512 MB host (Raspberry Pi Zero 2 W)

This section and `infra/docker-compose.lowmem.yml` are only for a Raspberry Pi Zero 2 W. A Raspberry Pi 3 Model B or newer does not need them: install from images as above, without the overlay (owner decision 2026-11-15).

The measured figures below come from the `arm64` images on the development Mac, with all containers sharing one memory limit and swap off (ADR-006 amendment 2026-11-09). What the owner reported from a real Pi is under "Reported on a Pi Zero 2 W" at the end of this section.

- **Release:** the first release **after `v0.1.11`**. Older API images ignore `PASSWORD_HASH_CONCURRENCY`, so a burst of sign-ins can still run them out of memory.
- **System:** a 64-bit OS. `uname -m` must print `aarch64`; `armv7l` (32-bit) is not supported. A Lite (no desktop) image leaves the most memory.
- **Install from images only**, as above. Never `--build` on the Pi.
- **Swap or zram is required.** The containers need about 288 MB at peak, and the OS and Docker need some of the 512 MB too (not measured). Check with `free -m`: the `Swap:` line must not be 0. How to set up swap or zram depends on the OS release; the repository does not give the commands.
- **Memory limits must work.** Run `docker info`. If it warns `No memory limit support`, the kernel has the memory cgroup off and the limits below are ignored. Turn it on as your OS's documentation says, then reboot.

Turn on the low-memory overlay:

1. Download `infra/docker-compose.lowmem.yml` into the same folder as `docker-compose.yml`.
2. Add this line to `.env`: `COMPOSE_FILE=docker-compose.yml:docker-compose.lowmem.yml`
3. `docker compose up -d --wait`. Every later `docker compose` command in that folder uses both files.
4. Check: `docker compose exec api printenv PASSWORD_HASH_CONCURRENCY` prints `1`.

What the overlay does (`infra/docker-compose.lowmem.yml`):

| Container   | Change                                   | Limit  | Measured                                                        |
| ----------- | ---------------------------------------- | ------ | --------------------------------------------------------------- |
| `db`        | small buffers, no parallel query workers | 96 MB  | about 44 MB peak                                                |
| `api`       | one password check at a time             | 288 MB | about 90 MB idle, about 220 MB during a sign-in                 |
| `web`       | none                                     | 64 MB  | about 31 MB peak                                                |
| `tailscale` | none                                     | 96 MB  | about 40 MB before tailnet sign-in; not measured once connected |

The result: with all containers sharing **288 MB**, 8 sign-ins at once and 1,500 requests all succeeded, with nothing killed. At 256 MB the API was killed. Without the overlay it needs about 400 MB. Sign-ins that arrive together now wait in line, so each one can take a few seconds longer. Nothing else in the app changes.

To turn it off, remove the `COMPOSE_FILE` line and run `docker compose up -d --wait`.

#### Reported on a Pi Zero 2 W

Owner-reported on 2026-11-09 from command output pasted in chat (not run by the agent):

- **System:** Debian 13 (trixie), `aarch64`, Docker Engine 29.9.3, Compose v5.7.0, cgroup version 2. The stack is `v0.1.12` with the overlay, Tailscale sidecar on; all four containers healthy after about an hour.
- **Only about 415 MiB is visible** (`free -m` and `docker info`), not 512 MB: the kernel and the graphics part keep the rest. About 144 MiB was available at idle.
- **Swap is zram** (`swapon --show`: `/dev/zram0`, 415 MiB), already set up on that system; about 149 MiB of it was in use at idle. zram is compressed memory, so it does not wear the SD card. Check yours with `swapon --show`; a swap file on the card works but is slower.
- **The limits took effect:** `docker stats` showed api 288 MiB, db 96 MiB, web 64 MiB and tailscale 96 MiB, and `PASSWORD_HASH_CONCURRENCY` printed `1`.
- **Idle use:** api about 22 MiB, db about 19 MiB, tailscale about 11 MiB, web about 6 MiB. These are lower than on the Mac because idle memory had moved into zram.
- **Sign-in works:** a sign-in from the iPhone (the moment the API needs about 128 MB more) took about 8 to 10 seconds. Expect that wait on this hardware; it is the password check running once, with swap in use. Afterwards no container had been killed for memory: `docker inspect` showed `restarts=0 oom=false` for api, db, web and tailscale, and `sudo dmesg | grep -iE 'out of memory|killed process'` printed nothing.

### Publishing a release (owner)

The images are built by the GitHub Actions workflow `.github/workflows/release-images.yml`. It runs only when a version tag is pushed. It never runs on a push to `main`. It uses GitHub's built-in token, so there is no secret to store.

1. Run all the quality gates on the commit to release.
2. Bump `SCRIPT_VERSION` at the top of `infra/install.sh` and `infra/update.sh`, and the `# File version:` line at the top of `infra/docker-compose.release.yml` and `infra/.env.example`, to the new tag, for example `v0.9.22`, and commit and push that. A tag cannot contain its own number, so the bump comes first. Run `infra/check-script-version.sh v0.9.22`; it fails if any of the four differs. On a host, `grep -m1 "File version" docker-compose.yml .env.example` shows which release the two downloaded files came from.
3. Tag that commit and push the tag: `git tag -a v0.9.22 -m "..."` then `git push origin v0.9.22`. The tag must look like `vN.N.N`. The workflow runs the same check first and stops before building anything if a number is wrong.
4. Watch the run on the repository's Actions page. It builds both images, checks that the web image has no dotfiles or source maps and the API image has no env or key files, and only then pushes them.
5. **First release only:** a new package starts private. On GitHub, open each of the two packages (`zeekr-companion-api` and `zeekr-companion-web`), then Package settings, and set the visibility to public. Link them to the repository if GitHub offers it. A public package can be pulled with no login.
6. On a host, test the install above.

### What is not verified for this install

Checked on 2026-11-08, from the Mac:

- The workflow ran for every tag from `v0.1.0` to `v0.1.10`, and every run succeeded.
- For `v0.1.10`, both `zeekr-companion-api` and `zeekr-companion-web` list `linux/amd64` and `linux/arm64`, and the registry hands them out without a login, so the packages are public.
- The `v0.1.10` web image holds the built client.

Not checked by the agent:

- A fresh install from these images on a clean host, following the steps above.
- An update on the owner's arm64 host. The owner reports the app working there on `v0.1.10`; the commands and their output were not shown.
- GitHub says the Container registry is "currently free" and promises a month's notice before that changes.

## What is verified and what is not

- Verified on the development machine: the compose file validates, the web image builds, the image holds the real client and no dotfiles or source maps, and `infra/smoke.sh` passes against the stack (62 checks).
- **Not run:** a fresh install on a clean Ubuntu host following this guide, a build on the owner's host (time, memory, disk), switching the owner's running host to the new web image, and any iPhone check.
