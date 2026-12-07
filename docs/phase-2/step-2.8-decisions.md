# Phase 2, Step 2.8: decision record, review notes and risk table

Design: `docs/phase-2/design/phase-2.8-hardening.md` (Revision 4, approved
2026-12-07, D1–D9 as recommended). Branch `feat/phase-2.8-production-hardening`
from `main` `15a1651` (Step 2.7 merge, PR #9). Not deployed anywhere.

## 1. Decisions (D1–D9)

| # | Decision | Rationale | Evidence | Deviation |
|---|---|---|---|---|
| D1 | PostgreSQL trusts only `DATABASE_SSL_ROOT_CERT` (required); Redis trusts `REDIS_SSL_CA_CERTS` if set, else the system store | A dedicated CA cannot be satisfied by any public CA; Redis on managed services often uses public CAs | `test_context_with_a_ca_file_trusts_only_that_ca`, T3/T7, R3/R7 | redis-py adds a configured CA **on top of** the system store; we replace its context (`VerifiedSSLConnection`) so a configured CA is the only anchor |
| D2 | No TLS or authentication bypass in production | A bypass flag would be the easiest way to lose F1 | `test_settings_inventory_is_exact`, `test_every_production_configuration_builds_verifying_clients`, query parameters refused | none |
| D3 | Redis password always required | Unauthenticated Redis holds sign-in codes and limits | `test_redis_password_is_required_in_production`, R6 | none |
| D4 | API docs off only in production | Development keeps them; the contract is generated from `app.openapi()` | `tests/test_api_docs.py` | none |
| D5 | `LLM_KEY` refused when present | Unused secret; silent acceptance hides stale config | `test_config.py` LLM tests (env, dotenv, init) | none |
| D6 | Dependabot for `github-actions` | Keeps SHA pins current | `.github/dependabot.yml`, `test_dependabot_watches_github_actions` | Security updates are a repository setting for the owner |
| D7 | The owner runs the historical password check | `.env` is never read by the assistant | Script in the session scratchpad; result recorded in the audit | Pending the owner's run |
| D8 | No OTP comparison change; rationale and guard tests | See H7; Redis source now read | `tests/identity/test_otp_guard.py` | none |
| D9 | pip-audit 2.10.1 (OSV) + `npm audit`; fail High/Critical, unknown = High, ≤ 90-day ignores | | `test_check_vulnerabilities.py` (69), workflow | Markers stripped so every locked package is audited (found during implementation); OSV failure is exit 2 (infrastructure), not "treated as High" |

## 2. Discoveries during implementation

- The rate limiter (`core/ratelimit.py`, sync redis via `limits`) and Alembic
  (`migrations/env.py`) opened their own connections and would not have used
  TLS settings applied only to the main clients. Both now use `core.tls`;
  T9 runs `alembic upgrade head` against a server that rejects plain text.
- redis-py 8.1 `ConnectionPool.from_url` applies URL query parameters after
  keyword arguments (`ssl_cert_reqs=none` would win). Production builds pools
  from validated URL parts only and refuses any query string.
- `scripts/verify-image.ps1` failed on `main` (environment predated Phase 1;
  `httpx` flagged wrongly). Fixed and now run in CI on Ubuntu (PowerShell 7).
- pip-audit skips packages whose markers do not match the runner.
- Redis 7.4 source was read for H7 (`equalobj`, `luaV_equalval`, string
  interning with `step = 1`, `lua_pushlstring` for ARGV and replies).

## 3. Part B

| Item | Result |
|---|---|
| B1 Permission matrix | Every route classified (`test_char_routes.py`, anonymous 401 and refresh-cookie-only 401 on every protected route); org routes reconciled against the inventory by the organization/member/invitation matrices; **new:** every staff route from the inventory checked for anonymous 401, tenant owner 403, staff viewer 403 on write routes, allowed role passes (`test_staff_route_refusals`) |
| B2 Inventories | Route inventory (existing). **New** `tests/test_repository_inventory.py`: exact repository method inventory; tenant repositories must take the organization id, except five listed user-scoped methods keyed on the caller's own id; `AdminRepository` the documented exception |
| B3 Security review | Section 4 below |
| B4 Accessibility/responsive | axe (WCAG 2.1 AA) runs on every screen and dialog in the browser suite. **Added:** register, not-found, staff directory and staff organization page at 390 px, my invitations at 390 px, each also asserting no horizontal scrolling. Existing: members, drawer, switcher and dialogs at 390 px; 44 px touch targets on member actions |
| B5 Code splitting | Route-level `lazy` for every page behind sign-in. Entry chunk 650.1 kB → 605.6 kB (Vite, uncompressed); admin and organization pages are separate chunks (largest 14.1 kB). The remaining entry size is shared libraries (React, router, query, UI); further vendor splitting deferred (not required for correctness) |
| B6 Risk table | Section 5 |
| B7 Docs | This file, `PROGRESS.md`, READMEs, `.env.example`, `docs/operations/production-datastores.md`, `docs/security/dependency-audit.md`, audit report statuses |
| B8 Browsers | Full Chromium, Firefox and WebKit run in CI on the final head (see the PR) |

## 4. Security review of the final diff (B3)

| Area | Finding |
|---|---|
| TLS bypass / plain text | All four connection paths go through `core.tls`; contexts assert `CERT_REQUIRED` and `check_hostname`; asyncpg `ssl=SSLContext` has no plain-text retry (T4); Redis client never sends AUTH before TLS (R4). No code path reads TLS options from URLs in production |
| Redis paths | Only `core/redis.py` (shared async client) and `core/ratelimit.py` (sync pool) construct clients; `limits` uses the given pool and never calls `from_url` when one is passed (source read) |
| Migrations | `migrations/env.py` uses `database_connect_args`; offline `--sql` mode opens no connection |
| Secret leakage | Every refusal is a fixed message; tests assert no URL, password, path or sentinel appears; the audit workflow uses no secrets; H6 prints one word |
| Admin authorization / tenant isolation | Unchanged by 2.8; strengthened by the B1 staff matrix and B2 inventory |
| Audit logging | Unchanged; staff reads still logged (existing tests) |
| CI permissions | Every workflow `contents: read`, no write scopes, no secrets, all actions SHA-pinned (`test_ci_workflow.py`) |
| Audit false negatives | Markers, partial reports, version mismatches, skipped packages, OSV failures all fail closed (exit 2); unknown severity fails (exit 1) |
| Docker image | Non-root 10001, read-only CA mount verified, system CA bundle present (> 50 certs), docs 404, misconfigurations refused (verify-image, 67 checks) |
| Rollback | No migration; previous image restores service but reopens F1 (documented) |

Residual: `filelock` Moderate/Low findings (development only). Write access to
the CA from outside the container is undetectable (documented limitation).

## 5. Phase 2 risk table (B6)

| Risk | Likelihood | Impact | Handling | Status |
|---|---|---|---|---|
| Datastore certificate does not name the configured host | Medium | Service unavailable | Fails closed; pre-flight and `/readyz` gating; doc section 5 | Open until hosting chosen |
| CA mount writable from outside the container | Low | Trust anchor replaced | Read-only root-owned mount required; checks inside container | Hosting requirement |
| Rollback to pre-2.8 image | Low | Verification lost (F1) | Documented as emergency-only | Accepted |
| New advisory without a fix | Medium | CI blocked | Reviewed, expiring ignore entry | Process in place |
| OSV / npm registry outage | Medium | Audit job fails (exit 2) | Rerun; never treated as clean | Accepted |
| Managed Redis with another Lua engine | Low | H7 rationale invalid | Re-check before use | Recorded assumption |
| Historical dev password reused locally (F5) | Low | Local DB exposure | H6 check by the owner | Pending owner run |
| Rate limiter blocks the event loop when Redis is slow | Medium | Latency | Known limitation (README) | Open (Phase 3) |
| No backups, monitoring or secret rotation procedure | High until hosting | Data loss / slow detection | Phase 3 operations scope | Open |
| Validation errors echo input | Low | Reflected data in API errors | Known limitation (README) | Open |

## 6. Requirement coverage (H1–H10)

| Item | Implementation | Tests / evidence |
|---|---|---|
| H1 PostgreSQL TLS | `core/tls.py`, `core/config.py`, `core/db.py`, `migrations/env.py` | `test_tls_config.py` (validation, POSIX permission checks in Linux CI), `test_tls.py` (contexts, precedence, T1–T4 handshakes), `test_tls_integration.py` T5–T9 (real pg16, CI), `test_production_image.py` (UID 10001, read-only mount) |
| H2 Redis TLS + auth | `core/tls.py`, `core/redis.py`, `core/ratelimit.py`, `core/config.py` | `test_tls_config.py`, `test_tls.py` (snapshot, invariant, R1–R4), `test_tls_integration.py` R5–R7 (real redis 7) |
| H3 Docs off | `main.py` | `test_api_docs.py`, verify-image (404) |
| H4 Action pins | `.github/workflows/*.yml`, `dependabot.yml` | `test_ci_workflow.py` |
| H5 `LLM_KEY` removed | `core/config.py`, `.env.example`, READMEs | `test_config.py`, verify-image |
| H6 Historical password | Scratchpad script (owner runs) | Audit report F5 status |
| H7 OTP comparison | Rationale beside `_VERIFY` | `test_otp_guard.py` (script hash pin + guards) |
| H8 Dependency audit | `check_vulnerabilities.py`, `dependency-audit.yml`, ignore file | `test_check_vulnerabilities.py`, workflow run on the PR |
| H9 Image checks | `verify-image.ps1`, CI job "Production image and TLS integration" | 67 checks; Docker tests in CI |
| H10 Docs | This file and the documents listed in B7 | — |
