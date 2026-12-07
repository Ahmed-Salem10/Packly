# Dependency vulnerability audit

Phase 2, Step 2.8 (H8, D9). Workflow: `.github/workflows/dependency-audit.yml`.
Gate: `packly/scripts/check_vulnerabilities.py` (tests:
`packly/tests/test_check_vulnerabilities.py`).

## What is audited

- **Python:** every package in `packly/uv.lock`, all groups, exported with
  hashes (`uv export --frozen --all-groups`). Environment markers are removed
  first (`prepare-requirements`), because pip-audit silently skips packages
  whose markers do not match the runner (e.g. Windows-only `colorama`). The
  preparation fails closed if it would change any pinned name, extras,
  version or hash line, if a package is pinned twice, or if a requirement is
  not an exact `name==version` pin. Audited with
  `pip-audit 2.10.1 --require-hashes --disable-pip --no-deps -s osv`.
- **JavaScript:** `frontend/package-lock.json` with
  `npm audit --package-lock-only` (all dependencies).

## Runs

On every pull request to `main`/`develop`, every push to `main`, weekly
(Monday 05:17 UTC) and on demand. Results change as advisory databases
change; the weekly run catches new advisories for unchanged code.

## Policy

| Outcome | Exit | Meaning |
|---|---|---|
| No High or Critical finding, ignore file valid | 0 | Pass; Moderate/Low findings are listed in the job summary |
| High or Critical finding, finding **without known severity** (treated as High), or ignore-file problem | 1 | Policy failure |
| The audit could not complete | 2 | Infrastructure failure, never "clean" |

Exit 2 cases: unexpected tool exit code; missing, unreadable, malformed or
partial report; a skipped dependency; a report that does not cover exactly
the locked packages at their locked versions; exit code inconsistent with
the report (e.g. pip-audit exit 1 with no finding); npm `error` key or wrong
report version; OSV unreachable, rate limited after retries (429/5xx with
backoff), other 4xx, or malformed JSON/aliases.

**Severity:** the highest GitHub-reviewed (`GHSA`) severity across the
advisory id, its aliases and one level of alias expansion via OSV
(`api.osv.dev/v1/vulns/{id}`; 404 for an alias is skipped). No GHSA severity
means UNKNOWN, treated as High.

## Ignore entries

`security/vulnerability-ignores.toml`, changed only through a reviewed pull
request. Each entry names one exact id (GHSA, PYSEC or CVE), one package and
ecosystem, a reason with evidence, the approver, `added` and `expires`
(TOML dates, at most 90 days apart, `added` not in the future). Wildcards,
unknown or missing fields, duplicates, expired entries and entries matching
no current finding (stale) fail the job. **Never add an entry only to make
the job pass.** The file is currently empty.

## Data sent

Package names and versions to `api.osv.dev` (pip-audit), advisory ids to
`api.osv.dev` (severity lookup), and the lockfile dependency tree to the npm
registry audit endpoint. No source code and no secrets; the workflow has
`contents: read` only and uses no repository secrets.

## First results (2026-12-07, local run of the same commands)

- Python: 68 packages audited, 0 High/Critical. 30 findings in `filelock
  4.2.11` (development dependency via virtualenv/pre-commit): 5 Moderate,
  25 Low. Listed, not blocking; to be resolved by a dependency update.
- npm: 0 vulnerabilities.
- Controlled checks: a real advisory (`requests 2.19.1`, High) exits 1; an
  empty report exits 2.
