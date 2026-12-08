# Email delivery (Phase 3, Step 3.4)

## Two paths

| Mail | Path | Why |
|---|---|---|
| Sign-in codes | Inline in the request (unchanged since Phase 1) | A code is stored only after the provider accepted it; queuing would store codes before delivery |
| Everything else (invitations, ownership notices, later business mail) | `email_messages` row + `email.send` job on the `email` queue | Durable, retried, never blocks a request |

## Lifecycle of a business email

`queued` → `sent` → (`delivered` | `bounced` | `complained`), or `failed`,
`suppressed`, `cancelled`.

1. `queue_email()` adds the message and its job in the business
   transaction. The message stores the recipient's user id and a small
   context (organization name, role), never the address.
2. The handler reads the user's **current** address. A deleted user →
   `cancelled`. A suppressed address → `suppressed`. An opted-out category
   (not for security mail) → `cancelled`.
3. The provider call runs outside any transaction with
   `Idempotency-Key: email:<message id>`.
4. A guarded update records `sent` and the provider's message id.

Delivery is at least once at the job level; the idempotency key makes it
one email per message within the provider's 24-hour window. The job's retry
window (8 attempts, backoff 30 s doubling to 30 min) ends within about 4
hours.

## Failure classification

| Provider answer | Classification | Result |
|---|---|---|
| Timeout, connection error, 5xx, 429 (honours `Retry-After`) | transient | retried; `failed` after the last attempt |
| 409 `concurrent_idempotent_requests` | transient | retried after 5 s |
| 409 other, 4xx, malformed success | permanent | message `failed`, job `dead` |

Error codes are fixed identifiers (`provider_503`, `provider_422`). Provider
response text is never stored or logged.

## Webhook (`POST /v1/webhooks/resend`)

Off (404) until `RESEND_WEBHOOK_SECRET` is set. When enabled:

- Svix signature over the raw body, 5-minute timestamp tolerance, constant
  time comparison, any `v1` signature accepted (rotation);
- the event id is stored in the same transaction as the status change:
  duplicates and replays are no-ops;
- statuses only move forward (a late `delivered` never overwrites
  `bounced`);
- `email.bounced` with a permanent (or unspecified) bounce type and
  `email.complained` add a suppression for the address hash; a
  `Temporary` bounce does not;
- no CSRF (outside `/v1/auth`, no cookies); rate limited per IP.

To enable: create the webhook in Resend for `https://<api host>/v1/webhooks/resend`
with events `email.delivered`, `email.bounced`, `email.complained`,
`email.failed`; set `RESEND_WEBHOOK_SECRET` to its signing secret; restart
the API. To rotate: add the new endpoint secret in Resend, deploy the new
value (Resend signs with both during rotation), then remove the old one.

## Privacy

- `to_address_hash` is SHA-256 of a fixed prefix and the normalized
  address: pseudonymous, not anonymous. It is used only for suppression
  matching and is never returned by any API.
- Logs carry the message kind and outcome; the console provider logs a
  masked address and the subject, never the body.

## Retention

Finished messages 180 days; webhook event ids 30 days (the hourly
`maintenance.purge_jobs` run). Suppressions are kept until removed by an
operator.

## Triage

- `jobs_finished_total{kind="email.send",outcome="dead"}` rising: list dead
  jobs (`python -m packly.cli.jobs list --status dead`); the job's
  `last_error_code` tells provider 4xx (fix configuration or template) from
  exhausted retries (provider outage).
- After fixing the cause, `requeue` the dead job. A message already marked
  `failed` stays failed; queue a new message if the email is still needed.
