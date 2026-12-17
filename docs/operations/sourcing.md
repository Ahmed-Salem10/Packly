# Sourcing and orders (Phase 5, Step 5.5)

Operations for RFQs, quotations, awards and orders. Design sources:
`docs/phase-5/` (architecture sections 6, 9, 10; decisions PD5-14, PD5-31,
PD5-34, PD5-44, PD5-55, PD5-56).

## Periodic jobs

All run on the `maintenance` queue. Schedules are code
(`packly/src/packly/runtime/jobs/schedule.py`); each slot runs once
whatever the number of workers.

| Job | Every | What it does | Safe to re-run |
|---|---|---|---|
| `sourcing.close_due` | 5 minutes | Records the close of each published RFQ past its deadline (`rfq.closed`, reason `deadline`); sets the gauge `packly_rfqs_overdue_open` | yes: it re-checks under the RFQ lock and skips an RFQ that an award or cancel is closing |
| `sourcing.deadline_reminders` | hour | Queues one `sourcing.deadline_reminder` per pending or accepted invitation without a submitted quotation, 24 hours or less before the deadline, and not yet reminded of that deadline (no `rfq_reminder_deliveries` row; dedupe `reminder:<invitation>:<deadline epoch>:<scan hour>`) | yes: the send job locks the RFQ (share) and the invitation, re-checks everything on the database clock, and creates the notification and emails only if it inserted the `(invitation, deadline)` ledger row; a re-run or a retried job creates nothing. Email is at most one message per recipient and deadline, not exactly-once delivery (the provider deduplicates retries for 24 hours) |
| `maintenance.idempotency_cleanup` | day | Purges the stored response of completed idempotency keys older than 7 days (1,000 rows per transaction, at most 50 batches per run); the row stays as a tombstone | yes: rows already purged are skipped |

**Closing is not needed for correctness.** If the worker is down, RFQ reads
already show `closed` and quotation writes refuse after the deadline; the
first award or cancel records the close itself. Restarting the worker
catches up.

## Alerts

| Signal | Condition | First check |
|---|---|---|
| `packly_rfqs_overdue_open` | above 0 for 30 minutes | the worker is running and the `maintenance` queue is not stuck (`docs/operations/worker.md`); dead `sourcing.close_due` jobs |
| dead `sourcing.*` or `maintenance.idempotency_cleanup` jobs | any | the job's `last_error`; the run is retried by the next slot |
| `email.send` failures after awards or order changes | sustained | `docs/operations/email-delivery.md`. A failed email never changes an order: the business change and its in-app notification are committed before the email job runs |

## Stuck orders

Orders waiting on a person, not on the system. Nothing here is automatic:
support contacts the parties; staff cannot change orders (PD5-14).

Orders pending factory confirmation for more than 7 days:

```sql
SELECT number, created_at
FROM orders
WHERE status = 'pending_confirmation' AND created_at < now() - interval '7 days'
ORDER BY created_at;
```

Completion requested by the factory but not confirmed by the buyer for more
than 7 days:

```sql
SELECT number, completion_requested_at
FROM orders
WHERE status = 'in_progress'
  AND completion_requested_at < now() - interval '7 days'
ORDER BY completion_requested_at;
```

The buyer owner completes, or either owner cancels with a reason. When an
order ends before completion, its RFQ returns to `closed` and the buyer can
award another valid quotation.

## Staff support reads

`/admin/sourcing` (API `/v1/staff/sourcing`, E44–E48) lets every staff role
read an RFQ, its quotations, an order and attachments by exact RFQ or order
number. It is read-only. Each read requires a reason and is audited before
any data is returned; if the audit write fails, the read fails. Customers
are not notified. Drafts are never shown.

Who read what:

```sql
SELECT occurred_at, actor_user_id, action, target_type, target_id,
       metadata->>'view' AS view, metadata->>'reason' AS reason
FROM audit_events
WHERE action IN ('staff.sourcing_viewed', 'staff.sourcing_file_downloaded')
ORDER BY occurred_at DESC
LIMIT 100;
```

A search without a match is recorded with the searching staff user as its
target (`target_type = 'user'`); the searched number is never stored.

## Idempotency retention

A keyed request's stored response is kept 7 days. After that, the same key
with the same request answers 409 `idempotency_key_expired` and is not
executed again; the same key with a different request answers 422
`idempotency_key_reuse`. A client that sees `idempotency_key_expired` should
reload and check the current state. Tombstones are never deleted.

## Rate limits (per user)

`rfq_write` 60/hour, `rfq_invite` 100/day, `factory_directory` 120/hour,
`quotation_write` 60/hour, `award` 10/hour, `order_write` 30/hour,
`cross_org_download` 200/hour, `staff_support_read` 300/hour,
`factory_suggestions` 60/hour (Phase 6A.5). These are starting values, not
measured. A 429 `quota_exceeded` carries `Retry-After`.

## Factory suggestions (Phase 6A)

`GET /v1/organizations/{org_id}/rfqs/{rfq_id}/factory-suggestions` ranks
listed factories for an open RFQ (decision record
`docs/phase-6/phase-6a-decisions.md`, A-9). It only reads; inviting stays
the buyer's separate action.

**Flag.** `PACKLY_FACTORY_SUGGESTIONS_ENABLED` (default `false` in every
environment). Off, the route answers 404 before authentication, exactly
like an unknown path, and opens no database session. **Do not enable it in
production** until G-Eval passes and the production capacity facts (O-3b:
worker count W, the database's `max_connections`, the pool settings) are
recorded and checked against the trigger below.

**Admission, in order.** The flag; buyer membership (viewer 403, another
organization 404); a free in-process slot (at most **L = 2** at once per
process; otherwise 503 `suggestions_unavailable` with `Retry-After: 2` at
once, no queueing, no quota used); the per-user quota (60/hour; Redis
unavailable: 503 `service_unavailable`); then one REPEATABLE READ, READ ONLY
transaction with `statement_timeout = 2000ms`. A timeout answers 503
`suggestions_unavailable` with `Retry-After: 2`. An RFQ that is not open
answers 409 `rfq_not_published`, as invite does.

**Revisit trigger (E5).** The limit is per process; there is no global
lease. With W processes, up to W × 2 connections run suggestions at once.
If W × 2 exceeds 10% of `max_connections`, or W > 4, stop and re-decide (a
global lease or a lower L) before enabling or scaling.

**A cancelled request** (client gone) frees its slot and its pooled
connection at once; the connection is discarded, not reused. Its query
keeps running in PostgreSQL until it finishes or the 2 s statement timeout
ends it, so a burst of cancellations can briefly hold up to W × 2 extra
backends for at most about 2 s (A-9.11, proven by
`tests/phase6/test_suggestions_lifecycle.py`).

**Log event.** Each request logs `factory_suggestions` with `outcome`
(`ok`, `busy`, `timeout`, `service_unavailable`, an error code such as
`rfq_not_published` or `quota_exceeded`, `error`, or `cancelled`),
`organization_id`, `rfq_id`, `limit`, `suggestions` (a count, never the
factories) and `duration_ms`. The request rate per organization comes from
these events; it is not stored in the database. Watch the share of `busy`
and `timeout`.

**Staff monitoring report** (documentation, not an endpoint; run read-only
by staff with database access): the share of empty product types, the R4′
pattern that ranking decision D4a (b) leaves in place, and RFQs cancelled
without any invitation.

```sql
-- 1. Product capabilities with an empty product type (share).
SELECT count(*) FILTER (WHERE c.product_type_id IS NULL) AS empty_product_type,
       count(*) AS product_capabilities,
       round(100.0 * count(*) FILTER (WHERE c.product_type_id IS NULL)
             / nullif(count(*), 0), 1) AS empty_percent
FROM capabilities c
WHERE c.offering = 'product';
-- 2. The R4' pattern: a factory with both an explicit and an empty product type
--    under the same packaging type.
SELECT f.org_id, c.packaging_type_id,
       count(*) FILTER (WHERE c.product_type_id IS NOT NULL) AS explicit,
       count(*) FILTER (WHERE c.product_type_id IS NULL) AS empty
FROM capabilities c
JOIN factories f ON f.id = c.factory_id
WHERE c.offering = 'product'
GROUP BY f.org_id, c.packaging_type_id
HAVING count(*) FILTER (WHERE c.product_type_id IS NOT NULL) > 0
   AND count(*) FILTER (WHERE c.product_type_id IS NULL) > 0
ORDER BY f.org_id, c.packaging_type_id;
-- 3. RFQs published and then cancelled without any invitation (last 90 days).
SELECT r.id, r.buyer_org_id, r.published_at, r.cancelled_at, r.cancel_reason
FROM rfqs r
WHERE r.status = 'cancelled'
  AND r.published_at IS NOT NULL
  AND r.cancelled_at >= now() - interval '90 days'
  AND NOT EXISTS (SELECT 1 FROM rfq_invitations i WHERE i.rfq_id = r.id)
ORDER BY r.cancelled_at DESC
LIMIT 100;
```

## Time zone check after database image updates

Deadlines are shown and entered in Cairo time; the database uses the
image's system time-zone data. After every PostgreSQL image update, check:

```sql
SELECT name, utc_offset, is_dst FROM pg_timezone_names WHERE name = 'Africa/Cairo';
```

The offset must match Egypt's current rule. If Egypt changes its rules,
update the database image (and the browsers used for the deadline form).
Stored instants are unaffected; only displayed Cairo times and dates change.

## Migrations

M5.1–M5.5 are reversible while unused. Each downgrade refuses (online and
in offline `--sql` mode) once its data exists, because the data or the
append-only audit history would be lost. Restore from backup instead of
downgrading a used database.

## Test-only setting

`RFQ_MIN_DEADLINE_SECONDS` (default 3600) may differ only with
`APP_ENV=test`; any other environment refuses to start. The browser tests
pass `--rfq-min-deadline-seconds 60` to `scripts/e2e_server.py serve`.
