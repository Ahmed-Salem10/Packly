# Production datastores: TLS, credentials, rollout and rollback

Phase 2, Step 2.8 (H1, H2, H5, H9, H10). This describes what the application
**requires** from its hosting. No hosting provider is chosen; nothing here has
been deployed. Every requirement below is enforced at startup with
`APP_ENV=production` and refused with a fixed message that never contains a
URL, password, path or certificate.

## 1. Environment variables (names only; never commit values)

| Variable | Production rule |
|---|---|
| `DATABASE_URL` | `postgresql+asyncpg://user:password@host:port/db`. **No TLS query parameters** (`ssl`, `sslmode`, `sslrootcert`, `sslcert`, `sslkey`, `sslnegotiation`, `direct_tls`, any case): refused, because TLS is set by the application, not the URL. Other parameters are kept |
| `DATABASE_SSL_ROOT_CERT` | **Required.** Absolute path of the PostgreSQL server's CA certificate (PEM). Only this CA is trusted for the database (D1) |
| `REDIS_URL` | `rediss://[user]:password@host:port/db`. `redis://` refused; password required (D3); numeric db; **no query string or fragment** (redis-py lets URL parameters override TLS settings) |
| `REDIS_SSL_CA_CERTS` | Optional. CA file for Redis, same checks as the database CA. When unset, the image's system trust store (Debian `ca-certificates`, verified present by CI) verifies Redis |
| `LLM_KEY` | Removed. Its presence, even empty, refuses startup (D5) |

Both datastores are always verified: certificate chain **and** host name,
TLS 1.2 minimum, no plain-text fallback, no option to turn verification off
(D2). The host name in the URL must be one the server certificate names.

Connection paths covered (all share `packly.core.tls`): the application
engine (`core/db.py`), Alembic migrations (`migrations/env.py`), the async
Redis client used for sign-in codes and limits (`core/redis.py`), and the
rate limiter's synchronous Redis pool (`core/ratelimit.py`).

## 2. CA file delivery

The CA file must be delivered as a **read-only mount** that the application
user (UID/GID 10001) does not own and cannot change. Startup refuses a CA file
that:

- is not an absolute path, missing, or not a regular file (symlinks are
  followed and both the link's and the target's directories are checked);
- is owned by the application user, or group/world-writable, or writable by
  the process (`os.access(W_OK)`, effective ids);
- sits in a directory the process can write to (it could be replaced);
- contains a private key, is not PEM, or contains no CA certificate.

Recommended: a secret/config volume mounted read-only (e.g. `/run/secrets`),
files owned by root, mode `0444`, directory `0555`.

**Limitation.** The checks see only what the kernel reports inside the
container. Write access from outside (another container, the host, a network
filesystem with its own permissions) cannot be detected; the read-only,
root-owned mount is the control. CI proves the checks as UID 10001 in the
real image, on a read-only volume (`tests/test_production_image.py`).

## 3. Hosting requirements (any provider)

- PostgreSQL 16 with pgvector, TLS enabled with a certificate naming the host
  used in `DATABASE_URL`; its CA certificate available to mount. Prefer
  rejecting non-TLS connections on the server too (`hostssl` only).
- Redis 7 (or a compatible service; see H7 note below) with TLS and
  `requirepass`/ACL user; certificate naming the host in `REDIS_URL`.
- A secret store for `JWT_SECRET_KEY`, `OTP_SECRET_KEY`, `RESEND_API_KEY`,
  the database and Redis passwords.
- An orchestrator that can mount a read-only CA file, run a one-off
  pre-flight container, and gate traffic on `/readyz`, keeping the previous
  version until the new one is ready.
- A reverse proxy terminating HTTPS; its addresses in `FORWARDED_ALLOW_IPS`.

H7 note: the sign-in code check relies on Redis 7's embedded Lua 5.1 (see
`docs/security/audit-2026-12-07.md`, I1). A managed "Redis-compatible"
service running another engine must be re-checked before use.

## 4. Rollout order

1. **Prepare (compatible with the running version):** provision the CA file
   and its read-only mount; set `DATABASE_SSL_ROOT_CERT`; switch `REDIS_URL`
   to `rediss://` with a password; remove `LLM_KEY`; confirm both servers
   accept TLS on the host names used. The previous image ignores
   `DATABASE_SSL_ROOT_CERT` and already accepts `rediss://`.
2. **Pre-flight** the new image with the production environment as a one-off
   container that serves no traffic:
   `python -c "from packly.core.config import get_settings; get_settings()"`.
   It exits non-zero with a fixed message on any configuration error.
3. **Migrate** (Step 2.8 adds no migration; the command is unchanged):
   `alembic upgrade head` from the new image, which now connects with
   verified TLS.
4. **Roll out** with `/readyz` gating traffic. `/readyz` checks the database
   and Redis, so a TLS or credential failure keeps the new version out of
   service while the old one keeps serving.

## 5. Failure symptoms and recovery (no lock-out)

| Failure | Symptom | Recovery |
|---|---|---|
| Configuration refused (CA missing/invalid/writable, `redis://`, no Redis password, TLS parameter in URL, `LLM_KEY` present) | Container exits at startup with a fixed message naming the variable; pre-flight fails | Fix the variable or mount, or keep/redeploy the previous image. No data to undo |
| Certificate does not name the host / wrong CA | `/readyz` 503; requests needing the datastore 503; error logged by type | Use the host name in the certificate or the right CA; or redeploy the previous image |
| Redis rejects credentials | `/readyz` 503; sign-in codes and rate limits unavailable | Correct the password; or redeploy the previous image |

## 6. Rollback

- Step 2.8 adds **no database migration**; no data or session state changes.
  Rollback is "redeploy the previous image" or `git revert` of the relevant
  commit (never a history rewrite).
- Redeploying the previous image restores connections **without**
  certificate verification. That reopens audit finding F1 and is acceptable
  only as a short, recorded emergency measure.
- There is deliberately no flag to disable verification in the new image.

## 7. Rotation

- **CA rotation:** mount a bundle containing both old and new CA, roll out,
  rotate the server certificate, then remove the old CA and roll out again.
- **Passwords:** update the secret, roll out; the old value stops working
  when the server-side credential is changed.
