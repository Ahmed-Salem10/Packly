# Backup, restore and verification

Phase 7.1C-2. A Packly backup is the database **and** the file volume
(`STORAGE_ROOT`), taken as **one consistent point in time**. It is stored
in a restic repository, and an attestation records whether it may be
restored. All tooling ships in the `packly-backup` image:

```bash
docker build --target backup packly
```

The image runs as UID 10001 and contains `pg_dump`/`pg_restore` 16 from
PGDG (signing key checked by fingerprint) and restic 0.20.0. restic is
built from its verified release source with Go 1.27.5 and fixed
`golang.org/x/net` and `github.com/pkg/sftp`, because the official 0.20.0
binary carries Go advisories (see
[release-artifacts.md](release-artifacts.md#patched-third-party-binaries)).

Nothing is scheduled on any host yet. Real object storage, the real backup
duration and the restore time are **staging evidence still to collect**;
see "Not verified yet" at the end.

## How a backup stays consistent

The backup and the hourly `files.purge` share advisory locks
(`packly/src/packly/core/advisory_locks.py`):

- **R:** one backup at a time. A second run fails at once (BT-11).
- **B:** the backup holds it exclusive while it reads and copies files. The
  purge holds it shared and try-only, so **no object is deleted while a
  backup copies**: the purge defers to its next run (BT-4, BT-10). A backup
  waits for a running purge, bounded by `--lock-wait-seconds`, then fails
  closed (BT-5, BT-6).

The steps (`python -m packly.cli.backup`):

1. Lock R (try), then lock B.
2. Export snapshot **S** as the first statement of a REPEATABLE READ READ
   ONLY transaction.
3. Run `pg_dump -Fc --snapshot=S` **while** computing the manifest from the
   same snapshot. The manifest holds:
   - per-table SHA-256 over a canonical `COPY`;
   - the schema fingerprint;
   - the sequence invariant;
   - collations;
   - extension identity;
   - settings and ACLs;
   - the list of active files.
4. Close the transaction as soon as `pg_dump` exits, so the snapshot
   holds back VACUUM only while dumping (VAC-1, VAC-2).
5. Copy each listed object with size and SHA-256 checks, still under B.
   Uploads committed after S are not in the backup (BT-2, BT-8).
   Temporary and quarantine objects are never copied (BT-3).
6. Store the staging directory with restic, check the stored manifest, then
   write the **attestation**:

   | Status | Meaning |
   |---|---|
   | `restorable` | clean |
   | `findings` | for example a missing object (BT-9), an invalid index (SF-7), an unexpected setting or grant (SF-3, SF-4) |
   | `failed` | never selectable |

Exit status: 0 `restorable`, 2 `findings`, 1 `failed`. Output holds counts,
ids and reasons only.

### Watchdog: 4 h, provisional

`--watchdog-seconds` (default 4 h) bounds the whole run. The value is
**provisional** until staging measures a production-sized backup.

When it fires (WD-1 to WD-6, all tested):
1. The run is marked failed.
2. `pg_dump` and restic get SIGTERM, a grace period, then SIGKILL.
3. The dump's backend is terminated by `application_name`.
4. The transaction is rolled back and B released.
5. A `failed` attestation is written if possible.

A killed coordinator releases B with its session (WD-5).

Backstops:
- run the process under an external time limit too;
- the backup's **own** sessions carry statement, idle-in-transaction and
  idle-session timeouts set 5 minutes above the watchdog, plus TCP
  keepalives. These are session settings of the backup only. No global
  `idle_in_transaction_session_timeout` is set: that decision is still
  pending (IT-1 to IT-4).

## Credentials

| Credential | Held by | Can |
|---|---|---|
| Backup database role | backup job | read every table (`PACKLY_BACKUP_DATABASE_URL`, password via `PGPASSFILE`) |
| restic **append** credential | backup job | add snapshots, never delete |
| restic **delete** credential | prune job only | `forget` and `prune` |
| restic repository password | backup, restore, prune | decrypt; **escrowed offline**. Losing it makes every backup unusable |
| Restore admin URL | the person restoring | create databases and roles on the target |

Backups never contain role passwords: `pg_dumpall --globals-only` is not
used. Roles are created on the target by `deploy/backup/bootstrap_roles.sql`
from `deploy/backup/roles.toml`, and login passwords are set separately from
the secret store.

## Restore (`python -m packly.cli.restore`)

Stop the API and the worker first.

```bash
PACKLY_RESTORE_ADMIN_URL=... PACKLY_BACKUP_ROLES=deploy/backup/roles.toml \
  python -m packly.cli.restore --database packly --files-target /restore/files
```

The restore selects the newest `restorable` attestation whose manifest hash
matches. A `findings` backup is accepted only with `--allow-findings
APPROVAL.json` naming **exactly** its finding set. A `failed` attestation is
never selected.

It restores into a **new** staging database and an **empty** file target:
- collation provider, locale and library version must match the manifest,
  otherwise the restore fails closed; `--collation-override APPROVAL.json`
  proceeds and marks the result `parity_required` (CO-1 to CO-6);
- it verifies exactly against the manifest, then runs the safety step;
- only then does it rename the database to its final name. An existing
  database is never overwritten, and a failed restore leaves no database.

**Safety step.** Applied in the same transaction:
- **every session is revoked** (reason `restore`, FD-C5), so everyone signs
  in again;
- every queued email and pending `email.send` job is cancelled, so a restore
  never sends old or stale messages. `--resend-pending-email` keeps them, as
  a deliberate decision.

Sign-in codes live in Redis and are never restored.

**After a restore.**
- Accounts, organizations and files created after the backup are gone.
- A person who registered after the backup can register again with the
  **same email**: the restored database has no record of the first account.
  Expect support requests about "my account disappeared", and duplicates in
  any external system that saw the lost account.
- The migration `a8c4e6f2b9d3` (the `restore` revoke reason) refuses to
  downgrade once a session carries that reason.

## Verify (`python -m packly.cli.verify_restore`)

Read-only. Run it any time against a restored database:

```bash
PACKLY_VERIFY_DATABASE_URL=... PACKLY_BACKUP_ROLES=... \
  python -m packly.cli.verify_restore --manifest manifest.json --files-root /restore/files
```

It checks:
- tables, checksums, schema, settings, ACLs and extensions;
- collations and sequences;
- the Alembic revision;
- every active object (size and SHA-256).

## Missing objects (`findings`)

A row whose object is missing makes the backup a `findings` run:
`object_missing:<file id>` or `object_mismatch:<file id>`. It is never
`restorable`, so retention keeps the last restorable runs. Every run keeps
reporting the finding until it is fixed, and an alert should fire on any
non-`restorable` run.

Remediation, in order:
1. Restore the object from an earlier backup, using `restic restore` of that
   run's `files/<org>/<file>`, and check its SHA-256 against the row.
2. If the object is genuinely lost, mark the file `deleted` through the
   application, so the next run is clean (ST-5). Record the decision.

## Retention (`python -m packly.cli.backup_prune`)

Dry run by default; `--apply` runs `restic forget`, then `restic prune`,
with the **delete** credential. Both numbers are required:

```bash
python -m packly.cli.backup_prune --keep-last N --min-restorable N [--apply]
```

- It keeps the newest `--keep-last` runs of any status.
- In every case it keeps the newest `--min-restorable` `restorable` runs, so
  findings never push good backups out (ST-6).
- A forgotten run loses its attestation and every data snapshot of its run.
- Invalid attestations and data snapshots without an attestation are
  reported, never removed.

**The schedule is a founder decision (FD-C2), still open.** The
recommendation is 7 daily, 4 weekly and 6 monthly, always keeping at least
3 restorable runs. The tool has no defaults, and tiered daily, weekly and
monthly selection is not implemented.

## Migrations and lock B (requirement for 7.3)

A migration that rewrites or deletes file rows must take **lock B shared**
for its duration, as the purge does, so it cannot run while a backup copies.
This must be in place before migrations run automatically in 7.3.

## Rehearsal (tests)

`packly/tests/backup_rehearsal/run.sh` runs every `backup`-marked test in a
throwaway container: PostgreSQL 16 with pgvector, `pg_dump` 16, restic and
Redis on 127.0.0.1. Its restic is the backup image's own build (stage
`restic-build` of `packly/Dockerfile`, passed in as a named build context),
not a separate download. No host database is touched. CI runs it as **Backup
and restore rehearsal**.

The suites are:
- `test_backup_restore.py`: end to end, data mutations, SF, CO, ST, retention;
- `test_backup_concurrency.py`: BT;
- `test_backup_watchdog.py`: WD, VAC.

## Not verified yet (staging only)

- The real backup duration, and so the final watchdog value.
- Data churn and VACUUM bloat during a real backup.
- Whether the provider lets the backup role terminate its own backends.
- TCP keepalive behaviour over a real network.
- Real collation values (O-4 stays open).
- restic lock state after SIGKILL over a real network.
- Append-only object storage with the chosen provider.
- Restore time.
