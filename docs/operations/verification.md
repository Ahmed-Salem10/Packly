# Factory verification (Phase 4, Steps 4.4–4.5)

Operations guide for the verification workflow: what the database
guarantees, the staff actions, monitoring, and the M4 migration and its
rollback. Requirements section 8 and technical design 3.3 and 3.6 are the
specification.

## Model in one paragraph

A **request** is history (`submitted`, `approved`, `changes_requested`,
`rejected`, `withdrawn`; kind `review` or `re_review`). A **grant** is the
current status (`review`, `override`, `migrated`); grants are never deleted,
revocation marks one inactive. A factory organization is verified **exactly
when** `organizations.verification_grant_id` points at an active grant of
its own; for factory organizations the database forces
`organizations.verified` to agree (CHECKs plus a composite foreign key),
even against direct SQL. Buyers keep the legacy flag.

## Staff actions (`/v1/admin/verification`)

| Action | Route | Role | Notes |
|---|---|---|---|
| Queue | `GET /requests` | staff viewer+ | open requests, oldest first |
| Request | `GET /requests/{id}` | staff viewer+ | full view: internal note, snapshot, documents, `conflict_of_interest` |
| Download a document | `GET /requests/{id}/documents/{file_id}/content` | staff viewer+ | only files attached to the request; audited `verification.document_viewed` before the bytes are sent |
| Review a document (T3) | `POST /requests/{id}/documents/{file_id}/review` | staff member+ | `accepted`, or `needs_changes` with a reason |
| Approve (T4/T8) | `POST /requests/{id}/approve` | staff member+ | every attached document accepted; a review also needs the PD-2 set |
| Request changes (T5) | `POST /requests/{id}/request-changes` | staff member+ | reviews only; at least one flagged document or a profile reason |
| Reject (T6/T9) | `POST /requests/{id}/reject` | staff member+ | a rejected re-review also revokes the grant (one event) |
| Organization history | `GET /organizations/{org_id}` | staff viewer+ | grants and requests |
| Revoke (T10) | `POST /organizations/{org_id}/revoke` | staff member+ | reason code; `other` needs a note shown to the factory; an open re-review is withdrawn by the system |
| Override (T11) | `POST /organizations/{org_id}/override` | **staff owner** | no active grant and no open request; a note is required |

Every write sends the request `version` the staff user saw (except revoke
and override); a stale version is 409 `version_mismatch`, a state that
changed is 409 `verification_state_changed`.

**Conflict of interest (PD-10).** A staff user who is, or was, a member of
the organization gets 403 `conflict_of_interest` on every write above. The
check runs on the server after the organization lock; refusals are logged
as `verification_conflict_refused` (ids only). Memberships that ended before
the audit trail existed (before Phase 2, Step 2.3) cannot be detected.

**Evidence exception (PD-22).** A re-review of a factory whose grant is
`migrated` or `override` needs the full document set. Staff may approve
without it only with `evidence_exception: true` and an internal note; the
approval stores the reason `evidence_exception` and the audit event shows
it.

**Legacy switch.** `PUT /v1/admin/organizations/{id}/verification` is
deprecated: buyers only. A factory organization answers 409
`verification_workflow_required`.

## Locking (R-LOCK, PD-3, PD-24)

While a request is open, `organizations.name` (factory orgs) and the
factory's `name`, `kind`, `governorate`, `address` and `city` cannot change
(409 `verification_field_locked`, on factory and staff routes alike).
On a verified factory, the owner's change of one of those fields is saved
and opens a re-review (T7); a member gets 403
`verification_owner_required`; a staff change is refused (409). Files
attached to any request cannot be deleted (409 `file_in_use`).

## Notifications (PD-11)

- Submission (T1, T7): staff members and owners, in-app.
- Re-review opened by an edit (T7): the factory's owners and members, in-app.
- Decisions (T4–T6, T8–T11): the factory's owners and members, in-app and
  email. Category `verification`, transactional (no opt-out). The email
  carries only a code-owned outcome, never factory text or notes.
- The email is queued in the decision's transaction and delivered by the
  retrying `email.send` job; a delivery failure never undoes a decision.
  Dead email jobs are handled with the existing job runbook.

## Monitoring

Metrics (internal metrics port):

- `packly_verification_open_requests` and
  `packly_verification_oldest_open_seconds` (sampled by the worker);
- `packly_verification_decisions_total{decision}` (counted after commit);
- `packly_verification_reconcile_issues{check}` (the hourly
  `verification.reconcile` job).

Alerts to configure with the monitoring backend (P7):

- any `packly_verification_reconcile_issues` above zero: page; the log event
  `verification_reconcile_issue` lists organization ids. The job never
  repairs anything: investigate from the audit trail;
- `packly_verification_oldest_open_seconds` above the review target (to be
  set by the owner; 3 working days suggested) for 1 hour.

## Migration M4 (`d5e1a7c3f9b4`) and rollback

M4 creates the tables, gives every factory with `verified = true` a
`migrated` grant (`granted_seq = 1`, organization `verification_seq = 1`),
sets the pointer, and only then adds the CHECKs and the foreign key, in one
transaction. Buyers are unchanged.

Before running it in an environment that has data:

1. Take a backup (`pg_dump`) and record the counts:
   `SELECT type, verified, count(*) FROM organizations GROUP BY 1, 2;`
2. Run the migration (migrations never run at application start).
3. Check: `SELECT count(*) FROM verification_grants WHERE kind = 'migrated';`
   equals the number of verified factories from step 1, and
   `SELECT count(*) FROM organizations WHERE type = 'factory' AND verified
   AND verification_grant_id IS NULL;` is 0 (the CHECK makes it so).

**Rollback.** M4's downgrade is refused once any request exists or any
grant other than an active `migrated` one; before that, it drops the new
objects and keeps the flags, restoring the pre-M4 state exactly. After real
use, rollback means restoring the step-1 backup (forward-only, technical
design 9). Never edit an applied migration.

## Reconciliation by hand

The checks of the `verification.reconcile` job
(`packly/src/packly/modules/verification/reconcile.py`, `CHECKS`) can be run
read-only in `psql`; each returns organization ids only.
