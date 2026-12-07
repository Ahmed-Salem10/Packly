# Phase 2, Step 2.8: hardening (design)

| | |
|---|---|
| Status | **Approved (Revision 4, D1–D9 as recommended); implemented on `feat/phase-2.8-production-hardening`.** Implementation notes and deviations: `docs/phase-2/step-2.8-decisions.md` |
| Revision | 4 (2026-12-07), consolidated; this is the only active version |
| Based on | Audit at `main` `4f45f9f`. Implementation based on `main` `15a1651` (Step 2.7 merged, PR #9; Step 2.6 merged as `ff3c5bd`, PR #8) |
| Inputs | `docs/security/audit-2026-12-07.md` (F1–F5, I1, unaudited areas); `docs/phase-2/phase-2-plan.md` row 2.8 |

Revision history (no superseded text is retained below):
1. Rev 1: first draft.
2. Rev 2: no production TLS or authentication bypass; PostgreSQL CA design;
   OTP comparison re-evaluated; dependency audit policy.
3. Rev 3: consolidated; CA-file permission checks, Lua 5.1 evidence,
   verified CLI flags, validation tests separated from handshake tests.
4. Rev 4: verified tool exit codes and report shapes, OSV alias
   resolution, CA permission checks run as UID 10001 on Linux, exact
   no-bypass test, image smoke scope stated.

## 1. Scope

Step 2.8 is the Phase 2 completion gate. Both parts are required.

**Part A — security hardening** (audit findings): H1–H10 (section 4).

**Part B — the planned completion gate** (plan row 2.8):

| # | Item |
|---|---|
| B1 | Full permission matrix over every route |
| B2 | Inventory tests: route inventory; repository `organization_id` inventory (`AdminRepository` is the documented exception) |
| B3 | Security review of the Phase 2 surface |
| B4 | Accessibility and responsive review of every screen |
| B5 | Code splitting (bundle 650.1 kB / 200.8 kB gzip after Step 2.7) |
| B6 | Phase 2 risk table |
| B7 | Docs: `PROGRESS.md`, READMEs, frontend README |
| B8 | Final full run on Chromium, Firefox and WebKit |

Out of scope: new infrastructure, new runtime dependencies, Phase 3 work.
Authentication, authorization, CSRF, tenant isolation and rate limiting are
not changed or weakened; their existing tests stay as they are.

## 2. Deployment assumptions

1. Production runs the Linux Docker image as UID/GID 10001 behind a
   TLS-terminating reverse proxy (already required).
2. PostgreSQL and Redis are reached over a network the application does
   not fully control. TLS with certificate and host-name verification, and
   Redis authentication, are mandatory in production. **There is no
   exception and no bypass setting.**
3. Server certificates name the host names used in `DATABASE_URL` and
   `REDIS_URL`.
4. The PostgreSQL CA certificate is available as a PEM file that the
   orchestrator can mount into the container as a file.

`APP_ENV=development` and `APP_ENV=test` (all of CI) are not affected: no
TLS setting is read and their containers stay on 127.0.0.1 without TLS.

## 3. Current verified state

| Area | Verified fact |
|---|---|
| Config validation | `core/config.py` checks only URL schemes (`postgresql+asyncpg://`; `redis://`/`rediss://`); production checks cover proxies, signing secrets, email provider |
| Database client | `core/db.py`: `create_async_engine(database_url, echo=False, pool_pre_ping=True)`, no `connect_args` |
| Redis client | `core/redis.py`: `Redis.from_url(redis_url, decode_responses=True, socket_timeout=2, socket_connect_timeout=2)` |
| Versions | SQLAlchemy 2.1.9, asyncpg 0.32.0, redis-py 8.1.0, uv 0.13.6, npm 11.16.0 (local) |
| asyncpg TLS | `ssl` accepts a mode string, `True`, or an `ssl.SSLContext`; default `'prefer'` (falls back to plain text). Documented `verify-full` + `sslrootcert` equivalent: `ssl.create_default_context(cafile=…)` with `check_hostname=True` |
| URL parameters | With fake URLs, `create_connect_args` passes `ssl=<mode>` to asyncpg and `sslmode=` as an unknown keyword |
| redis-py TLS | `SSLConnection` defaults: `ssl_cert_reqs='required'`, `ssl_check_hostname=True`, `ssl_ca_certs=None` (system store) |
| Docs | `main.py`: `FastAPI(title="Packly", lifespan=lifespan)` (defaults on) |
| CI actions | `actions/checkout@v6` ×3, `actions/setup-node@v6` ×2, `actions/upload-artifact@v5` ×1 by tag; `astral-sh/setup-uv` by SHA; `permissions: contents: read` |
| OTP verify | `utils/otp.py` `_VERIFY`: `HGET h`; refuse and delete when `a >= max`; `if stored == ARGV[1]` (candidate = HMAC-SHA256 hex computed in Python with the server key); wrong guess `HINCRBY a 1`, delete at `max`; all in one script |
| Redis scripting | Redis 7 (`redis:7-alpine` in Compose and CI) embeds Lua 5.1 (Redis docs) |
| Lua 5.1.5 source | `luaV_equalval`: strings use `default: return gcvalue(t1) == gcvalue(t2);` (reference equality). `luaS_newlstr` interns every string: sampled hash (`step = (l>>5)+1`), bucket walk with `ts->tsv.len == l && memcmp(...) == 0` |
| Lockfiles | `packly/uv.lock` (version 1, revision 5; 69 packages); `frontend/package-lock.json` (lockfileVersion 3; 478 entries) |
| pip-audit 2.10.1 | Supports `-r`, `--require-hashes`, `--disable-pip` (requires `--no-deps` or hashed requirements), `--no-deps`, `-s osv`, `-f json`, `-o`, `--ignore-vuln`, `--strict`. JSON vulnerabilities carry only `id`, `aliases`, `fix_versions`, `description`: **no severity** |
| OSV severity | Checked with a public test package: GHSA records carry `database_specific.severity` (e.g. `HIGH`, `MODERATE`); PYSEC records often do not; some aliases return 404 |
| uv export | `--format requirements.txt`, `--frozen`, `--all-groups`, `--no-emit-project`, `-o`; hashes included unless `--no-hashes` |
| npm audit | `--package-lock-only` uses only `package-lock.json`; `--json`; `--audit-level`; `--omit` |
| pip-audit exit codes (checked with public test packages) | `0` = no findings; `1` = findings **or** an error (an error writes no `-o` report). The exit code alone cannot separate the two |
| npm audit exit codes and JSON (checked with a public test package) | `0` = nothing at/above `--audit-level`; `1` = findings at/above it (also non-zero on errors). JSON: `metadata.vulnerabilities` counts per severity; `vulnerabilities.<pkg>.via[]` objects carry `severity`, `url` (GHSA link), `source`, `range` |
| CA permission checks on Linux | Run in a throwaway container from the local Packly image as UID/GID 10001 (`os.access(..., effective_ids=True)` supported): root 0444 and 0644 → accepted; group 10001 0640 → accepted; root 0664 → group-writable; root 0646 → world-writable and writable; owned by 10001 → refused; parent directory owned by 10001 → refused; symlink to a root 0444 file (Kubernetes layout) → accepted |
| Image smoke | `packly/scripts/verify-image.ps1` is a local PowerShell gate; it is **not** run in CI |

## 4. Part A requirements (H1–H10)

### H1. PostgreSQL TLS with CA and host-name verification (F1)

**Settings (read only when `APP_ENV=production`).**

| Variable | Rule |
|---|---|
| `DATABASE_URL` | Must not contain any TLS query parameter (`ssl`, `sslmode`, `sslrootcert`, `sslcert`, `sslkey`, `sslcrl`); TLS is configured only through the CA setting |
| `DATABASE_SSL_ROOT_CERT` | Required. Absolute path to a PEM file with the CA certificate(s) that sign the database server certificate |

**TLS context.** At startup: `ctx = ssl.create_default_context(
ssl.Purpose.SERVER_AUTH, cafile=DATABASE_SSL_ROOT_CERT)`; assert
`ctx.verify_mode == ssl.CERT_REQUIRED` and `ctx.check_hostname is True`;
set `ctx.minimum_version = ssl.TLSVersion.TLSv1_2`. Only that CA file is
trusted (not the system store). `core/db.py` passes `connect_args={"ssl":
ctx}`, so asyncpg only attempts TLS, verifies the chain against the CA and
the `DATABASE_URL` host name against the certificate, and never falls back
to plain text. Connection-time failures use the existing
database-unavailable path (503; logged by exception type only).

**CA file delivery.** The certificate is public, but replacing it would let
an attacker impersonate the database, so its integrity is protected:
mounted read-only as a file (for example a Docker/Kubernetes secret or
config volume), never passed as an environment-variable value, never baked
into the image or committed. Rotation: replace the mounted file and
restart.

**CA file checks (production startup; each failure is a fixed
`ConfigError` naming `DATABASE_SSL_ROOT_CERT` only).** `os.stat` follows
symlinks (Kubernetes projects secrets through symlinks), then:

| Check | Refuse when | Why |
|---|---|---|
| Path | not absolute; missing; not a regular file | misconfiguration |
| Readable / parseable | `ssl.SSLError` from `load_verify_locations`, or no certificate loaded (`get_ca_certs()` empty) | wrong or empty file, key instead of certificate |
| Owner | `st_uid` equals the process's effective UID | the owner can `chmod` and rewrite it |
| Group write | `S_IWGRP` set | another member of the group could rewrite it |
| World write | `S_IWOTH` set | anyone could rewrite it |
| Effective write access | `os.access(path, os.W_OK, effective_ids=True)` is true | catches ACLs, supplementary groups and root; on a read-only mount it is false (`EROFS`) |
| Parent directory | `os.access(dirname, os.W_OK, effective_ids=True)` is true | the file could be replaced even if it is not writable |

Limitations (documented in `docs/operations/production-datastores.md`):
these checks see only what the running process can see. They cannot
detect another host or container with write access to a shared or network
filesystem, or a writable underlying volume mounted read-only here. The
defensible baseline is therefore a **read-only mount owned by root (or
another non-app UID)**: Docker secrets (`/run/secrets`, mode 0444, root)
and Kubernetes secret/config volumes (read-only, root-owned, `defaultMode`
without group/world write) pass; a mount with group-write mode or owned by
UID 10001 is refused. The checks run only in production (Linux); they are
not run on Windows.

**Development and CI.** `DATABASE_SSL_ROOT_CERT` is not read; no
`connect_args`; behaviour unchanged.

**Tests — configuration validation** (`tests/test_config.py`, no network):

- production refuses: missing variable; relative path; missing file;
  directory; empty file; non-PEM file; a PEM private key; each TLS query
  parameter in `DATABASE_URL`;
- production refuses (POSIX only, skipped on Windows with the reason
  recorded): file owned by the current UID; group-writable; world-writable;
  writable via `os.access`; writable parent directory. The tests create
  files with `chmod` and, for the owner case, use the current UID; a
  read-only-mount case is simulated by monkeypatching `os.access`;
- production accepts a valid CA file that passes every check;
- every refusal has a fixed message and contains no fabricated URL
  password;
- development and test ignore the variable; `create_connect_args` shows no
  `ssl`.

**Tests — TLS context unit:** the built context has `CERT_REQUIRED`,
`check_hostname=True`, minimum TLS 1.2, and `get_ca_certs()` equals the CA
file's certificates (nothing from the system store).

**Tests — TLS handshake (real TLS over 127.0.0.1, no PostgreSQL server).**
A test CA, a second unrelated CA, and server certificates are generated in
the test with `cryptography` (already a dependency). An asyncio server
reads PostgreSQL's 8-byte `SSLRequest`, answers `S`, and performs the TLS
handshake with the chosen certificate; it records every byte received.
`asyncpg.connect(host=…, ssl=ctx)` with the production context:

| Case | Server | Expected | Proves |
|---|---|---|---|
| T1 | cert from test CA, SAN = host used | handshake completes (connection then fails at the protocol stage, which the test expects) | a correctly signed, correctly named certificate is accepted |
| T2 | cert from test CA, SAN = other name | `ssl.SSLCertVerificationError` (host-name mismatch) | host-name verification |
| T3 | cert from the unrelated CA, SAN = host used | `ssl.SSLCertVerificationError` (unknown CA) | CA verification; system store not used |
| T4 | answers `N` (no TLS) | connection error; server receives no further bytes after `N` | no plain-text fallback, no startup packet (credentials) sent |

These prove asyncpg's TLS behaviour with our context. They do not prove a
real PostgreSQL server's TLS configuration; that is covered by:

**Tests — real PostgreSQL over TLS (CI integration).** A CI step starts
`pgvector/pgvector:pg16` with `ssl=on` and a server certificate from a
CA generated in the job, connects with the production context (T5: right
host name succeeds and runs `SELECT 1`; T6: wrong host name fails). Runs
on GitHub Actions (Linux), not on Windows. The server key must be
readable only by the image's `postgres` user (PostgreSQL refuses a
group/world-readable key): the job writes it with mode 0600 and the
container user's UID, which is read from the image during the step rather
than assumed.

**Image smoke** (H9): startup-validation cases in the real image; see H9
for what it does and does not prove.

### H2. Redis TLS, verification and authentication (F1)

**Production rules (no exception).**

| Rule | Refuse when |
|---|---|
| Scheme | not `rediss://` |
| Authentication | no password in the URL, or an empty password (`rediss://:pw@…` or `rediss://user:pw@…`) |
| Weakening parameters | `ssl_cert_reqs` present with any value other than `required`; `ssl_check_hostname` present with a false value |
| `REDIS_SSL_CA_CERTS` (optional) | set but failing any H1 CA-file check |

`core/redis.py` passes `ssl_cert_reqs="required"`, `ssl_check_hostname=True`
and, when set, `ssl_ca_certs=REDIS_SSL_CA_CERTS` explicitly in production
(not relying on library defaults). When `REDIS_SSL_CA_CERTS` is unset, the
system trust store verifies the server (D1).

**Development and CI.** Unchanged (`redis://` on 127.0.0.1, no password).

**Tests — configuration validation:** production refuses each row above
and every H1 CA-file case for `REDIS_SSL_CA_CERTS`; accepts
`rediss://:pw@cache.example.invalid:6380/0` with and without a CA file;
messages contain no password or host. The existing
`test_rediss_is_accepted` stays.

**Tests — no bypass.** Two complementary tests, no name heuristics:

1. *Exact settings snapshot:* the test holds the complete, sorted list of
   `Settings` field names (and the refused legacy names). Any added,
   removed or renamed field fails the test, so every new setting is seen
   and justified in review.
2. *Behavioural invariant:* for production settings, the test calls the
   single construction points (`build_database_connect_args(settings)`
   and `build_redis_client(settings)`) while varying every other field
   through representative valid values (development-only fields set,
   optional fields set and unset). In every case the database argument is
   an `SSLContext` with `CERT_REQUIRED`, `check_hostname=True`, TLS ≥ 1.2
   and only the configured CA, and the Redis client is an `SSLConnection`
   with `ssl_cert_reqs='required'`, `ssl_check_hostname=True` and a
   password. A future setting that weakened TLS would have to change one of
   these construction functions, which this test exercises.

**Tests — client construction:** the production client's connection class
is `SSLConnection` with `ssl_cert_reqs='required'` and
`ssl_check_hostname=True`, and `ssl_ca_certs` equals the configured file.

**Tests — TLS handshake (real TLS over 127.0.0.1, no Redis server).**
Redis TLS starts with the handshake (no upgrade request). An asyncio TLS
server with generated certificates; the production client (with
`ssl_ca_certs` = test CA):

| Case | Server | Expected | Proves |
|---|---|---|---|
| R1 | cert from test CA, right host name | handshake completes; the first command received inside TLS carries the configured credentials (`AUTH`, or `HELLO … AUTH` if RESP3 is enabled) | TLS accepted; credentials sent only inside TLS |
| R2 | wrong host name | certificate verification error | host-name verification |
| R3 | unrelated CA | certificate verification error | CA verification |
| R4 | plain TCP server (no TLS) | connection error; server receives no plain-text `AUTH` | no plain-text fallback |

Whether a real Redis server *requires* authentication is a server
setting, not something the client can enforce; the client side is
enforced by the configuration rule above.

### H3. API documentation off in production (F2)

`FastAPI(..., docs_url=None, redoc_url=None, openapi_url=None)` when
`settings.is_production`; unchanged elsewhere. `openapi.json` keeps being
generated from `app.openapi()` by `tests/test_openapi.py`; `npm run
api:check` is unaffected.

Tests: a production app returns 404 for `/docs`, `/redoc`,
`/openapi.json`, `/docs/oauth2-redirect`; a development app returns 200
for `/docs`; `app.openapi()` still returns the schema under production
settings.

### H4. Pin GitHub Actions to full commit SHAs (F3)

For each action, resolve the tag with `gh api
repos/<owner>/<repo>/git/ref/tags/<tag>` (dereference annotated tags),
cross-check with `git ls-remote --tags https://github.com/<owner>/<repo>`,
and write `uses: owner/repo@<40-hex> # v<exact version>`. Intended major
versions are preserved: checkout v6, setup-node v6, upload-artifact v5;
setup-uv keeps its existing SHA (gains a version comment). New jobs in this
step (H1 TLS integration, H8 audit) follow the same rule.

Test `tests/test_ci_workflow.py`: every `uses:` in
`.github/workflows/*.yml` that is not a local `./` path matches
`owner/repo@<40 lowercase hex>` followed by `# v…`.

### H5. Remove `LLM_KEY` (F4)

Delete `llm_key` from `Settings`, `LLM_KEY` from `.env.example` and the
README; delete `test_llm_key_is_optional`. A present `LLM_KEY` (environment
or `.env`) is refused with a fixed message, like the existing
`IS_PRODUCTION` refusal (D5).

Tests: `Settings` has no `llm_key`; `LLM_KEY` in the environment and in a
`.env` file each raise `ConfigError`; the value is not in the message.

### H6. Historical development password check (F5)

Local only; prints one word; nothing written or transmitted.

1. A script in the session scratchpad (not the repository), run with
   `python -I`.
2. Reads the historical URL from Git (`git show <commit>:packly/.env.example`)
   and extracts the password in memory.
3. Reads `packly/.env` only for `POSTGRES_PASSWORD` and `DATABASE_URL`, in
   memory.
4. Compares with `hmac.compare_digest`; prints exactly `MATCH`, `NO MATCH`
   or `NOT SET`; exceptions reported by type only.

Run by you (D7). If `MATCH`: rotate the local database password (local
volume only; no history rewrite). The one-word result is recorded in the
audit report; if declined, F5 stays open and is recorded as declined.

### H7. Sign-in code comparison (I1): no code change; documented and guarded

**What the comparison is.** `stored == ARGV[1]` inside the `_VERIFY` Lua
script compares two 64-character hex HMAC-SHA256 values: the stored HMAC
of the issued code and the HMAC of the candidate, computed in Python with
the server key. Python's `hmac.compare_digest` cannot run inside Redis.

**What was verified, and from where.**

| Claim | Source | Status |
|---|---|---|
| Redis 7 runs scripts on an embedded Lua 5.1 | Redis documentation | documented, not inspected in Redis source |
| In Lua 5.1.5, `==` on two strings compares object pointers (`luaV_equalval`, `default: return gcvalue(t1) == gcvalue(t2);`) | upstream Lua 5.1.5 `lvm.c` | read |
| In Lua 5.1.5, every string is interned by `luaS_newlstr`, which compares bytes with `memcmp` only against existing strings of equal length in the same hash bucket | upstream Lua 5.1.5 `lstring.c` | read |
| `OP_EQ` reaches `luaV_equalval` through the `equalobj` macro (`ttype(o1) == ttype(o2) && luaV_equalval`) | Redis 7.4 `deps/lua/src/lvm.h` | read (implementation) |
| Redis creates `ARGV` entries and converts the `HGET` reply with `lua_pushlstring` (so both are interned as above) | Redis 7.4 `script_lua.c` | read (implementation) |
| Redis's bundled Lua keeps pointer equality; its `lstring.c` hashes every byte (`step = 1`, upstream uses `(l>>5)+1`) and compares bucket entries with `len == l && memcmp` | Redis 7.4 `deps/lua` | read (implementation) |

**Conclusion, conditional on the unread rows.** The `==` itself does not
compare bytes. A byte comparison (`memcmp`) can happen while the `HGET`
result is interned, and only if it falls in the same hash bucket as an
existing equal-length string such as `ARGV[1]`. Whether that `memcmp`'s
timing depends on the data is a property of the C library and was not
measured. Either way, the only values that can be compared are the two
HMAC hex strings; the raw code never enters Redis (guarded below).

**Why no code change.**

- The attacker submits codes, not HMACs, and does not hold the server key.
  Under the standard assumption that HMAC-SHA256 behaves as a
  pseudorandom function, a timing difference that depends on a shared
  prefix of the two HMACs does not let the attacker choose or steer that
  prefix. This is a cryptographic argument, not a measurement.
- Each guess costs one of `max_attempts`, checked before the comparison
  and counted in the same atomic script (guarded below).
- A comparison loop added to the script would run after the `HGET` result
  is already interned, so it would not remove the interning comparison
  described above.
- Comparing in Python would need a second round trip and would break the
  single atomic check-count-consume step that the attempt budget relies on.

**Guard tests** (`tests/identity/test_otp_guard.py`, against the test
Redis): they protect exactly the properties the rationale depends on.

| Property | Test |
|---|---|
| Only HMACs reach Redis | spy on the registered `_VERIFY` script: `ARGV[1]` is 64 lowercase hex and differs from the submitted code |
| The raw code is never stored | after issuing, the code hash fields contain 64-hex `h` and integer `a` only; the plain code appears in no value under the OTP keys |
| Budget checked before comparing | set `a = max` on a live code; submitting the correct code returns false and deletes the key |
| Wrong guesses counted atomically | `max` concurrent wrong guesses followed by the correct code: the correct code is refused; `a` never exceeds `max` |
| Correct code consumed once | correct code with `consume=True` succeeds once; the second attempt fails |

The rationale is written beside `_VERIFY` and in
`docs/security/audit-2026-12-07.md` (I1). It must be revisited if raw codes
are ever stored, the script engine changes, or a managed Redis-compatible
service is used.

### H8. Dependency vulnerability audit

**Inputs.** Exactly what CI installs: `packly/uv.lock` (all groups,
including dev tools that run in CI) and `frontend/package-lock.json`
(dependencies and devDependencies).

**CI job `dependency-audit`** (pull requests, pushes to `main`, weekly
`schedule`, manual dispatch; actions pinned per H4):

1. `uv export --frozen --all-groups --format requirements.txt
   --no-emit-project -o req.txt` (reads the lockfile only; hashes
   included).
2. `uvx --from pip-audit==2.10.1 pip-audit -r req.txt --require-hashes
   --disable-pip --no-deps -s osv -f json -o pip-audit.json` (no
   installation or resolution; flags verified for 2.10.1).
3. `npm audit --package-lock-only --json > npm-audit.json` (lockfile only,
   no `node_modules`, no install scripts; Node pinned by `setup-node`).
4. `scripts/check_vulnerabilities.py` (standard library) applies the
   threshold and the ignore policy and fails the job when needed; both
   JSON reports are uploaded as artifacts (7 days).

**Exit-code handling.** Both tools exit 1 when they find anything, and
pip-audit also exits 1 on errors, so steps 2 and 3 record their exit codes
(`set +e`, saved to files) instead of failing immediately. Step 4 decides:

- it fails if a tool's exit code is neither 0 nor 1, if a report file is
  missing, unparseable or not the expected shape, or if pip-audit's report
  covers fewer packages than `req.txt` lists (an error produces no report;
  a partial run must not pass);
- it fails if a tool exited 1 but its report holds no finding (an
  unexplained failure);
- otherwise it applies the threshold and the ignore policy below.

**Severity and threshold: fail on High and Critical.**

- npm: `metadata`/`vulnerabilities[*].severity` from `npm audit` (`low`,
  `moderate`, `high`, `critical`).
- Python: pip-audit reports no severity. For each finding the script
  builds the id set {reported id} ∪ pip-audit's `aliases`, fetches
  `https://api.osv.dev/v1/vulns/<id>` for each, adds each record's own
  `aliases`, and fetches any newly found GHSA ids (one level, no further
  recursion). A 404 for an id is ignored (verified: some aliases are not
  OSV records). The severity is the **highest**
  `database_specific.severity` among the GHSA records found (`LOW`,
  `MODERATE`, `HIGH`, `CRITICAL`). If no GHSA severity is found, or OSV
  answers with anything other than 200/404, the finding is treated as
  **High** (fail
  closed). Only advisory ids are sent in this step.
- Medium/Moderate and Low are listed in the job summary and do not fail.

**Reproducibility.** Pinned tool versions and lockfiles make the *inputs*
reproducible. The *results* are not: advisory databases change, so a
commit that passed can fail later. That is intended (the weekly run exists
to catch it); each run's reports are kept as artifacts with the date.

**Ignore policy** (`security/vulnerability-ignores.toml`, changed only
through reviewed pull requests):

```toml
[[ignore]]
id = "GHSA-xxxx-xxxx-xxxx"   # as reported (GHSA, PYSEC or CVE)
package = "name"
ecosystem = "pypi"           # or "npm"
reason = "Not reachable because … (evidence)"
approved_by = "maintainer handle"
added = 2026-12-07
expires = 2027-03-07         # at most 90 days after `added`
```

Enforced by the script (with unit tests): all fields present; `expires` ≤
`added` + 90 days; an expired entry fails the job; an entry matching no
current finding fails the job (stale entries are removed); no wildcards;
matching is by exact id or alias and package.

**Data sent outside the repository.**

| Step | Destination | Sent | Not sent |
|---|---|---|---|
| pip-audit `-s osv` | `api.osv.dev` | package names and exact versions | source code, hashes, environment, secrets |
| severity lookup | `api.osv.dev` | advisory ids | anything else |
| npm audit | npm registry advisory endpoint | the lockfile's dependency tree (names, versions, relationships) and npm client metadata | source code, `.env`, secrets |
| `uvx` | PyPI | download request for pip-audit 2.10.1 | project data |

`--no-emit-project` keeps the project itself out of `req.txt`. Nothing runs
locally or in CI before approval. Documented in
`docs/security/dependency-audit.md`.

**Tests:** unit tests for `check_vulnerabilities.py` with recorded JSON
fixtures: High fails; Critical fails; Moderate passes with a summary line;
missing severity fails; valid ignore suppresses; expired ignore fails;
stale ignore fails; over-90-day ignore fails; malformed ignore file fails;
exit code 2 fails; exit 1 with an empty report fails; a missing or
truncated pip-audit report fails; OSV alias resolution picks the highest
GHSA severity; OSV 404 on an alias is ignored; OSV 5xx is treated as High.
OSV and npm responses are recorded fixtures (no network in unit tests).

### H9. Image smoke updates

`packly/scripts/verify-image.ps1` (local PowerShell gate, run on the
built image; not part of CI today):

- the valid production environment uses `rediss://:pw@…` (black-hole host)
  and a generated test CA file mounted read-only, root-owned, mode 0444;
- new invalid cases, each expecting a non-zero exit, its fixed message and
  passing the existing secret-leak check: missing `DATABASE_SSL_ROOT_CERT`;
  TLS parameter in `DATABASE_URL`; unparseable CA file; CA file owned by
  UID 10001; group-writable CA file; `redis://`; `rediss://` without a
  password; `ssl_cert_reqs=none`; `LLM_KEY` set.

What it proves: startup validation in the shipped Linux image as UID
10001, including the permission checks on a real mount. What it does not
prove: TLS handshakes (the hosts are unreachable on purpose); those are H1
T1–T6 and H2 R1–R4. The run's output is attached to the PR as evidence.

### H10. Documentation

- `docs/security/audit-2026-12-07.md`: status per finding updated as each
  lands; H6 result or "declined"; I1 rationale.
- `docs/operations/production-datastores.md` (new): URL forms, CA file
  delivery, ownership and mount requirements, permission-check
  limitations, rotation, failure symptoms.
- `docs/security/dependency-audit.md` (new): the job, threshold, ignore
  policy, data sent.
- `packly/README.md`: environment table (`DATABASE_SSL_ROOT_CERT`,
  `REDIS_SSL_CA_CERTS`, production `REDIS_URL` rule, `LLM_KEY` removed).
- `PROGRESS.md`: Step 2.8 section with verified results only; Phase 2 is
  declared complete only after 2.6, 2.7 and 2.8 are merged and verified.

## 5. Implementation order

After Steps 2.6 and 2.7 merge, from the then-current `main`:

1. H5 (LLM_KEY) → H3 (docs off).
2. H1 → H2 (one configuration change, then the clients).
3. H7 guard tests and rationale.
4. H4 (pin actions) → H8 (audit job, ignore policy, first run recorded).
5. H9 image smoke; H10 docs.
6. Part B: B1–B7.
7. B8: final Chromium, Firefox and WebKit run (once, at the end).
8. PR; all required CI checks; merge pinned to the verified head; verify
   the merge commit on `origin/main`.

## 6. Risks

| Risk | Handling |
|---|---|
| Provider certificate does not match the host name used | Fails closed at first connection (503, logged by type); documented fix: use the certificate's host name |
| CA file missing or wrong | Startup refuses |
| CA file writable by the app or replaceable | Owner, group/world write, `os.access`, parent-directory checks; read-only root-owned mount required |
| Write access invisible to the process (shared/network filesystem) | Documented limitation; read-only mount is the baseline |
| Library default changes weaken Redis TLS | Explicit parameters plus construction test |
| Handshake tests differ across platforms | 127.0.0.1 and generated certificates only; real-server TLS tests run in Linux CI |
| Pinned action SHAs go stale | D6 |
| New advisory without a fix blocks CI | Ignore entry with evidence, approver, ≤ 90-day expiry |
| OSV unreachable during severity lookup | Infrastructure failure, exit 2 (fails closed, never clean); rerun |
| Lua engine differs on a managed Redis-compatible service | H7 rationale must be re-checked; recorded assumption |

### Deployment order and rollback

General rules: every H item lands as its own commit(s) and can be reverted
with `git revert` (no history rewrite). Step 2.8 adds **no migration**, so
no database rollback is ever needed. No change has a setting that disables
TLS or verification; recovery is always "fix the configuration" or
"redeploy the previous image".

**Production cut-over order** (H1/H2 are the only changes that can refuse
to start):

1. Before deploying the new image: provision the database CA file and the
   read-only, root-owned mount; switch `REDIS_URL` to `rediss://` with a
   password; confirm the Redis/PostgreSQL servers accept TLS on the host
   names used. The old image ignores `DATABASE_SSL_ROOT_CERT` and accepts
   `rediss://` with a password (already allowed), so this step is
   compatible with the running version.
2. Pre-flight the new image with the production environment as a one-off
   container (`verify-image.ps1` style, or `python -c "from packly.core.config
   import get_settings; get_settings()"`): it exits non-zero with a fixed
   message on any configuration error, without serving traffic.
3. Then roll out the new image with the orchestrator's health check
   (`/readyz`) gating traffic, keeping the previous version running
   until the new one is ready.

**Avoiding lock-out.**

| Failure | Symptom | Recovery |
|---|---|---|
| Configuration refused (missing/invalid CA, bad permissions, `redis://`, no password, TLS parameter in URL, `LLM_KEY` set) | New container exits at startup with a fixed message; pre-flight fails; old version keeps serving | Fix the variable or mount; or redeploy the previous image. Nothing to undo in data |
| TLS handshake fails (certificate does not name the host, wrong CA) | Readiness fails, requests get 503; old version keeps serving if the rollout is gated | Use the host name in the certificate or the correct CA; or redeploy the previous image (which does not verify — acceptable only as a temporary rollback, recorded as reopening F1) |
| Redis rejects credentials | Readiness fails; sign-in codes and rate limits unavailable | Correct the password in `REDIS_URL`; or redeploy the previous image |

Sessions and data are unaffected by any of these: no stored state changes.

**Per item.**

| Item | Compatibility | Rollback |
|---|---|---|
| H1/H2 | Development/test unchanged; production needs the step-1 prerequisites | Revert commit or redeploy previous image (see above) |
| H3 | Frontend uses the committed schema, not `/openapi.json` at run time | Revert commit |
| H4 | CI only; same action versions | Revert commit |
| H5 | A deployment that still sets `LLM_KEY` is refused at startup | Remove `LLM_KEY` (preferred) or revert |
| H7 | Tests and comments only | Revert commit |
| H8 | CI only | Fix forward or revert; never add an ignore entry to unblock an unreviewed finding |
| H9/H10 | Scripts and docs | Revert commit |
| B5 (code splitting) | Frontend only, served by the same backend | Revert commit |

## 7. Acceptance criteria (each with its evidence)

| # | Criterion | Evidence |
|---|---|---|
| A1 | Production PostgreSQL uses verified TLS with the dedicated CA; no plain-text fallback | H1 validation tests, context unit test, T1–T4 handshake tests and T5–T6 integration tests passing in CI; H9 image smoke output (local run on the built image) attached to the PR |
| A2 | Production Redis requires `rediss://`, certificate and host-name verification, and a password | H2 validation, construction, no-bypass and R1–R4 handshake tests passing in CI; H9 image smoke output attached |
| A3 | No production TLS or authentication bypass exists | H2 exact settings snapshot and behavioural invariant tests passing; review of `config.py` in the PR |
| A4 | Development and CI unchanged | Full backend suite, e2e DB tests and browser tests green with unchanged `.env.test.example` and CI service definitions |
| A5 | API docs off in production | H3 tests passing; `openapi.json` drift check unchanged |
| A6 | Every third-party action pinned to a verified full SHA | `tests/test_ci_workflow.py` passing; PR lists each tag → SHA with the `ls-remote` cross-check |
| A7 | `LLM_KEY` removed and refused | H5 tests passing; README and `.env.example` diff |
| A8 | Historical password check recorded | One-word result (or "declined") recorded in the audit report |
| A9 | OTP guard tests in place; rationale documented | `test_otp_guard.py` passing; rationale beside `_VERIFY` |
| A10 | Dependency audit fails on High/Critical with reviewed, expiring exceptions | `check_vulnerabilities.py` unit tests passing; `dependency-audit` job run on the PR with reports attached; first results recorded |
| A11 | Original completion gate B1–B7 done | Tests (matrix, inventories) passing; review notes, bundle sizes, risk table and docs in the PR |
| A12 | Full Chromium, Firefox and WebKit verification | B8: the CI browser job on the final head green with pass counts per browser |
| A13 | No message, log or CI output contains a URL password, host credential or certificate content | Leak assertions in every new validation test; image smoke leak check |

## 8. Decisions requiring approval

| # | Question | Recommendation |
|---|---|---|
| D1 | Which trust anchors are allowed? | PostgreSQL: only the CA file in `DATABASE_SSL_ROOT_CERT` (required). Redis: `REDIS_SSL_CA_CERTS` if set, otherwise the system trust store |
| D2 | Any exception to TLS or Redis authentication in production? | **No.** No bypass flag; verified TLS and Redis authentication are mandatory |
| D3 | Require a Redis password in production? | Yes, always |
| D4 | Disable API docs only in production? | Yes |
| D5 | Refuse a present `LLM_KEY` after removal? | Yes, with a fixed message |
| D6 | How are pinned actions kept current? | Enable Dependabot for `github-actions` (your repository setting) |
| D7 | Who runs the historical password check? | You, with `! python -I <script path>`; it prints one word |
| D8 | Change the OTP comparison? | **No code change**; document the Lua 5.1 rationale; add the H7 guard tests |
| D9 | Dependency audit approach and threshold | H8 job with pip-audit 2.10.1 (OSV) and `npm audit --package-lock-only`; fail on High/Critical (missing severity = High); reviewed ignore entries expiring within 90 days |

## 9. Unresolved assumptions and limitations

- Production hosting, network and TLS termination are undefined; H1/H2
  rest on section 2.
- Providers support TLS and their certificates name the configured hosts.
- The orchestrator can mount the CA as a read-only file owned by a non-app
  UID; the permission checks cannot see write access from outside the
  container.
- `python:3.13-slim` provides the system CA bundle Redis uses when
  `REDIS_SSL_CA_CERTS` is unset (confirmed: 148 certificates at
  `/usr/lib/ssl/cert.pem`; CI asserts more than 50).
- H7 relies on Lua 5.1.5 semantics as embedded in Redis 7. The
  `luaV_equalval` and `luaS_newlstr` behaviour was read from the Lua 5.1.5
  source, and the Redis 7.4 bundled Lua (`equalobj`, `lstring.c`,
  `script_lua.c`) was read during implementation. A managed Redis-compatible service with another engine must
  be re-checked.
- (Superseded during implementation, as requested in the implementation
  brief) The image smoke (H9) runs in CI: job "Production image and TLS
  integration" builds the image and runs `verify-image.ps1` with PowerShell
  7 on Ubuntu, plus the Docker tests.
- (Resolved) The read-only mount is exercised in CI inside the image as
  UID 10001 on a Docker volume (`tests/test_production_image.py`).
- The PostgreSQL TLS integration test (T5–T6) depends on running the
  `pgvector/pgvector:pg16` image with `ssl=on` and a generated key; its
  exact container user is read at run time.
- OSV may lack a severity for some Python advisories (treated as High);
  npm's advisory endpoint and JSON format may change.
- Audit limitations (unchanged): GitHub repository settings not audited;
  dependency vulnerabilities unknown until H8 runs; F5 open until H6;
  unreachable Git objects not scanned; no backup, restore or
  secret-rotation procedure yet (Phase 3 operations scope).
