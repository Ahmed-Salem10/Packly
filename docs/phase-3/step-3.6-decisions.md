# Step 3.6: rate limits and provider protection (decisions)

## D3.10 revised: the existing limits keep their implementation

The design proposed replacing slowapi's synchronous Redis path for the
existing per-IP limits (sign-in, refresh, organization creation, member,
invitation and staff flood limits). This step does **not** replace them.

| Consideration | Finding |
|---|---|
| Are they distributed? | Yes. They already count in Redis, so every API process shares one budget. |
| The blocking concern (TD1) | Each check is one Redis round trip, bounded by 1 second socket timeouts (Step 2.2); with Redis down the check fails fast (503), it does not hang. |
| Cost of replacing | The limits sit on the sign-in and refresh paths and are tied into the Step 2.8 TLS work (the verified synchronous pool) and about 20 tests that pin their exact behaviour. Replacing them changes security-tested code for a latency gain that has not been measured as a problem. |
| Double counting | A new limiter beside the old one on the same routes would count each request twice. |

Decision: keep them unchanged. TD1 stays open in the risk register, to be
revisited with production latency data. New limits use the async limiter.
Each request is counted by exactly one limiter; a test checks this for the
webhook.

## What Step 3.6 adds

| Piece | Where | Behaviour |
|---|---|---|
| `async_ip_limit(limit, seconds, scope)` | `core/protection.py` | Sliding window in one Lua call on the async client, using Redis's own clock. Atomic: 40 concurrent hits against a limit of 5 admit exactly 5, and refused hits consume nothing. 429 `rate_limited` with `Retry-After`. Off when the IP limits are off (tests). Fails closed (503) when Redis is down. |
| Webhook limit | `POST /v1/webhooks/resend` | 300 per minute per IP (async limiter only; the slowapi decorator was removed). |
| `require_quota(action, subject, windows)` | `core/protection.py` over `core/user_limits.py` | Per-organization or per-user product quota; 429 `quota_exceeded` with `Retry-After`; other tenants are unaffected. Used by expensive operations (Step 3.7). |
| `CircuitBreaker(provider)` | `core/protection.py`, used by `email.send` | Shared in Redis by every worker. Opens after 5 consecutive transient failures for 60 s, then lets exactly one probe through (half-open); success closes it, failure re-opens it. While open, `email.send` is retried with `provider_circuit_open` and the provider is not called. If Redis is down the breaker lets calls through: it protects the provider and must not become a second outage. |
| `rate_limited_total{limiter}` | every limiter | Counted for slowapi 429s (`ip`), the flood limits (their scope), user and organization limits (their action), the async limiter (its scope) and breaker refusals (`circuit:<provider>`). |
| `circuit_breaker_open{provider}` | breaker | 1 while open or probing. |

## Unchanged

OTP quotas, refresh limits, CSRF, the flood limits and their responses. The
existing rate-limit tests run unmodified.
