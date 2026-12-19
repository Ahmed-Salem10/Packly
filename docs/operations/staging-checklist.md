# Staging deployment checklist (prepared in Phase 7; not executed)

**Status:** nothing has been deployed. Phase 7 (7.1 production-readiness
foundation and 7.2 email) is **repository work only**. The authorization
excludes deployment, DNS, real secrets, external accounts, paid
infrastructure and image publication. A staging environment is the
**next milestone**: the release procedure the blueprint calls 7.3. Every
step below is **founder-operated** or needs separate explicit approval.

The topology is fixed by `deploy/compose.prod.yml`, and its rules are tested
by `packly/tests/test_deploy_config.py`.

**Services:**
- `web`: Caddy on 80/443, the only published ports;
- `api` and `worker`: the same image;
- `clamav`.

PostgreSQL and Redis are **managed services over TLS**, not containers.
Every value comes from an env file outside the repository, following the
names in `deploy/.env.prod.example`.

## 1. What is ready in the repository (verified locally or in CI)

| Item | Evidence |
|---|---|
| API/worker image, non-root, TLS-only datastores | `test_production_image.py`, `test_tls_integration.py`, `verify-image.ps1` (CI job "Production image and TLS integration") |
| Web image: Caddy, strict CSP, HSTS ramp, edge routing | EB-1..EB-12 (`test_edge_caddy.py`); full browser suite against the production build (55/55, 0 unexpected CSP reports, Phase 7 local run) |
| Production compose reference with hardening rules | `test_deploy_config.py` |
| Backup, restore, verify and prune tooling; `backup` image target | backup rehearsal (`packly/tests/backup_rehearsal/run.sh`) |
| Image scan gate and SBOMs | `scan_images.sh` and `check_vulnerabilities.py image` (CI job "Release dry run") |
| Inert publish workflow with three gates | `publish.yml` and `test_ci_workflow.py` |
| Email via Resend: retries, classification, webhook verification, suppression | `docs/operations/email-delivery.md`; runtime email tests |
| Migrations reversible to base and drift-free | CI migration round trip; local round trip (26 down, 26 up, `alembic check` clean) |

## 2. Founder decisions still open that affect staging

- **FD-C2:** backup retention numbers. The prune tool has no defaults.
- **FD-B5:** the optional Pebble ACME job in CI.
- **FD-UP1 / `idle_in_transaction_session_timeout`:** pending; IT-1 to IT-4
  are not implemented.
- **The real watchdog value:** 4 h is provisional and must be measured in
  staging.
- **Sign-in codes to suppressed addresses:** see `email-delivery.md`.
- **A hosting provider:** any provider meeting section 3.

## 3. External prerequisites (founder-operated; none exist today)

1. **A host:** one Linux VM with Docker Compose v2, ports 80 and 443 open,
   and nothing else public. Each service is limited by
   `read_only`/`cap_drop`, so a small VM is enough for staging; size it
   from a real load test, not from this list.
2. **Managed PostgreSQL 16 with pgvector:**
   - TLS, with a certificate naming the host in `DATABASE_URL`;
   - its CA file;
   - `hostssl` only, if the provider allows it.
   Record the provider, locale and collation version: this is the
   **O-4 evidence**.
3. **Managed Redis 7** with TLS and a password (`rediss://`). An engine that
   is only "Redis-compatible" must be re-checked; see the H7 note in
   `production-datastores.md`.
4. **A domain or subdomain** for staging, with an `A`/`AAAA` record pointing
   at the host, and an ACME contact email.
5. **Resend:**
   - a verified sending domain, using the SPF, DKIM and DMARC procedure in
     `email-delivery.md`;
   - an API key with sending scope only;
   - a webhook endpoint `https://<staging>/v1/webhooks/resend` and its
     signing secret;
   - the `EMAIL_FROM` value on the verified domain.
6. **Secrets,** generated fresh for staging and never reused for production:
   - `JWT_SECRET_KEY` and `OTP_SECRET_KEY`;
   - the database and Redis passwords;
   - `RESEND_API_KEY` and `RESEND_WEBHOOK_SECRET`.
7. **Backup storage:**
   - a restic repository on append-only object storage;
   - separate append and delete credentials;
   - the repository password, escrowed offline.
8. **Images:** published by digest. This needs approval to create the
   `PACKLY_PUBLISH_ENABLED` variable and the `ghcr-publish` environment with
   a reviewer, then a manual dispatch for a green `main` commit
   (`release-artifacts.md`). Alternatively, build on the host from a
   reviewed commit; that skips the attestation path, so it suits staging
   only.

## 4. Deployment steps (in order)

1. Fill the env file outside the repository, from `deploy/.env.prod.example`.
   Keep `PACKLY_HSTS_MAX_AGE` at 300 in staging.
2. Mount the database CA read-only. It must be owned by root, mode `0444`,
   in a directory with mode `0555`.
3. **Pre-flight** the API image with the env file, as a one-off container:
   `python -c "from packly.core.config import get_settings; get_settings()"`.
4. **Migrate** with a one-off container from the same image:
   `alembic upgrade head`. Later releases must take **lock B** around
   migrations that touch file rows (`backup-restore.md`).
5. `docker compose -f deploy/compose.prod.yml --env-file <file> up -d`.
6. Gate traffic on `/readyz`. Watch for the `web` certificate issuance.
   The worker's `/readyz` stays on port 9101, internal only.
7. **Smoke test:**
   - the landing page loads;
   - email sign-in with a mailbox the founder controls (a real email);
   - create an organization;
   - upload a gallery image (ClamAV);
   - check the response headers (CSP, HSTS 300).
8. **Backup drill:** run the backup with the real repository. Then restore
   into a **new** database on the same server and run `verify_restore`.
   Record the duration: it sets the watchdog value (FD-C6). Also record the
   restore time against the RTO.
9. Configure the Resend webhook and check a delivery event arrives and is
   deduplicated.

## 5. Rollback

- **The application:** redeploy the previous image digests. No data change
  is needed unless a migration ran.
- **Migrations:** every migration has a tested downgrade. Downgrade only
  after confirming the data it would drop. `a8c4e6f2b9d3` refuses to
  downgrade once a restore has used its reason.
- **The database:** restore from the last `restorable` backup into a new
  database, then switch `DATABASE_URL`. This revokes all sessions and
  cancels pending email by design.

## 6. Evidence only staging can provide

See the "Not verified yet" sections in `backup-restore.md` and
`frontend-serving.md`, and the blueprint's staging list:
- ACME issuance and renewal;
- the HSTS ramp;
- the scanner benchmark (Step 4.B);
- backup duration and VACUUM impact;
- provider permissions and keepalives;
- restic over a real network after SIGKILL;
- append-only storage;
- restore time;
- real collation values (O-4);
- real email delivery, bounces and complaints.

## Fastest safe path to a staging URL

1. The founder chooses a provider and creates the host, managed PostgreSQL
   with pgvector, managed Redis and a staging subdomain.
2. The founder verifies the sending domain in Resend and creates the
   staging-only secrets.
3. The founder approves publication: the variable, the environment with a
   reviewer, and one manual dispatch. Alternatively, approve a host-side
   build for staging only.
4. Run section 4. With the prerequisites in place, this is about half a day
   of operator work. The duration is an estimate, not a measurement.
