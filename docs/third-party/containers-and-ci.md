# Containers, CI and scanners

Versions are read from the repo files (2026-11-21). **The licences in this file are unverified:** they come from general knowledge, not from the projects. Check them before relying on them.

## Docker images

| Component | Version in the repo                             | Licence (unverified) | Used for                           | Declared in                                                                                              |
| --------- | ----------------------------------------------- | -------------------- | ---------------------------------- | -------------------------------------------------------------------------------------------------------- |
| python    | `3.13-slim`                                     | PSF                  | Base of the `api` image            | `services/api/Dockerfile`                                                                                |
| node      | `26.13-alpine`                                  | MIT                  | Builds the web client              | `infra/web.Dockerfile`                                                                                   |
| caddy     | `2.11-alpine`                                   | Apache-2.0           | Serves the web client              | `infra/web.Dockerfile`                                                                                   |
| postgres  | `17-alpine`                                     | PostgreSQL licence   | The database                       | `infra/docker-compose.yml`, `infra/docker-compose.release.yml`                                           |
| tailscale | `v1.104.4`                                      | BSD-3-Clause         | Optional private HTTPS sidecar     | `infra/docker-compose.yml`, `infra/docker-compose.release.yml`                                           |
| pgvector  | `pg16` (throwaway test database, never shipped) | PostgreSQL licence   | API tests (a disposable container) | Not in the repo. Run by hand; the tests only read `TEST_DATABASE_URL` (`services/api/tests/conftest.py`) |

## GitHub Actions

| Component                   | Version in the repo        | Licence (unverified) | Used for                     | Declared in                       |
| --------------------------- | -------------------------- | -------------------- | ---------------------------- | --------------------------------- |
| actions/checkout            | v6 (pinned by commit)      | MIT                  | Gets the code                | `release-images.yml`, `trivy.yml` |
| docker/setup-buildx-action  | v4.4.1 (pinned by commit)  | Apache-2.0           | Builds the images            | `release-images.yml`              |
| docker/login-action         | v4.8.0 (pinned by commit)  | Apache-2.0           | Signs in to GHCR             | `release-images.yml`              |
| docker/build-push-action    | v7.4.0 (pinned by commit)  | Apache-2.0           | Builds and pushes the images | `release-images.yml`              |
| aquasecurity/trivy-action   | v0.36.0 (pinned by commit) | Apache-2.0           | Image scan                   | `trivy.yml`                       |
| github/codeql-action        | v4.39.3 (pinned by commit) | MIT                  | Uploads scan results         | `trivy.yml`                       |
| semgrep (`semgrep/semgrep`) | image, no version pinned   | LGPL-2.1             | Code scan                    | `semgrep.yml`                     |

## Other tools used by hand

| Component | Used for                       | Note                                                          |
| --------- | ------------------------------ | ------------------------------------------------------------- |
| gitleaks  | Secret scan before each commit | Config in `.gitleaks.toml`. Image pinned by digest (below).   |
| CodeQL    | Code scan on GitHub            | Run by GitHub (default setup), not declared in the repo.      |

### gitleaks image (pinned 2026-12-15)

On a host without the `gitleaks` binary, run the official image pinned by digest. Owner decision 2026-12-15: use the image, do not install the binary natively. It is not declared in any repo file; this is its only record.

- Image: `ghcr.io/gitleaks/gitleaks@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f`. It is an OCI index for `linux/amd64` and `linux/arm64`; it was pulled through `latest` on 2026-12-15, was built 2026-03-21 and reports `v8.30.1`. Never use the `latest` tag.
- Command, from the repo root (run 2026-12-15: `no leaks found`, exit 0):

```
docker run --rm -v "$PWD:/repo:ro" -w /repo ghcr.io/gitleaks/gitleaks@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f detect --no-git --source . --redact --no-banner
```

- Keep `-w /repo` and `--source .`. With an absolute `--source` the paths no longer match the relative paths in the `.gitleaks.toml` allowlist, and the three allowlisted test fixtures are reported as leaks.
- The summary does not list findings. Add `-v` to print them (the secrets stay redacted).
- Mount the repo root only. Never scan `zeekr-private-docs`.
- To update the pin: pull the new image, run it with `version` and the command above, then change the digest here and in no other file.

## Optional hosted services (off by default)

| Service                          | Used for                          | Decision         |
| -------------------------------- | --------------------------------- | ---------------- |
| Anthropic API                    | Advisory explanations             | ADR-008          |
| Lens (self-hosted)                | Tracing of those calls            | ADR-008          |
| Zeekr app interface (unofficial) | Live car data and Sentry command  | ADR-009, ADR-010 |
| Phone maker's push service       | Delivering push notifications     | ADR-014          |
| Firecrawl (free tier)            | Research only, never in the app   | ADR-005          |
