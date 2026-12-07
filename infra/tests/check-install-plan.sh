#!/usr/bin/env bash
# Runs infra/install.sh in throwaway Debian, Ubuntu and Alpine containers and checks the plan it prints.
# Needs Docker and network (pulls the base images). Nothing is installed on this machine.
#   infra/tests/check-install-plan.sh
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
fail=0
for img in debian:12 debian:13 ubuntu:22.04 ubuntu:24.04; do
  out="$(docker run --rm -v "$here/../install.sh:/w/install.sh:ro" "$img" bash -c '
    useradd -m alice
    cp /w/install.sh /home/alice/i.sh; chown alice /home/alice/i.sh
    su alice -c "cd /home/alice && bash i.sh --init --version v0.0.1 2>&1; echo rc=\$?"')"
  codename="$(docker run --rm "$img" sh -c '. /etc/os-release; echo "${UBUNTU_CODENAME:-$VERSION_CODENAME}"')"
  family="${img%%:*}"
  for want in "adduser alice sudo" "sudo apt install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin" \
              "linux/$family/gpg" "Suites: $codename" "sudo usermod -aG docker alice" "rc=1"; do
    grep -qF -- "$want" <<<"$out" || { echo "FAIL $img: missing: $want"; fail=1; }
  done
  grep -q '^\.env' <<<"$out" && { echo "FAIL $img: wrote .env"; fail=1; }
  echo "ok $img"
done
for img in alpine:3.24 alpine:3.25; do
  # Bare Alpine has no bash: the POSIX guard must print the bootstrap commands and stop.
  out="$(docker run --rm -v "$here/../install.sh:/w/install.sh:ro" "$img" sh -c '
    adduser -D alice
    cp /w/install.sh /home/alice/i.sh; chown alice /home/alice/i.sh
    su alice -c "cd /home/alice && sh i.sh --init --version v0.0.1 2>&1; echo rc=\$?"')"
  for want in "needs bash" "apk add bash" "rc=1"; do
    grep -qF -- "$want" <<<"$out" || { echo "FAIL $img (no bash): missing: $want"; fail=1; }
  done
  # With bash added, the plan must name the Alpine steps.
  out="$(docker run --rm -v "$here/../install.sh:/w/install.sh:ro" "$img" sh -c '
    apk add -q bash >/dev/null 2>&1
    adduser -D alice
    cp /w/install.sh /home/alice/i.sh; chown alice /home/alice/i.sh
    su alice -c "cd /home/alice && sh i.sh --init --version v0.0.1 2>&1; echo rc=\$?"')"
  for want in "apk add sudo" "addgroup alice wheel" "visudo -c" "sudo apk add docker docker-openrc docker-cli-compose" \
              "sudo rc-update add docker boot" "sudo service docker start" "sudo addgroup alice docker" "rc=1"; do
    grep -qF -- "$want" <<<"$out" || { echo "FAIL $img: missing: $want"; fail=1; }
  done
  grep -q '^\.env' <<<"$out" && { echo "FAIL $img: wrote .env"; fail=1; }
  echo "ok $img"
done
exit "$fail"
