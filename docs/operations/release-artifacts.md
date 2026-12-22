# Release artifacts: images, scans, SBOMs and attestations

Phase 7.1D. Three images are built from one commit:

| Image | Built from | Contents |
|---|---|---|
| `packly-api` | `packly/Dockerfile` (default `runtime` target) | API and worker |
| `packly-web` | `frontend/Dockerfile` | Caddy with the production `dist/` (see [frontend-serving.md](frontend-serving.md)) |
| `packly-backup` | `packly/Dockerfile --target backup` | backup, restore, verify and prune CLIs, `pg_dump` 16, restic (see [backup-restore.md](backup-restore.md)) |

## Scan gate (every pull request; read-only)

The CI job **Release dry run** builds all three images and runs
`packly/scripts/scan_images.sh`:

- Syft writes an SPDX SBOM per image, and Grype scans each saved image
  archive. Both scanners are digest-pinned containers running as non-root,
  without the Docker socket.
- `packly/scripts/check_vulnerabilities.py image` applies the threshold and
  the reviewed exceptions in `security/vulnerability-ignores.toml`
  (`ecosystem = "image"`). The usual exception rules apply: 90-day maximum,
  approver required, and expired or stale entries fail. Any scanner error
  fails closed.
- A High or Critical finding **without** a fix fails too, unless
  `security/image-triage.toml` says it is `not_applicable` (with evidence),
  `accepted` (by a named person, for `review` or `production`) or `pending`. A
  `pending` finding passes a pull request but fails every release.
  `PACKLY_RELEASE_GATE=1`, set by the publish workflow and by the runbook, also
  fails on a risk accepted for `review` only; `PACKLY_RELEASE_GATE=review` is
  for the invite-only site. The result is kept in `gate.txt`.
- The SBOMs and Grype reports are uploaded as the `release-dry-run-sbom`
  artifact, kept for 7 days.
- Nothing is pushed, signed or attested. The job has no write scope.

Run it locally the same way:

```bash
docker build --tag packly-api:ci packly
docker build --file frontend/Dockerfile --tag packly-web:ci .
docker build --target backup --tag packly-backup:ci packly
docker build --tag packly-clamav:ci deploy/clamav
docker build --tag packly-postgres:ci deploy/demo/postgres
docker build --tag packly-redis:ci deploy/demo/redis
packly/scripts/scan_images.sh ../release-scan api=packly-api:ci web=packly-web:ci \
  backup=packly-backup:ci clamav=packly-clamav:ci postgres=packly-postgres:ci redis=packly-redis:ci
```

On Windows use Git Bash, and `PYTHON=python` in front of the last command if
`python3` is not installed. Put `PACKLY_RELEASE_GATE=1` in front for the
release rule.

### Scan results (local, 2026-12-18; Grype DB built 2026-12-18)

The first scan of the three images failed the gate on **113** High or
Critical findings with a fix available. Every one in an OS package was
already fixed in Debian trixie or Alpine, but not yet in the pinned base
images; the newest upstream `python:3.13-slim-trixie` and `caddy:2-alpine`
were still those same digests. The Dockerfiles now apply the distribution
security updates on top of the pinned digests: `apt-get upgrade` in the
`runtime` and `backup` stages, and `apk upgrade` in the web runtime.

The rescan leaves **12** gate failures, all of them Go code compiled into
third-party binaries:

| Image | Binary | Findings (High, fix exists upstream) |
|---|---|---|
| web | Caddy 2.11.9, the newest release | Go stdlib 1.27.3 (4), `golang.org/x/net` 0.60.0 (2), `github.com/klauspost/compress` 1.20.1 (1) |
| backup | restic 0.20.0, the newest release | Go stdlib 1.27.4 (4), `golang.org/x/net` 0.62.0 (1) |

The api image now passes the gate. These 12 are **not suppressed**: the
"Release dry run" job stays red until one of the following, which is a
founder decision:
1. Caddy and restic release builds with the fixed Go toolchain and modules
   arrive (then bump the pins).
2. Both binaries are built from source with a fixed Go. This is more
   supply-chain surface to maintain.
3. Time-boxed exceptions are reviewed, one per advisory, in
   `security/vulnerability-ignores.toml` (`ecosystem = "image"`), each with
   an `approved_by` and an expiry within 90 days. Nobody has approved any.

**Update 2026-12-19:** option 2 was taken. The founder authorized
Caddy Candidate A (v2.11.9 source, Go 1.27.5, `x/net` 0.64.0, compress
1.20.2; stage `caddy-build` in `frontend/Dockerfile`, module pins in
`deploy/caddy/build/`) and the restic rebuild (0.20.0, Go 1.27.5, `x/net`
0.64.0, `pkg/sftp` 1.13.13; stage `restic-build` in `packly/Dockerfile`,
module pins in `packly/build/restic/`). With them, the local four-image gate
(api, web, backup, clamav) passes with exit 0, with no exception added. The
"Release dry run" job has not yet run on GitHub with these changes.

| Image | Size | SBOM packages | Grype matches (all severities) | High/Critical without a fix |
|---|---|---|---|---|
| api | 396 MB | 135 | 192 | 61 |
| web | 176 MB | 168 | 19 | 1 |
| backup | 530 MB | 241 | 292 | 94 |

The upgrade layer adds about 10–40 MB per image. High and Critical findings
with no fix, or that Debian marks `wont-fix` (for example perl-base,
util-linux and glibc entries), were at that time reported without failing the
gate (FD-D3: "High/Critical **with a fix available** fails").

### Unfixed findings and package removal (2026-12-22)

Until 2026-12-22 the gate passed every finding without a fix, so a green scan
still held 19 Critical findings. `apt-get upgrade` could not help: Debian 13
has no fixed version of these packages in any of its repositories. Two
changes:

- **The tools nobody runs are removed** from the api, backup and postgres
  images, as the last package step: perl, util-linux and mount, the SQLite
  library, ncurses-bin and, for postgres, GnuPG. The build fails if one comes
  back. `dpkg` considers some of them essential, so nothing more can be
  installed with `apt` in the finished images. Python's `sqlite3` module does
  not work in them. In postgres and backup, `psql` and `pg_dump` are the real
  programs in `/usr/lib/postgresql/16/bin`, not Debian's perl wrappers.
- **The PostgreSQL server is built without XML and JIT.** Packly uses
  neither. `libxml2` (1 Critical, 6 High) parsed XML for any database user,
  and no privilege can prevent that; `libLLVM` was the only caller of the
  affected function of CVE-2026-95619. `deploy/demo/postgres/Dockerfile`
  rebuilds only `bin/postgres`, from Debian's signed source package of the
  installed version, with Debian's patches and options. SQL that uses the xml
  type or functions answers `unsupported XML feature`. The image is checked by
  `packly/tests/test_postgres_image.py`.
- **What is left is triaged** in `security/image-triage.toml`.

Caddy was linked with `go-jose/v3` 3.0.5 (GHSA-mgcc-cww5-fp2q, no fixed v3
release) through its internal-CA module: caddypki, `smallstep/certificates`,
`go.step.sm/crypto`. `go mod why` in `deploy/caddy/build/` denies it because
`main.go` is only added during the build. `smallstep/certificates` 0.31.0 uses
the fixed `go-jose/v4`; the build fails if v3 is linked again.

## Publication (`.github/workflows/publish.yml`): inert

The workflow cannot publish anything until **all three** gates below are
opened. Each gate needs separate, explicit approval, and this repository
change opens none of them:

1. **Manual trigger only.** `workflow_dispatch`, with a `commit` input: a
   full SHA that is on `main` and has a successful CI run there. Both are
   checked before anything is built.
2. **Repository variable.** `PACKLY_PUBLISH_ENABLED` must be exactly `true`.
   It does not exist. This gate is essential, because GitHub creates an
   *unprotected* environment automatically the first time a workflow names
   one.
3. **Environment.** `ghcr-publish`, intended to have required reviewers. It
   does not exist.

When enabled, the run does the following:

1. Builds the three images.
2. Scans them with the same gate, **before** pushing.
3. Pushes `ghcr.io/<owner>/packly-<name>:sha-<commit>`.
4. Attests build provenance and the SBOM by digest
   (`actions/attest-build-provenance`, `actions/attest`).

The job has exactly three write scopes, granted at job level only:
`packages`, `id-token` and `attestations`. Storage records are off, because
they would need a fourth scope. The workflow creates no releases or git
tags, deploys nothing and never changes package visibility; new GHCR
packages start private.

`packly/tests/test_ci_workflow.py` enforces these rules:
- only `publish.yml` may request write scopes, only those three, only at job
  level;
- its only trigger is `workflow_dispatch`, and every job has the variable
  condition and the environment;
- no workflow creates releases or tags, deploys, or touches visibility.

Its negative tests prove that each rule still rejects a violation.

## Deploying by digest (for 7.3; nothing is deployed today)

Deploy the **digest**, never a tag:

```bash
gh attestation verify oci://ghcr.io/<owner>/packly-api@sha256:<digest> --owner <owner>
gh attestation verify oci://ghcr.io/<owner>/packly-api@sha256:<digest> --owner <owner> \
  --predicate-type https://spdx.dev/Document/v2.3
```

A digest that fails either check is not deployed.

## Retention

- **Dry-run artifacts:** 7 days.
- **Published images:** kept by `sha-<commit>` tag. A retention policy for
  GHCR versions is a 7.3 decision.
- **Attestations:** stored with GitHub, and with the image in the registry.
