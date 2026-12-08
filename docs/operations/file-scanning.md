# File scanning (Phase 4, Step 4.3)

Status: **built and tested in CI against a real ClamAV; not production-ready.**
Release requires the Step 4.B benchmark to pass on the target host (PD-17).
**No benchmark has been run.**

## What it does

Every upload (`POST /v1/organizations/{org_id}/files`) is scanned before it
is stored:

1. The bytes are written under a **quarantine key**: a fresh id that never
   gets a database row, so the bytes can never be downloaded.
2. Type, size and PDF active-content checks run as before (Phase 3).
3. The scanner reads the quarantined bytes:
   - **clean** → the object is renamed atomically to its final key, then the
     row is inserted with `scanned_at` and `scan_engine`;
   - **infected** → the object is deleted; 422 `file_rejected_malware`; the
     audit event `file.scan_rejected` (file type only) is written; the
     signature goes to the application log, never to the client;
   - **unavailable** (unreachable, timeout, error reply) → the object is
     deleted; 503 `scanner_unavailable`.
4. A crash between steps leaves only an orphan object with no row, which
   the hourly `files.purge` job removes.

Nothing unscanned is ever stored under a final key when a scanner is
configured. When a scanner is configured, downloads and gallery use refuse
files with `scanned_at IS NULL` (409 `file_not_scanned`): files uploaded
before Phase 4 must be uploaded again.

Uploads carry an optional `X-File-Purpose` header: `general` (default),
`gallery` (PNG or JPEG only, else 422 `file_purpose_mismatch`) or
`verification`.

## Configuration

| Variable | Default | Notes |
|---|---|---|
| `SCANNER_BACKEND` | `none` | `none` scans nothing (development and test only); **production refuses to start unless it is `clamd`** |
| `CLAMD_HOST` | unset | required with `clamd` |
| `CLAMD_PORT` | 3310 | |
| `SCANNER_TIMEOUT_SECONDS` | 30 | 1–300; a technical default, **not measured**; revisited with the 4.B results. A timeout is `unavailable` (503), never a pass |

The overall upload request timeout is set at the reverse proxy (P1) and must
exceed the scanner timeout plus a 10 MiB transfer.

The client is a small in-house implementation of clamd's `INSTREAM`
protocol over TCP (`packly.modules.files.scanning.ClamdScanner`): no new
Python dependency. `scan_engine` stores clamd's `VERSION` answer
(engine/signature version/date).

## Running clamd

- Image: `clamav/clamav:1.4@sha256:918b668d446b43590ab99ed418b987b38dd8785a938a8d6e15f6836961458a83`
  (the official image, pinned by digest; the same pin in CI and
  `packly/docker-compose.yml`).
- Development: `docker compose --profile scanner up -d clamav`, then
  `SCANNER_BACKEND=clamd CLAMD_HOST=127.0.0.1`.
- Signatures: `freshclam` inside the image needs outbound access to the
  signature mirror; keep `/var/lib/clamav` on a volume.
- Network: clamd on the internal network only; never published publicly.
- Resources: the vendor documents 3–4 GiB of RAM, peaking during the daily
  signature reload. **Not measured for our load** (Step 4.B).

## Monitoring and alerts

Metrics (internal metrics port):

- `packly_file_scans_total{result="clean|infected|unavailable"}`
- `packly_file_scan_seconds` (histogram)
- `packly_scanner_up` (1 when the last call got an answer)

Alert rules to configure with the monitoring backend (P7):

- **Scanner down:** `packly_scanner_up == 0` for 5 minutes, or the rate of
  `packly_file_scans_total{result="unavailable"}` above zero for 5 minutes.
  Uploads are refused (503) while it lasts; nothing is stored unscanned.
- **Slow scans:** p95 of `packly_file_scan_seconds` above the 4.B threshold
  (3 s proposed) for 15 minutes.
- **Detections:** any increase of `result="infected"` is reviewed (audit
  `file.scan_rejected` gives the organization and file type).
- clamd itself: `PING`, signature age (from `scan_engine`), out-of-memory
  kills of the container.

## Tests

- `tests/test_scanner.py`: the protocol against a fake clamd (clean,
  infected, error reply, server down, timeout) and, in the CI `scanner` job,
  against the real ClamAV service (EICAR, EICAR inside a PDF, a clean PNG).
  `PACKLY_REQUIRE_CLAMD=1` makes a missing service a failure.
- `tests/phase4/test_file_scanning_gallery.py`: the upload pipeline with a
  stub scanner (nothing kept on infected or unavailable, audit, purpose,
  unscanned downloads refused) and the gallery.
- `tests/test_config.py`: production refuses `SCANNER_BACKEND=none` and a
  missing `CLAMD_HOST`.

## Step 4.B benchmark (release gate, not run)

The corpus, environment, measurements and proposed thresholds are in the
implementation plan (section 4.B). Results are recorded here and in
`PROGRESS.md` when it runs on the P1 host. If it fails, PD-17 decides the
alternative (asynchronous scanning, images-only documents, or delaying
release) before release.
