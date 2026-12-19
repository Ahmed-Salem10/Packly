# Email delivery (Phase 3, Step 3.4; Phase 7.2)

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
window (8 attempts, exponential backoff with full jitter from 30 s, capped at
30 min) adds up to about one hour of backoff; an open circuit breaker defers
without using attempts.

Phase 7.2 additions:

- **Staleness guard.** A message queued more than `EMAIL_MAX_SEND_AGE_HOURS`
  (12) ago, by the database clock, is never sent: it is closed `cancelled`
  with `last_error_code = 'expired'`. 12 hours is below the provider's 24 h
  idempotency window (a later send could duplicate one that went out) and
  far above the retry window. It is also what makes a restored backup safe:
  an old queued message is not sent late.
- **Tags.** Every send carries `packly_message=<message id>` and
  `packly_kind=<kind>`, echoed by every delivery event.
- **Orphaned messages.** The hourly `maintenance.purge_jobs` closes a
  `queued` message older than one hour whose `email.send` job is no longer
  queued or running (it died by lease expiry or timeout on its last attempt,
  or was purged) as `failed` / `send_job_ended`, so it is visible and later
  removed instead of staying `queued` forever.

## Failure classification

| Provider answer | Classification | Result |
|---|---|---|
| Timeout, connection error, 5xx, 429 (honours `Retry-After`) | transient | retried; `failed` after the last attempt |
| 409 `concurrent_idempotent_requests` | transient | retried after 5 s |
| 409 other, 4xx, malformed success | permanent | message `failed`, job `dead` |
| Circuit breaker open | not called | deferred (no attempt used) |

The same rule (`classify_status`: 429 and 5xx transient, every other 4xx
permanent) classifies sign-in code failures.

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
- the message is found by its `packly_message` tag first (so an event that
  overtakes the send handler is applied, and a `queued` message can move
  straight to `delivered`), then by the provider message id;
- `email.bounced` with a permanent (or unspecified) bounce type and
  `email.complained` add a suppression for the address hash; a
  `Temporary` bounce does not;
- `email.suppressed` (the provider refused to send because the address is
  on its own suppression list) closes the message as `suppressed`;
- `email.delivery_delayed` and `email.sent` change nothing and are counted;
- only `delivered` means the receiving server accepted the message. A
  successful API call (`sent`) is never treated as delivery;
- no CSRF (outside `/v1/auth`, no cookies); rate limited per IP.

**Production requires `RESEND_WEBHOOK_SECRET`** (Phase 7.2): the API and the
worker refuse to start without it, because without the webhook bounces and
complaints are never recorded.

To enable (founder-operated, see the checklist below): create the webhook in
Resend for `https://<api host>/v1/webhooks/resend` with events
`email.delivered`, `email.bounced`, `email.complained`, `email.failed`,
`email.suppressed` and `email.delivery_delayed`; set
`RESEND_WEBHOOK_SECRET` to its signing secret; restart the API. To rotate: add the new endpoint secret in Resend, deploy the new
value (Resend signs with both during rotation), then remove the old one.

## Sign-in codes (inline path)

Audit (Phase 7.2) of the inline path, `POST /v1/auth/email/otp/request`:

| Question | Answer |
|---|---|
| Where is the code generated? | `identity/utils/otp.py` `generate_otp()`, in the request |
| Where is Resend called? | `identity/email_sender.py` `ResendEmailSender.send_otp`, inline, one HTTPS request, 5 s total bound |
| Does the request wait? | Yes. A code is stored (Redis, hashed) only after the provider accepted the message, so a failed send leaves the previous code valid |
| Timeout, rejection, 5xx? | 503 `email_unavailable`; the per-address cooldown is released so the user can retry at once; no code stored |
| Duplicate requests? | The cooldown is reserved atomically (Redis Lua) before sending: concurrent requests send exactly one code |
| Can a retry send an expired or superseded code? | No: there are no retries. A new request generates a new code (new idempotency key), which replaces the previous one only once it was accepted |
| Delivery events authenticated and idempotent? | Yes (Svix signature, event id stored with the effect) |
| What is logged? | A masked address and the outcome. Never the code, the key, headers or the body |

Phase 7.2 changes on this path: the shared circuit breaker is checked first
(while open, the request fails at once with 503 instead of waiting on a
provider known to be down); each failure is classified transient or
permanent in `email_otp_failures_total{classification}` and in the error
text; every request carries `Idempotency-Key: otp:<uuid4>`; the message is
tagged `packly_kind=otp`.

Email failure never authenticates anyone and never invalidates a valid
security state: the code store, cooldowns, attempt limits and expiry are
unchanged, and delivery state is kept apart from authentication.

Open decision (founder): sign-in codes are sent even to a suppressed
address (a hard bounce or complaint). Refusing them would lock the person
out; sending them can hurt sender reputation. The current behaviour is
unchanged.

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

## Monitoring

| Metric | Meaning |
|---|---|
| `email_send_total{kind,outcome}` | sends by kind; outcomes `sent`, `retried`, `failed`, `deferred`, `expired`, `suppressed`, `cancelled` |
| `email_otp_failures_total{classification}` | sign-in code failures: `transient` (outage), `permanent` (configuration: key, sender domain), `circuit_open` |
| `provider_calls_total{provider="resend",outcome}` | every provider call: `ok`, `transient`, `permanent`, `error` |
| `circuit_breaker_open{provider="email"}` | 1 while the breaker refuses calls |
| `email_webhook_events_total{event_type,result}` | webhook events: `applied`, `unmatched`, `observed`, `ignored`, `duplicate`, `refused`, `invalid` |

Alert on: any `permanent` sign-in code failure (configuration); the breaker
open for more than 5 minutes; `refused` webhook events rising (wrong secret
or probing); no `email.delivered` events for a day while mail is sent.

`/readyz` checks only the database and Redis. It never reports email as
healthy: email health is read from the metrics above.

## Domain authentication (SPF, DKIM, DMARC): founder-operated

Nothing here has been configured: no domain is chosen, nothing in DNS was
changed, and `EMAIL_FROM` is a placeholder until the founder supplies the
verified domain. Production refuses the placeholder `your-domain` and
Resend's shared testing domain `resend.dev`.

1. **Choose a sending subdomain** (recommended, e.g. `mail.<your domain>`)
   so marketing or other mail never shares reputation with sign-in codes.
2. **Add the domain in Resend** (Domains > Add). Resend shows the exact DNS
   records to create. Copy them from Resend; do not invent values:
   - DKIM: a TXT record (`resend._domainkey...`) with the public key;
   - SPF: an MX and a TXT record on the bounce subdomain Resend names
     (Resend sends from its own return-path, so the root SPF record usually
     needs no change);
   - optionally a tracking CNAME (not needed: Packly does not track opens).
3. **Create the records at the DNS provider**, then press Verify in Resend.
   Check independently before relying on it:

   ```sh
   dig +short TXT resend._domainkey.<sending domain>
   dig +short TXT <bounce subdomain shown by Resend>
   dig +short MX  <bounce subdomain shown by Resend>
   ```

4. **DMARC.** Add a TXT record at `_dmarc.<organizational domain>`, starting
   in monitoring mode and tightening only after reports show every
   legitimate source passing:

   ```text
   v=DMARC1; p=none; rua=mailto:<reports mailbox>; adkim=s; aspf=r
   ```

   then `p=quarantine`, then `p=reject`. Check with
   `dig +short TXT _dmarc.<domain>`.
5. **Set** `EMAIL_FROM="Packly <no-reply@<verified sending domain>>"`.
6. **Verify end to end in staging** with a mailbox the founder controls:
   request a sign-in code, open the message, and check the received headers
   show `spf=pass`, `dkim=pass` and `dmarc=pass`.

## Founder-operated setup checklist

- [ ] Create the Resend account/team for production; enable two-factor
      authentication for every member.
- [ ] Verify the sending domain (above). Record the date and the result of
      the `dig` checks.
- [ ] Create a **sending-only** API key restricted to the verified domain;
      store it only in the production secret store as `RESEND_API_KEY`.
- [ ] Create the webhook (events above) for the production API host; store
      its signing secret as `RESEND_WEBHOOK_SECRET`.
- [ ] Give the API and the worker the same `EMAIL_PROVIDER`,
      `RESEND_API_KEY`, `EMAIL_FROM` and `RESEND_WEBHOOK_SECRET` (both
      validate them at startup).
- [ ] Allow outbound HTTPS from the API and worker to `api.resend.com:443`
      (the only egress email needs); inbound webhooks arrive through the
      public edge like any API request.
- [ ] In staging: send a code to a controlled mailbox; trigger Resend's test
      addresses for a bounce and a complaint and confirm the webhook marks
      them and adds suppressions; confirm the metrics move.
- [ ] Review the provider's rate limit for the account (default 10
      requests/s) against expected peak sign-ins.

## Triage

- `jobs_finished_total{kind="email.send",outcome="dead"}` rising: list dead
  jobs (`python -m packly.cli.jobs list --status dead`); the job's
  `last_error_code` tells provider 4xx (fix configuration or template) from
  exhausted retries (provider outage).
- After fixing the cause, `requeue` the dead job. A message already marked
  `failed` stays failed; queue a new message if the email is still needed.
- `email_otp_failures_total{classification="permanent"}`: the API key or the
  sender domain is wrong or revoked; sign-in is unavailable until fixed.
- A restored backup: see `docs/operations/backup-restore.md`. By default the
  restore cancels every queued message, so nothing restored is sent late.
