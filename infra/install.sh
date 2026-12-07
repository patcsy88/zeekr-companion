#!/bin/sh
# shellcheck shell=bash
# The guard below is plain POSIX sh, so a host without bash (a bare Alpine) gets help instead of a syntax error.
if [ -z "${BASH_VERSION:-}" ]; then
  if command -v bash >/dev/null 2>&1; then exec bash "$0" "$@"; fi
  {
    echo "$0 needs bash, and this host does not have it. Nothing was changed."
    echo "On Alpine, run these one at a time (the first needs the root password):"
    echo "su -"
    echo "apk add bash"
    echo "exit"
    echo "Then run the same command again."
  } >&2
  exit 1
fi
# First-time setup of a release install: creates .env with fresh random secrets. Run ./install.sh --help.
set -euo pipefail

SCRIPT_VERSION="v0.9.42"   # the release tag this file ships in; infra/check-script-version.sh checks it

here="$(cd "$(dirname "$0")" && pwd)"
cd "$here"

usage() {
  cat <<EOF
install.sh $SCRIPT_VERSION
First-time setup of a release install: creates .env with fresh random secrets.
Run it in the folder that holds docker-compose.yml. If .env.example is missing on a release install,
it downloads the copy for the chosen tag and saves it there.

Usage: ./install.sh <flag> [<flag>]       (first install)
       ./install.sh <maintenance flag>    (after install; one flag, nothing else)

First install:
  --init            Check the system and Docker, then write .env from .env.example with random
                    POSTGRES_PASSWORD and TOKEN_SECRET (mode 600, never printed). On a release
                    install it first shows the latest release tag and asks y/n. Starts nothing.
  --version vN.N.N  Same as --init, with ZEEKR_VERSION set to that tag and no latest-release
                    question.
  --start           Same as --init, then: docker compose up -d --wait (up to WAIT_SECONDS,
                    default 180), the owner login (you type the username and password), MFA
                    y/n, the optional Tailscale sidecar y/n, and docker compose ps.
                    Combine it with --version to fix the tag.

Maintenance (after install; needs .env, a working Docker and a terminal):
  --user-reset      Create the owner login, or reset its username and password (you type both).
                    Up to 3 tries. Needs the api container running.
  --mfa-on          Set up two-step sign-in, or replace the existing setup. Asks y/n first. The QR
                    code, key and recovery codes go to this terminal only. Needs an owner login
                    (use --user-reset first) and the api container running.
  --mfa-off         Remove two-step sign-in (the password alone signs in again). Asks y/n first.
  --deploy-tailscale
                    Set up the Tailscale sidecar for private HTTPS, or change its machine name
                    (shows the current one and asks y/n; a second name goes into the public logs).
                    Starts the container; the Tailscale login stays with you.

Other:
  --script-version  Print this script's version and exit.
  -h, --help        Show this text and exit.

Safety:
  - It refuses to run if .env already exists (the database password is fixed when the database
    volume is first created, so a new one would lock the API out of an existing database).
  - Secrets are written to .env (mode 600) and never printed.
  - There is no default login. Only --start and --user-reset run the owner-login command, and you type the
    username and password. If it fails (for example the two passwords differ) you may try up to
    3 times; after that the other steps still run (MFA is skipped, because it needs an owner),
    it prints what is still to do and exits 0. Without --start, after the stack is up, run:
      docker compose exec api python -m app.cli.set_owner
  - It never installs anything and never runs sudo. On Debian and Ubuntu it prints the exact commands
    for what is missing (sudo, curl, Docker and its Compose plugin, the docker group) for you to run.
EOF
}
start_stack() {
  local deadline=$((SECONDS + WAIT_SECONDS)) state="" cid left
  echo "Starting the containers (pulls the images; waiting up to ${WAIT_SECONDS}s for them to be healthy)..."
  if docker compose up -d --wait --wait-timeout "$WAIT_SECONDS"; then return 0; fi
  # Compose gives up as soon as api reports unhealthy; a slow host may still be starting it.
  while [ "$SECONDS" -lt "$deadline" ]; do
    cid="$(docker compose ps -q api 2>/dev/null || true)"
    state="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{end}}' "$cid" 2>/dev/null || true)"
    [ "$state" = healthy ] && break
    echo "  api: ${state:-not running} ($((deadline - SECONDS))s left)"
    sleep 5
  done
  if [ "$state" != healthy ]; then
    docker compose ps >&2
    echo "api did not become healthy. Look: docker compose logs --tail 50 api" >&2
    echo ".env is kept, so do not run install.sh again. Fix the cause, then: docker compose up -d --wait" >&2
    return 1
  fi
  left=$((deadline - SECONDS)); [ "$left" -ge 30 ] || left=30
  docker compose up -d --wait --wait-timeout "$left"
}

setup_tailscale() {
  local mode="${1:-}" reply="" name="" tmp reason="" tries=0 current=""
  ts_ok=0
  if [ "$mode" = direct ]; then
    current="$(sed -n 's/^TS_HOSTNAME=//p' .env | tail -n 1)"
    if [ -n "$current" ]; then
      echo "This install already has the Tailscale machine name \"$current\"."
      echo "A second name is published in the public Certificate Transparency logs too, and the first stays there."
      read -r -p "Change it? [y/n] " reply || reply=""
      case "$reply" in y|Y) ;; *) echo "Nothing was changed."; ts_ok=1; return 0 ;; esac
    fi
  else
    read -r -p "Set up private HTTPS with Tailscale for your phone? (optional) [y/n] " reply || reply=""
    case "$reply" in
      y|Y) ;;
      *) echo "Skipped Tailscale. Later: infra/README.md, \"Owner runbook: private HTTPS with the Tailscale sidecar\", or ./install.sh --deploy-tailscale"; return 0 ;;
    esac
  fi
  echo "The machine name is published in public Certificate Transparency logs and cannot be taken back."
  echo "Use a neutral name: no zeekr, personal name, plate or city (for example app-1)."
  while :; do
    read -r -p "Machine name: " name || name=""
    name="$(printf '%s' "$name" | tr '[:upper:]' '[:lower:]')"
    reason=""
    case "$name" in
      '') reason="No name was given." ;;
      *zeekr*) reason="\"$name\" is not allowed: the name must not contain zeekr." ;;
      *) [[ "$name" =~ ^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$ ]] \
           || reason="\"$name\" is not allowed: use only letters, digits and hyphens (1 to 63, not starting or ending with a hyphen)." ;;
    esac
    [ -n "$reason" ] || break
    echo "$reason" >&2
    tries=$((tries + 1))
    if [ "$tries" -ge 3 ]; then
      echo "Stopped after 3 tries, so Tailscale was skipped. Later: infra/README.md, \"Owner runbook: private HTTPS with the Tailscale sidecar\"." >&2
      return 0
    fi
    echo "Try another name." >&2
  done
  read -r -p "Use \"$name\"? It is permanent once issued. [y/n] " reply || reply=""
  case "$reply" in y|Y) ;; *) echo "Tailscale was skipped."; ts_ok=1; return 0 ;; esac
  tmp="$(mktemp .env.XXXXXX)"
  NAME="$name" awk '
    /^#? *COMPOSE_PROFILES=/ { if (!p) print "COMPOSE_PROFILES=tailscale"; p=1; next }
    /^TS_HOSTNAME=/          { print "TS_HOSTNAME=" ENVIRON["NAME"]; h=1; next }
    { print }
    END { if (!p) print "COMPOSE_PROFILES=tailscale"; if (!h) print "TS_HOSTNAME=" ENVIRON["NAME"] }
  ' .env > "$tmp"
  if ! { chmod 600 "$tmp" && mv "$tmp" .env; }; then
    rm -f "$tmp"
    echo "Could not update .env, so Tailscale was skipped." >&2
    return 0
  fi
  if ! docker compose up -d; then
    echo ".env now has COMPOSE_PROFILES=tailscale and TS_HOSTNAME=$name, but the container did not start." >&2
    echo "Check the error above, then run: docker compose up -d" >&2
    echo "After it starts, follow infra/README.md from step 4 (the Tailscale login)." >&2
    return 0
  fi
  ts_ok=1
  echo "The Tailscale container is starting. It stays unhealthy until you log in (this is expected):"
  echo "  1. docker compose logs tailscale     (open the login link in a browser signed in to your Tailscale account;"
  echo "     do not paste the link anywhere)"
  echo "     If the link stops working, the container has restarted and printed a new one: run docker compose logs --tail 20 tailscale and use the newest link."
  echo "  2. docker compose up -d --wait       (after logging in)"
  echo "  Then follow infra/README.md from step 5 (HTTPS address, phone check, close the plain HTTP port)."
}

owner_ok=0
ts_ok=0
mfa_state=""
create_owner() { # up to 3 tries; never ends the script, so the steps after it still run
  local attempt=1 reply=""
  echo "Create the owner login (you choose the username and password; there is no default):"
  while :; do
    if docker compose exec api python -m app.cli.set_owner; then owner_ok=1; return 0; fi
    echo "Owner login not created." >&2
    if [ "$attempt" -ge 3 ]; then echo "Stopped after 3 tries." >&2; return 0; fi
    reply=""
    read -r -p "Try again? [y/n] " reply || reply=""
    case "$reply" in y|Y) attempt=$((attempt + 1)) ;; *) return 0 ;; esac
  done
}


run_mfa_on() { # run_mfa_on <question>; sets mfa_state to ok, failed or skipped
  local reply=""
  read -r -p "$1" reply || reply=""
  case "$reply" in
    y|Y) if docker compose exec api python -m app.cli.set_mfa; then mfa_state=ok; else mfa_state=failed; fi ;;
    *) mfa_state=skipped ;;
  esac
}

maintenance() { # maintenance <flag>: the stand-alone flags for an install that already exists
  local flag="$1" cid="" state="" reply=""
  if [ ! -t 0 ]; then
    {
      echo "No terminal, so $flag cannot ask its questions. Run this yourself in a terminal:"
      case "$flag" in
        --user-reset) echo "  docker compose exec api python -m app.cli.set_owner" ;;
        --mfa-on) echo "  docker compose exec api python -m app.cli.set_mfa" ;;
        --mfa-off) echo "  docker compose exec api python -m app.cli.set_mfa --off" ;;
        --deploy-tailscale) echo "  infra/README.md, \"Owner runbook: private HTTPS with the Tailscale sidecar\"" ;;
      esac
    } >&2
    return 1
  fi
  if [ ! -f .env ]; then
    echo ".env not found in $here, so there is no install to maintain. For a first install run: ./install.sh --start" >&2
    return 1
  fi
  if ! { command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1 && docker info >/dev/null 2>&1; }; then
    echo "Docker is not usable by this user (try: docker info). Nothing was changed." >&2
    return 1
  fi
  if [ "$flag" != --deploy-tailscale ]; then
    cid="$(docker compose ps -q api 2>/dev/null || true)"
    [ -z "$cid" ] || state="$(docker inspect -f '{{.State.Status}}' "$cid" 2>/dev/null || true)"
    if [ "$state" != running ]; then
      echo "api is not running, so nothing was changed. Start it: docker compose up -d --wait" >&2
      return 1
    fi
  fi
  case "$flag" in
    --user-reset)
      create_owner
      [ "$owner_ok" -eq 1 ] ;;
    --mfa-on)
      run_mfa_on "Set up two-step sign-in? An existing setup is replaced. Use a private terminal. [y/n] "
      case "$mfa_state" in
        ok) return 0 ;;
        failed) echo "MFA not set up. Nothing was saved. If there is no owner login yet, run ./install.sh --user-reset first." >&2; return 1 ;;
        *) echo "Nothing was changed."; return 0 ;;
      esac ;;
    --mfa-off)
      read -r -p "Remove two-step sign-in? The password alone will sign in again. [y/n] " reply || reply=""
      case "$reply" in
        y|Y) docker compose exec api python -m app.cli.set_mfa --off || { echo "Could not remove it." >&2; return 1; } ;;
        *) echo "Nothing was changed." ;;
      esac ;;
    --deploy-tailscale)
      setup_tailscale direct
      [ "$ts_ok" -eq 1 ] ;;
  esac
}

version=""
start=0
maint=""
others=0
WAIT_SECONDS="${WAIT_SECONDS:-180}"
case "$WAIT_SECONDS" in
  ''|*[!0-9]*) echo "WAIT_SECONDS must be a whole number of seconds (got: $WAIT_SECONDS)" >&2; exit 2 ;;
esac
[ "$WAIT_SECONDS" -ge 30 ] || { echo "WAIT_SECONDS must be at least 30 (got: $WAIT_SECONDS)" >&2; exit 2; }
[ $# -gt 0 ] || { usage; exit 0; }
while [ $# -gt 0 ]; do
  case "$1" in
    --init) others=1; shift ;;
    --version) version="${2:-}"; [ -n "$version" ] || { echo "install.sh: --version needs a value, for example v0.1.0 (try --help)" >&2; exit 2; }; others=1; shift 2 ;;
    --start) start=1; others=1; shift ;;
    --user-reset|--mfa-on|--mfa-off|--deploy-tailscale)
      [ -z "$maint" ] || { echo "install.sh: $maint and $1 cannot be used together; each one runs alone." >&2; echo >&2; usage >&2; exit 2; }
      maint="$1"; shift ;;
    --script-version) echo "install.sh $SCRIPT_VERSION"; exit 0 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "install.sh: the flag \"$1\" is not recognised." >&2; echo >&2; usage >&2; exit 2 ;;
  esac
done
if [ -n "$maint" ] && [ "$others" -eq 1 ]; then
  echo "install.sh: $maint runs alone; it cannot be combined with --init, --version or --start." >&2
  echo >&2; usage >&2; exit 2
fi
echo "install.sh $SCRIPT_VERSION"

if [ -n "$maint" ]; then
  rc=0; maintenance "$maint" || rc=$?
  exit "$rc"
fi

if [ -e .env ]; then
  echo ".env already exists, so nothing was changed." >&2
  echo "To start over you must remove it yourself, and also the database volume if it was already created." >&2
  exit 1
fi

# --- System checks: nothing below runs sudo or installs anything; it prints the commands for you to run ----------
OS_RELEASE_FILE="${OS_RELEASE_FILE:-/etc/os-release}"
CA_BUNDLE="${CA_BUNDLE:-/etc/ssl/certs/ca-certificates.crt}"
APK_REPOSITORIES="${APK_REPOSITORIES:-/etc/apk/repositories}"
os="$(uname -s)"
arch="$(uname -m)"
distro_id=""; distro_version=""; distro_codename=""; distro_name="$os"
if [ "$os" = "Linux" ] && [ -r "$OS_RELEASE_FILE" ]; then
  # shellcheck source=/dev/null
  IFS='|' read -r distro_id distro_version distro_codename distro_name < <(. "$OS_RELEASE_FILE"; echo "${ID:-}|${VERSION_ID:-}|${UBUNTU_CODENAME:-${VERSION_CODENAME:-}}|${PRETTY_NAME:-Linux}")
fi
echo "System: $distro_name ($os, $arch)"

if [ "$os" != "Linux" ]; then
  echo "Note: this setup is meant for a Linux host (Debian, Ubuntu or Alpine in the docs). Continuing on $os; the checks below still apply." >&2
fi

if grep -q 'ZEEKR_VERSION' docker-compose.yml 2>/dev/null; then
  case "$arch" in
    x86_64|amd64|aarch64|arm64) ;;
    *) echo "The release images are for x86_64 and aarch64 only, and this system is $arch. Nothing was changed." >&2; exit 1 ;;
  esac
fi

# Debian 12 and 13 and Ubuntu LTS releases that Docker's install pages list, and the two newest Alpine
# branches on https://alpinelinux.org/releases/ (3.25 and 3.24, read 2026-12-07): only these get generated commands.
# Update the Alpine pair when Alpine branches a new release (each May and November).
alpine_latest="3.25"
alpine_branch=""
host_kind=other
if [ "$os" = "Linux" ]; then
  case "$distro_id:$distro_version" in
    debian:12|debian:13) host_kind=debian ;;
    ubuntu:22.04|ubuntu:24.04|ubuntu:26.04) host_kind=ubuntu ;;
    alpine:3.24.*|alpine:3.25.*) host_kind=alpine; alpine_branch="${distro_version%.*}" ;;
  esac
  case "$host_kind" in debian|ubuntu) [ -n "$distro_codename" ] || host_kind=other ;; esac
fi

is_root=0; [ "$(id -u)" -ne 0 ] || is_root=1
run_user="$(id -un)"
S="sudo "; [ "$is_root" -eq 0 ] || S=""

in_group() { case " $(id -nG 2>/dev/null) " in *" $1 "*) return 0 ;; esac; return 1; }
pkg_installed() {
  if [ "$host_kind" = alpine ]; then apk info -e "$1" >/dev/null 2>&1
  else dpkg-query -W -f='${Status}' "$1" 2>/dev/null | grep -q 'ok installed'
  fi
}

docker_cli=0; compose_ok=0; wait_ok=0; daemon_ok=0; perm_denied=0
if command -v docker >/dev/null 2>&1; then docker_cli=1; fi
if [ "$docker_cli" -eq 1 ] && docker compose version >/dev/null 2>&1; then
  compose_ok=1
  up_help="$(docker compose up --help 2>&1 || true)"
  case "$up_help" in *--wait*) wait_ok=1 ;; esac
fi
need_docker=0
[ "$docker_cli$compose_ok$wait_ok" = "111" ] || need_docker=1
if [ "$need_docker" -eq 0 ]; then
  if docker_info_out="$(docker info 2>&1)"; then
    daemon_ok=1
  else
    case "$docker_info_out" in *[Pp]ermission\ denied*) perm_denied=1 ;; esac
  fi
fi

tool_pkgs=""
if [ "$host_kind" != other ]; then
  [ -e "$CA_BUNDLE" ] || tool_pkgs="$tool_pkgs ca-certificates"
  command -v curl >/dev/null 2>&1 || tool_pkgs="$tool_pkgs curl"
  command -v openssl >/dev/null 2>&1 || command -v python3 >/dev/null 2>&1 || tool_pkgs="$tool_pkgs openssl"
fi
daemon_stopped=0
if [ "$need_docker" -eq 0 ] && [ "$daemon_ok" -eq 0 ] && [ "$perm_denied" -eq 0 ]; then daemon_stopped=1; fi
group_step=0
if [ "$is_root" -eq 0 ] && ! in_group docker; then
  if [ "$need_docker" -eq 1 ] || [ "$perm_denied" -eq 1 ]; then group_step=1; fi
fi
# Alpine keeps docker and sudo in its community repository; a fresh install may have it switched off.
community_missing=0
if [ "$host_kind" = alpine ] && [ -r "$APK_REPOSITORIES" ] && ! grep -qE '^[^#]*/community' "$APK_REPOSITORIES"; then community_missing=1; fi

plan_step=0
plan_title() { plan_step=$((plan_step + 1)); echo; echo "# Step $plan_step: $1"; }

print_repo_lines() { # print_repo_lines <prefix>: switch on the community line of this release branch
  echo "${1}sed -i 's|^#\\(.*/v${alpine_branch}/community\\)\$|\\1|' $APK_REPOSITORIES"
  echo "# Check that one community line now has no # in front: grep community $APK_REPOSITORIES"
}

print_plan() { # the commands are printed at column 0 so the heredoc below can be pasted as it is
  local need_sudo=0 sudo_pkg=0 old="" old_list p deb_arch base_pkgs docker_ce=0 ufw_active=0 repo_done=0 tools_alone=0 docker_pkg=docker-ce
  [ "$host_kind" != alpine ] || docker_pkg=docker
  if [ "$is_root" -eq 0 ]; then
    if ! command -v sudo >/dev/null 2>&1; then need_sudo=1; sudo_pkg=1
    elif [ "$host_kind" = alpine ]; then in_group wheel || need_sudo=1
    elif ! in_group sudo; then need_sudo=1
    fi
  fi
  if pkg_installed "$docker_pkg"; then docker_ce=1; fi
  if command -v systemctl >/dev/null 2>&1 && systemctl is-active --quiet ufw 2>/dev/null; then ufw_active=1; fi
  if [ -n "$tool_pkgs" ]; then
    if [ "$host_kind" = alpine ]; then
      if [ "$need_docker" -eq 0 ] || [ "$docker_ce" -eq 1 ]; then tools_alone=1; fi
    elif [ "$need_docker" -eq 0 ] || [ "$docker_ce" -eq 1 ]; then tools_alone=1
    fi
  fi

  echo "This host ($distro_name) needs a few things first. Nothing was changed."
  echo "The commands are for the user $run_user. Run them yourself, in order, then run the same ./install.sh command again."
  if [ "$host_kind" = alpine ]; then
    echo "Sources: Alpine's package index for the package names (checked in the 3.24 and 3.25 images); a third-party Alpine Docker guide for the service steps (Alpine's own wiki could not be read). Not tried on a real Alpine host."
    if [ "$alpine_branch" != "$alpine_latest" ]; then
      echo "Note: Alpine's release page supports the community repository (docker and sudo live there) only on the newest branch, $alpine_latest. This host runs $alpine_branch. Upgrading Alpine is your call; this script does not do it."
    fi
  else
    echo "Sources: Docker's install page for $host_kind and its Linux post-install page; the Debian Wiki page on sudo."
  fi

  if [ "$need_sudo" -eq 1 ]; then
    if [ "$sudo_pkg" -eq 1 ]; then plan_title "Install sudo and let $run_user use it. Needs the root password; run these one at a time."
    else plan_title "Let $run_user use sudo (skip this if 'sudo -v' already works for you). Needs the root password."
    fi
    if [ "$host_kind" = alpine ]; then
      echo "su -"
      if [ "$community_missing" -eq 1 ]; then print_repo_lines ""; repo_done=1; fi
      if [ "$sudo_pkg" -eq 1 ]; then echo "apk update"; echo "apk add sudo"; fi
      echo "echo '%wheel ALL=(ALL:ALL) ALL' > /etc/sudoers.d/wheel"
      echo "chmod 0440 /etc/sudoers.d/wheel"
      echo "visudo -c"
      echo "addgroup $run_user wheel"
      echo "exit"
    else
      echo "su --login"
      if [ "$sudo_pkg" -eq 1 ]; then echo "apt update"; echo "apt install sudo"; fi
      echo "adduser $run_user sudo"
      echo "exit"
    fi
    echo "# Then log out and log back in, so the new group applies."
  fi

  if [ "$host_kind" = alpine ] && [ "$community_missing" -eq 1 ] && [ "$repo_done" -eq 0 ] && [ "$need_docker" -eq 1 ]; then
    plan_title "Switch on Alpine's community repository (docker lives there)"
    print_repo_lines "$S"
  fi

  if [ "$tools_alone" -eq 1 ]; then
    plan_title "Install the tools this script needs"
    if [ "$host_kind" = alpine ]; then
      echo "${S}apk update"
      echo "${S}apk add$tool_pkgs"
    else
      echo "${S}apt update"
      echo "${S}apt install$tool_pkgs"
    fi
  fi

  if [ "$need_docker" -eq 1 ] && [ "$host_kind" = alpine ]; then
    if [ "$docker_ce" -eq 0 ]; then
      plan_title "Install Docker Engine and the Compose plugin, start it now and at every boot"
      echo "${S}apk update"
      echo "${S}apk add docker docker-openrc docker-cli-compose$tool_pkgs"
      echo "${S}rc-update add docker boot"
      echo "${S}service docker start"
    else
      plan_title "Update Docker Engine and the Compose plugin"
      echo "${S}apk update"
      echo "${S}apk add -u docker docker-openrc docker-cli-compose"
    fi
  elif [ "$need_docker" -eq 1 ]; then
    if [ "$docker_ce" -eq 0 ]; then
      old_list="docker.io docker-compose docker-doc docker-buildx podman-docker containerd runc"
      if [ "$host_kind" = ubuntu ]; then old_list="docker.io docker-compose docker-compose-v2 docker-doc docker-buildx podman-docker containerd runc"; fi
      for p in $old_list; do
        if pkg_installed "$p"; then old="$old $p"; fi
      done
      if [ -n "$old" ]; then
        plan_title "Remove the distribution's own Docker packages, which conflict with Docker's (found:$old)"
        echo "${S}apt remove \$(dpkg --get-selections $old_list | cut -f1)"
        echo "# Images, containers and volumes under /var/lib/docker are not removed by this."
      fi
      base_pkgs="ca-certificates curl"
      case " $tool_pkgs " in *" openssl "*) base_pkgs="$base_pkgs openssl" ;; esac
      deb_arch="$(dpkg --print-architecture 2>/dev/null || true)"
      [ -n "$deb_arch" ] || deb_arch='$(dpkg --print-architecture)'
      plan_title "Add Docker's apt repository and install Docker Engine with the Compose plugin"
      echo "${S}apt update"
      echo "${S}apt install $base_pkgs"
      echo "${S}install -m 0755 -d /etc/apt/keyrings"
      echo "${S}curl -fsSL https://download.docker.com/linux/$host_kind/gpg -o /etc/apt/keyrings/docker.asc"
      echo "${S}chmod a+r /etc/apt/keyrings/docker.asc"
      echo "${S}tee /etc/apt/sources.list.d/docker.sources <<EOF"
      echo "Types: deb"
      echo "URIs: https://download.docker.com/linux/$host_kind"
      echo "Suites: $distro_codename"
      echo "Components: stable"
      echo "Architectures: $deb_arch"
      echo "Signed-By: /etc/apt/keyrings/docker.asc"
      echo "EOF"
      echo "${S}apt update"
      echo "${S}apt install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin"
    else
      plan_title "Update Docker Engine and the Compose plugin (Docker's page: upgrade by repeating its install step)"
      echo "${S}apt update"
      echo "${S}apt install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin"
    fi
    if [ "$ufw_active" -eq 1 ]; then
      echo "# ufw is active: Docker's page warns that ports Docker publishes bypass ufw rules."
    fi
  fi

  if [ "$daemon_stopped" -eq 1 ]; then
    plan_title "Docker is installed but its service is not running"
    if [ "$host_kind" = alpine ]; then
      echo "${S}service docker status"
      echo "${S}service docker start"
    else
      echo "${S}systemctl status docker"
      echo "${S}systemctl start docker"
    fi
  fi

  if [ "$group_step" -eq 1 ]; then
    plan_title "Let $run_user run Docker without sudo"
    if [ "$host_kind" = alpine ]; then
      echo "${S}addgroup $run_user docker"
    else
      echo "${S}groupadd --force docker"
      echo "${S}usermod -aG docker $run_user"
    fi
    echo "# Then log out and log back in (or run: newgrp docker)."
    echo "# Members of the docker group have root-level access to this host."
  fi
  echo
  echo "Then run the same ./install.sh command again."
}

if [ "$host_kind" = other ]; then
  if [ "$need_docker" -eq 1 ]; then
    {
      echo "Docker, or its Compose plugin with 'up --wait', is missing."
      echo "This script prints install commands only for Debian 12 and 13, Ubuntu LTS 22.04, 24.04 and 26.04, and Alpine 3.24 and 3.25, and this system is $distro_name."
      echo "Docker's install guide: https://docs.docker.com/engine/install/"
      echo "Then run the same ./install.sh command again. Nothing was changed."
    } >&2
    exit 1
  fi
  if [ "$daemon_ok" -eq 0 ]; then
    {
      echo "Docker is installed but not usable by this user (the service may be stopped, or your user may not be allowed to use it)."
      echo "  Check:  docker info"
      echo "  Docker's post-install steps: https://docs.docker.com/engine/install/linux-postinstall/"
    } >&2
    if [ "$start" -eq 1 ]; then echo "--start needs a working Docker, so nothing was changed." >&2; exit 1; fi
    echo "Continuing: .env can be made without it, but 'docker compose up' will need it." >&2
  fi
elif [ "$need_docker" -eq 1 ] || [ -n "$tool_pkgs" ] || [ "$daemon_stopped" -eq 1 ] || [ "$group_step" -eq 1 ]; then
  print_plan >&2
  if [ "$need_docker" -eq 1 ] || [ -n "$tool_pkgs" ]; then exit 1; fi
  if [ "$start" -eq 1 ]; then echo "--start needs a working Docker, so nothing was changed." >&2; exit 1; fi
  echo "Continuing: .env can be made without it, but 'docker compose up' will need it." >&2
fi

random_hex() { # random_hex <bytes>
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -hex "$1"
  elif command -v python3 >/dev/null 2>&1; then
    python3 -c "import secrets,sys; print(secrets.token_hex(int(sys.argv[1])))" "$1"
  else
    echo "need openssl or python3 to make random secrets" >&2
    exit 1
  fi
}

if [ -n "$version" ]; then
  case "$version" in
    v[0-9]*.[0-9]*.[0-9]*) ;;
    *) echo "version must look like v0.1.0 (got: $version)" >&2; exit 2 ;;
  esac
fi
if grep -q 'ZEEKR_VERSION' docker-compose.yml 2>/dev/null && [ -z "$version" ]; then
  [ -t 0 ] || { echo "This is the release compose file and no --version was given, and there is no terminal to ask on. Run: ./install.sh --version v0.1.0" >&2; exit 2; }
  tags="$(curl -fsSL --max-time 30 "https://api.github.com/repos/patcsy88/zeekr-companion/tags?per_page=100" 2>/dev/null \
    | grep -oE '"name": *"v[0-9]+\.[0-9]+\.[0-9]+"' | grep -oE 'v[0-9]+\.[0-9]+\.[0-9]+' | sort -uV)" || tags=""
  latest="$(printf '%s\n' "$tags" | tail -n 1)"
  if [ -z "$latest" ]; then
    echo "Could not read the latest release from GitHub. Run: ./install.sh --version v0.1.0" >&2
    exit 2
  fi
  echo "Latest release: $latest"
  if [ "$(printf '%s\n%s\n' "$SCRIPT_VERSION" "$latest" | sort -V | tail -n 1)" != "$SCRIPT_VERSION" ]; then
    echo "Note: this install.sh is $SCRIPT_VERSION but the newest release is $latest. A newer copy:"
    echo "  curl -fsSL -o install.sh https://raw.githubusercontent.com/patcsy88/zeekr-companion/$latest/infra/install.sh"
  fi
  reply=""
  read -r -p "Install $latest? [y/n] " reply || reply=""
  case "$reply" in
    y|Y) version="$latest" ;;
    *) echo "Nothing was changed. For another version run: ./install.sh --version vX.Y.Z" >&2; exit 1 ;;
  esac
fi

if [ ! -f .env.example ] && [ -n "$version" ] && grep -q 'ZEEKR_VERSION' docker-compose.yml 2>/dev/null; then
  ex="$(mktemp .env.example.new.XXXXXX)"
  if curl -fsSL --max-time 30 "https://raw.githubusercontent.com/patcsy88/zeekr-companion/$version/infra/.env.example" -o "$ex" \
     && grep -q 'POSTGRES_PASSWORD' "$ex"; then
    mv "$ex" .env.example
    chmod 644 .env.example
    echo "Downloaded .env.example for $version and saved it next to .env."
  else
    rm -f "$ex"
    echo "Note: could not download .env.example for $version. .env gets the two secrets only; the settings are listed in infra/.env.example in the repository."
  fi
fi

umask 077
pg="$(random_hex 24)"      # 48 hex characters: safe inside the database URL
tok="$(random_hex 32)"     # 64 hex characters: at least 32 are required

if [ -f .env.example ]; then
  PG="$pg" TOK="$tok" VER="$version" awk '
    /^POSTGRES_PASSWORD=/ { print "POSTGRES_PASSWORD=" ENVIRON["PG"]; next }
    /^TOKEN_SECRET=/      { print "TOKEN_SECRET=" ENVIRON["TOK"]; next }
    /^# ZEEKR_VERSION=/   { if (ENVIRON["VER"] != "") print "ZEEKR_VERSION=" ENVIRON["VER"]; else print; next }
    { print }
  ' .env.example > .env
else
  {
    echo "POSTGRES_PASSWORD=$pg"
    echo "TOKEN_SECRET=$tok"
    [ -z "$version" ] || echo "ZEEKR_VERSION=$version"
  } > .env
fi
chmod 600 .env
unset pg tok

echo "Created .env in $here (mode 600) with new random POSTGRES_PASSWORD and TOKEN_SECRET."
echo "Never commit it or paste it anywhere. Back it up somewhere private: it is not recoverable."

web_port="$(sed -n 's/^WEB_PORT=//p' .env | tail -n 1)"; web_port="${web_port:-8080}"

if [ "$start" -eq 1 ]; then
  start_stack || exit 1
  owner_pending=0
  if [ -t 0 ]; then
    create_owner
    if [ "$owner_ok" -eq 1 ]; then
      run_mfa_on "Set up two-step sign-in (MFA) now? Use a private terminal. [y/n] "
      case "$mfa_state" in
        failed) echo "MFA not set up. Nothing was saved. To try again: docker compose exec api python -m app.cli.set_mfa" >&2 ;;
        skipped) echo "Skipped MFA. Later: docker compose exec api python -m app.cli.set_mfa" ;;
      esac
    else
      owner_pending=1
      echo "Skipped MFA: there is no owner account yet."
    fi
    setup_tailscale
  else
    echo "No terminal, so the prompts were skipped. Run these yourself:"
    echo "  docker compose exec api python -m app.cli.set_owner"
    echo "  docker compose exec api python -m app.cli.set_mfa   (optional)"
    echo "  Optional private HTTPS for your phone: infra/README.md, \"Owner runbook: private HTTPS with the Tailscale sidecar\""
  fi
  docker compose ps
  if [ "$owner_pending" -eq 1 ]; then
    echo "Still to do:"
    echo "  docker compose exec api python -m app.cli.set_owner"
    echo "  docker compose exec api python -m app.cli.set_mfa   (after the owner exists, optional)"
    echo "The stack is running on 127.0.0.1:${web_port}, but there is no owner login yet, so you cannot sign in."
  else
    echo "Done. The app listens on 127.0.0.1:${web_port} on this host."
  fi
else
  echo "Next:"
  echo "  docker compose up -d --wait"
  echo "  docker compose exec api python -m app.cli.set_owner"
  echo "  (or run ./install.sh --start next time to do all of this, including the owner login)"
fi
