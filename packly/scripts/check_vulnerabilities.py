"""Dependency audit gate (Phase 2, Step 2.8, H8, D9).

Reads the reports of ``pip-audit`` (JSON, OSV service) and ``npm audit
--package-lock-only --json`` together with their exit codes, resolves the
severity of each Python finding through OSV, applies the reviewed ignore list
and decides:

* exit 0: no High or Critical finding (after reviewed ignores);
* exit 1: policy failure: a High or Critical finding (a finding without a
  known severity counts as High), or an invalid, expired or stale ignore;
* exit 2: audit infrastructure failure: a tool exited with an unexpected
  code, a report is missing, malformed, partial or inconsistent with its exit
  code, or OSV could not be queried. An incomplete audit is never "clean".

Only advisory identifiers are sent to OSV (``GET /v1/vulns/<id>``). Standard
library only. Usage (see .github/workflows/dependency-audit.yml)::

    python scripts/check_vulnerabilities.py \\
        --requirements req.txt --pip-report pip-audit.json --pip-exit 1 \\
        --npm-report npm-audit.json --npm-exit 0 \\
        --ignores ../security/vulnerability-ignores.toml

Container images (Phase 7.1D-1), one call for every image of a build: the
Grype JSON report and Grype's exit code per image (Grype runs WITHOUT
``--fail-on``, so any non-zero exit is a scanner error, never "findings")::

    python scripts/check_vulnerabilities.py image \\
        --report api=grype-api.json --exit api=0 \\
        --report web=grype-web.json --exit web=0 \\
        --ignores ../security/vulnerability-ignores.toml \\
        --triage ../security/image-triage.toml

Image threshold (FD-D3): a High or Critical finding fails when the
vulnerability has a fix available. A finding whose severity is unknown
counts as High. Ignores use ``ecosystem = "image"`` and the package name as
Grype reports it; the same expiry, approver and staleness rules apply. Each
mode checks only its own ecosystems' ignores.

With ``--triage`` a High or Critical finding WITHOUT a fix also fails unless
the triage file has an entry for that id, package and image:

* ``not_applicable``: the affected code cannot run here (``evidence`` says why);
* ``accepted``: a residual risk that a named person accepted (``approved_by``)
  for one purpose (``accepted_for``): ``review``, the invite-only review site,
  or ``production``, in the exact ``versions`` named. Another version of the
  package is a new finding;
* ``pending``: a residual risk nobody has decided on yet.

A pull request lists all three. ``--release review`` fails on ``pending``;
``--release production`` also fails on a risk accepted only for ``review``.

An entry never covers a finding that has a fix, and expires after at most 90
days. Without ``--triage`` unfixed findings are only listed, unless
``--fail-unfixed`` is given.
"""

import argparse
import datetime
import json
import re
import sys
import time
import tomllib
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

OSV_URL = "https://api.osv.dev/v1/vulns/{}"
MAX_IGNORE_DAYS = 90
FAILING = {"HIGH", "CRITICAL"}
KNOWN_SEVERITIES = {"NEGLIGIBLE", "LOW", "MODERATE", "MEDIUM", "HIGH", "CRITICAL"}
_RANK = {
    "NEGLIGIBLE": 0,
    "LOW": 1,
    "MODERATE": 2,
    "MEDIUM": 2,
    "HIGH": 3,
    "CRITICAL": 4,
}
ECOSYSTEMS = ("pypi", "npm", "image")
DEPENDENCY_ECOSYSTEMS = {"pypi", "npm"}
IMAGE_NAME = re.compile(r"^[a-z][a-z0-9-]{0,30}$")
ID_PATTERN = re.compile(
    r"^(GHSA(-[23456789cfghjmpqrvwx]{4}){3}|PYSEC-\d{4}-\d+|CVE-\d{4}-\d{4,})$"
)
GHSA_URL = re.compile(r"/advisories/(GHSA(-[23456789cfghjmpqrvwx]{4}){3})$")


class AuditError(Exception):
    """The audit itself failed (exit 2). The message never contains secrets."""


class PolicyError(Exception):
    """The ignore list is invalid (exit 1)."""


@dataclass
class Finding:
    ecosystem: str  # "pypi" | "npm" | "image"
    package: str
    version: str
    ids: set[str]
    severity: str  # NEGLIGIBLE | LOW | MODERATE | HIGH | CRITICAL | UNKNOWN
    primary: str
    ignored_by: str | None = None
    # Images only: a fixed version exists. Dependency findings always count.
    fixable: bool = True
    where: str = ""  # images only: which image
    # Images with a triage file: a status, "untriaged", or None (not looked up).
    triage: str | None = None
    blocked: bool = False  # the triage status does not allow this run to pass

    @property
    def effective_severity(self) -> str:
        return self.severity if self.severity in KNOWN_SEVERITIES else "HIGH"

    @property
    def fails(self) -> bool:
        return (
            self.ignored_by is None
            and self.effective_severity in FAILING
            and (self.fixable or self.blocked)
        )


@dataclass
class Ignore:
    id: str
    package: str
    ecosystem: str
    reason: str
    approved_by: str
    added: datetime.date
    expires: datetime.date
    used: bool = field(default=False)


# ───────────────────────── Ignore list ─────────────────────────
def normalize(ecosystem: str, package: str) -> str:
    package = package.strip().lower()
    if ecosystem == "pypi":
        package = re.sub(r"[-_.]+", "-", package)
    return package


def load_ignores(path: Path, today: datetime.date) -> list[Ignore]:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise PolicyError(
            f"ignore file unreadable or not TOML ({type(exc).__name__})"
        ) from None
    unknown = set(data) - {"ignore"}
    if unknown:
        raise PolicyError(f"ignore file has unknown top-level keys: {sorted(unknown)}")
    entries = data.get("ignore", [])
    if not isinstance(entries, list):
        raise PolicyError("'ignore' must be an array of tables")
    result: list[Ignore] = []
    seen: set[tuple[str, str, str]] = set()
    required = {
        "id",
        "package",
        "ecosystem",
        "reason",
        "approved_by",
        "added",
        "expires",
    }
    for number, entry in enumerate(entries, 1):
        where = f"ignore entry {number}"
        if not isinstance(entry, dict) or set(entry) != required:
            raise PolicyError(f"{where}: needs exactly the fields {sorted(required)}")
        for name in ("id", "package", "ecosystem", "reason", "approved_by"):
            if not isinstance(entry[name], str) or not entry[name].strip():
                raise PolicyError(f"{where}: '{name}' must be a non-empty string")
        if not ID_PATTERN.match(entry["id"]):
            raise PolicyError(f"{where}: 'id' must be one exact GHSA, PYSEC or CVE id")
        if entry["ecosystem"] not in ECOSYSTEMS:
            raise PolicyError(f"{where}: 'ecosystem' must be 'pypi', 'npm' or 'image'")
        if any(c in entry["package"] for c in "*?[]"):
            raise PolicyError(
                f"{where}: 'package' must be one exact name, no wildcards"
            )
        added, expires = entry["added"], entry["expires"]
        if not all(type(d) is datetime.date for d in (added, expires)):
            raise PolicyError(f"{where}: 'added' and 'expires' must be TOML dates")
        if added > today:
            raise PolicyError(f"{where}: 'added' is in the future")
        if expires > added + datetime.timedelta(days=MAX_IGNORE_DAYS):
            raise PolicyError(
                f"{where}: expires more than {MAX_IGNORE_DAYS} days after 'added'"
            )
        if expires < today:
            raise PolicyError(
                f"{where}: expired on {expires.isoformat()} ({entry['id']})"
            )
        key = (
            entry["ecosystem"],
            normalize(entry["ecosystem"], entry["package"]),
            entry["id"],
        )
        if key in seen:
            raise PolicyError(f"{where}: duplicate of an earlier entry")
        seen.add(key)
        result.append(
            Ignore(
                entry["id"],
                key[1],
                entry["ecosystem"],
                entry["reason"],
                entry["approved_by"],
                added,
                expires,
            )
        )
    return result


# ───────────────────────── Image triage ─────────────────────────
@dataclass
class Triage:
    id: str
    packages: set[str]
    images: set[str]
    status: str
    versions: set[str] | None = None  # accepted risks only: the exact versions
    used: bool = field(default=False)

    def covers(self, finding: Finding) -> bool:
        return (
            self.id in finding.ids
            and finding.package in self.packages
            and finding.where in self.images
            and (self.versions is None or finding.version in self.versions)
        )


TRIAGE_STATUSES = ("not_applicable", "accepted", "pending")
REVIEW_ONLY = "accepted for review only"
RELEASES = ("review", "production")


def load_triage(path: Path, today: datetime.date) -> list[Triage]:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise PolicyError(
            f"triage file unreadable or not TOML ({type(exc).__name__})"
        ) from None
    entries = data.get("finding", [])
    if set(data) - {"finding"} or not isinstance(entries, list):
        raise PolicyError("triage file may only contain [[finding]] tables")
    result: list[Triage] = []
    seen: set[tuple[str, str, str]] = set()
    for number, entry in enumerate(entries, 1):
        where = f"triage entry {number}"
        if not isinstance(entry, dict):
            raise PolicyError(f"{where}: not a table")
        required = {
            "ids",
            "packages",
            "images",
            "status",
            "evidence",
            "reviewed",
            "expires",
        }
        # Only an accepted risk names a person and a purpose, and it must.
        if entry.get("status") == "accepted":
            required |= {"approved_by", "accepted_for", "versions"}
        if set(entry) != required:
            raise PolicyError(f"{where}: needs exactly the fields {sorted(required)}")
        for name in required & {"ids", "packages", "images", "versions"}:
            values = entry[name]
            if (
                not isinstance(values, list)
                or not values
                or not all(isinstance(v, str) and v.strip() for v in values)
            ):
                raise PolicyError(f"{where}: '{name}' must be a list of names")
        if not all(ID_PATTERN.match(i) for i in entry["ids"]):
            raise PolicyError(f"{where}: 'ids' must be exact GHSA, PYSEC or CVE ids")
        if any(c in p for p in entry["packages"] for c in "*?[]"):
            raise PolicyError(f"{where}: 'packages' must be exact names, no wildcards")
        if not all(IMAGE_NAME.match(i) for i in entry["images"]):
            raise PolicyError(f"{where}: 'images' must be exact image names")
        if entry["status"] not in TRIAGE_STATUSES:
            raise PolicyError(f"{where}: 'status' must be one of {TRIAGE_STATUSES}")
        if entry.get("accepted_for", "production") not in RELEASES:
            raise PolicyError(f"{where}: 'accepted_for' must be one of {RELEASES}")
        status = entry["status"]
        if entry.get("accepted_for") == "review":
            status = REVIEW_ONLY
        for name in required & {"evidence", "approved_by"}:
            if not isinstance(entry[name], str) or not entry[name].strip():
                raise PolicyError(f"{where}: '{name}' must be a non-empty string")
        reviewed, expires = entry["reviewed"], entry["expires"]
        if not all(type(d) is datetime.date for d in (reviewed, expires)):
            raise PolicyError(f"{where}: 'reviewed' and 'expires' must be TOML dates")
        if reviewed > today:
            raise PolicyError(f"{where}: 'reviewed' is in the future")
        if expires > reviewed + datetime.timedelta(days=MAX_IGNORE_DAYS):
            raise PolicyError(
                f"{where}: expires more than {MAX_IGNORE_DAYS} days after 'reviewed'"
            )
        if expires < today:
            raise PolicyError(f"{where}: expired on {expires.isoformat()}")
        packages = {normalize("image", p) for p in entry["packages"]}
        for identifier in entry["ids"]:
            keys = {(identifier, p, i) for p in packages for i in entry["images"]}
            if keys & seen:
                raise PolicyError(f"{where}: {identifier} is already covered")
            seen |= keys
            result.append(
                Triage(
                    identifier,
                    packages,
                    set(entry["images"]),
                    status,
                    set(entry["versions"]) if "versions" in entry else None,
                )
            )
    return result


def apply_triage(
    findings: list[Finding], triage: list[Triage], *, release: str | None
) -> None:
    """Give every unfixed High/Critical finding its status. Never touches a
    finding that has a fix. When entries disagree the strictest one counts."""
    strictest = ("pending", REVIEW_ONLY, "accepted", "not_applicable")
    stops = {
        None: {"untriaged"},
        "review": {"untriaged", "pending"},
        "production": {"untriaged", "pending", REVIEW_ONLY},
    }[release]
    for f in findings:
        if f.fixable or f.effective_severity not in FAILING:
            continue
        covering = [t for t in triage if t.covers(f)]
        for t in covering:
            t.used = True
        found = {t.status for t in covering}
        f.triage = next((s for s in strictest if s in found), "untriaged")
        f.blocked = f.triage in stops


# ───────────────────────── OSV ─────────────────────────
Fetch = Callable[[str], dict[str, Any] | None]


def osv_fetch(
    identifier: str, *, attempts: int = 4, timeout: float = 15
) -> dict[str, Any] | None:
    """One OSV record; None for 404. Retries 429 and 5xx, then AuditError."""
    if not ID_PATTERN.match(identifier) and not re.match(
        r"^[A-Z]+-[\w.-]+$", identifier
    ):
        raise AuditError("unexpected advisory id format")
    request = urllib.request.Request(
        OSV_URL.format(identifier), headers={"User-Agent": "packly-dependency-audit"}
    )
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = json.loads(response.read().decode("utf-8"))
            if not isinstance(body, dict):
                raise AuditError(f"OSV returned a malformed record for {identifier}")
            return body
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            if exc.code != 429 and exc.code < 500:
                raise AuditError(
                    f"OSV answered HTTP {exc.code} for {identifier}"
                ) from None
            failure = f"OSV answered HTTP {exc.code} for {identifier}"
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            failure = f"OSV unreachable ({type(exc).__name__})"
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise AuditError(
                f"OSV returned a malformed record for {identifier}"
            ) from None
        time.sleep(2**attempt)
    raise AuditError(failure)


def resolve_severity(ids: set[str], fetch: Fetch) -> tuple[str, set[str]]:
    """Highest GHSA severity among the ids and their OSV aliases (one level).

    Returns (severity or "UNKNOWN", all ids seen). A 404 for an id is skipped.
    """
    seen: set[str] = set()
    records: dict[str, dict[str, Any]] = {}
    queue = sorted(ids)
    expanded = False
    while queue:
        for identifier in queue:
            seen.add(identifier)
            record = fetch(identifier)
            if record is None:
                continue
            aliases = record.get("aliases", [])
            if not isinstance(aliases, list) or not all(
                isinstance(a, str) for a in aliases
            ):
                raise AuditError(f"OSV record for {identifier} has malformed aliases")
            records[identifier] = record
        if expanded:
            break
        expanded = True
        found = {a for r in records.values() for a in r.get("aliases", [])}
        queue = sorted(a for a in found - seen if a.startswith("GHSA-"))
    best = "UNKNOWN"
    for identifier, record in records.items():
        if not identifier.startswith("GHSA-"):
            continue
        specific = record.get("database_specific")
        severity = specific.get("severity") if isinstance(specific, dict) else None
        if not isinstance(severity, str):
            continue
        severity = severity.upper()
        if severity in _RANK and _RANK[severity] > _RANK.get(best, 0):
            best = severity
    all_ids = seen | {a for r in records.values() for a in r.get("aliases", [])}
    return best, all_ids


# ───────────────────────── Reports ─────────────────────────
def _load_json(path: Path, tool: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise AuditError(
            f"{tool} report missing (the tool did not produce it)"
        ) from None
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        raise AuditError(f"{tool} report unreadable or not JSON") from None


_MARKER = re.compile(
    r"^(?P<req>[A-Za-z0-9][A-Za-z0-9._\[\],-]*==\S+)\s*;[^\\]*?(?P<cont>\\?)\s*$"
)


_PIN = re.compile(
    r"^(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)(?P<extras>\[[^\]]*\])?"
    r"==(?P<version>[^\s;\\]+)"
)


def _pins(lines: list[str]) -> list[tuple[str, str, str]]:
    """(normalized name, extras, version) of every pinned requirement line."""
    pins = []
    for line in lines:
        match = _PIN.match(line)
        if match:
            pins.append(
                (
                    normalize("pypi", match.group("name")),
                    match.group("extras") or "",
                    match.group("version"),
                )
            )
    return pins


def strip_markers(text: str) -> str:
    """Remove environment markers from a ``uv export`` requirements file.

    pip-audit silently SKIPS requirements whose markers do not match the
    machine it runs on (e.g. ``colorama ; sys_platform == 'win32'`` on Linux),
    so without this some locked packages would never be audited.

    Fails closed (AuditError) unless the result keeps exactly the same pinned
    packages (name, extras, version), the same hash lines, and no marker
    remains; a package pinned twice (different versions per platform) also
    fails, because one pip-audit run cannot audit both.
    """
    lines = text.splitlines()
    out = []
    for line in lines:
        match = _MARKER.match(line)
        if match:
            line = match.group("req") + (" \\" if match.group("cont") else "")
        out.append(line)
    before, after = _pins(lines), _pins(out)
    if sorted(before) != sorted(after) or not before:
        raise AuditError("removing markers changed the pinned packages")
    names = [name for name, _, _ in after]
    if len(names) != len(set(names)):
        raise AuditError("a package is pinned more than once in the export")
    if [x for x in lines if "--hash=" in x] != [x for x in out if "--hash=" in x]:
        raise AuditError("removing markers changed the hashes")
    for line in out:
        stripped = line.strip()
        if stripped and not stripped.startswith(("#", "--")) and not _PIN.match(line):
            # e.g. a URL or VCS requirement: not a name==version pin we can audit
            raise AuditError("the export has a requirement that is not an exact pin")
        if _PIN.match(line) and ";" in line:
            raise AuditError("an environment marker could not be removed")
    return "\n".join(out) + "\n"


def requirement_pins(path: Path) -> dict[str, str]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        raise AuditError("requirements export missing") from None
    pins: dict[str, str] = {}
    for name, _extras, version in _pins(lines):
        if name in pins:
            raise AuditError("a package is pinned more than once in the export")
        pins[name] = version
    if not pins:
        raise AuditError("requirements export lists no pinned packages")
    return pins


def requirement_names(path: Path) -> set[str]:
    return set(requirement_pins(path))


def pip_findings(
    report_path: Path, exit_code: int, requirements: Path, fetch: Fetch
) -> list[Finding]:
    if exit_code not in (0, 1):
        raise AuditError(f"pip-audit exited with {exit_code} (error, not findings)")
    report = _load_json(report_path, "pip-audit")
    deps = report.get("dependencies") if isinstance(report, dict) else None
    if not isinstance(deps, list):
        raise AuditError("pip-audit report has no 'dependencies' list")
    audited: dict[str, str] = {}
    findings: list[Finding] = []
    for dep in deps:
        if not isinstance(dep, dict) or not isinstance(dep.get("name"), str):
            raise AuditError("pip-audit report has a malformed dependency")
        if dep.get("skip_reason"):
            raise AuditError("pip-audit skipped a dependency: the audit is incomplete")
        vulns = dep.get("vulns")
        if not isinstance(vulns, list) or not isinstance(dep.get("version"), str):
            raise AuditError("pip-audit report has a malformed dependency")
        name = normalize("pypi", dep["name"])
        if name in audited:
            raise AuditError("pip-audit report lists a package twice")
        audited[name] = dep["version"]
        for vuln in vulns:
            if not isinstance(vuln, dict) or not isinstance(vuln.get("id"), str):
                raise AuditError("pip-audit report has a malformed vulnerability")
            aliases = vuln.get("aliases", [])
            if not isinstance(aliases, list):
                raise AuditError("pip-audit report has malformed aliases")
            ids = {vuln["id"], *aliases}
            severity, all_ids = resolve_severity(ids, fetch)
            findings.append(
                Finding("pypi", name, dep["version"], all_ids, severity, vuln["id"])
            )
    expected = requirement_pins(requirements)
    missing = set(expected) - set(audited)
    if missing:
        raise AuditError(
            f"pip-audit report covers {len(audited)} packages; {len(missing)} not audited"
        )
    if set(audited) - set(expected):
        raise AuditError("pip-audit report lists packages that are not locked")
    if any(audited[name] != version for name, version in expected.items()):
        raise AuditError("pip-audit audited a different version than the lockfile pins")
    if exit_code == 1 and not findings:
        raise AuditError("pip-audit exited 1 without reporting a finding (an error)")
    if exit_code == 0 and findings:
        raise AuditError("pip-audit exited 0 but reported findings (inconsistent)")
    return findings


def npm_findings(report_path: Path, exit_code: int) -> list[Finding]:
    if exit_code not in (0, 1):
        raise AuditError(f"npm audit exited with {exit_code}")
    report = _load_json(report_path, "npm audit")
    if not isinstance(report, dict) or "error" in report:
        raise AuditError("npm audit reported an error instead of results")
    vulns = report.get("vulnerabilities")
    meta = (
        report.get("metadata", {}).get("vulnerabilities")
        if isinstance(report.get("metadata"), dict)
        else None
    )
    if (
        report.get("auditReportVersion") != 2
        or not isinstance(vulns, dict)
        or not isinstance(meta, dict)
    ):
        raise AuditError("npm audit report is not the expected v2 shape")
    findings: dict[tuple[str, str], Finding] = {}
    for entry in vulns.values():
        if not isinstance(entry, dict) or not isinstance(entry.get("via"), list):
            raise AuditError("npm audit report has a malformed vulnerability")
        for via in entry["via"]:
            if isinstance(via, str):
                continue  # inherited from another package, reported there
            if not isinstance(via, dict) or not isinstance(via.get("name"), str):
                raise AuditError("npm audit report has a malformed advisory")
            match = GHSA_URL.search(str(via.get("url", "")))
            identifier = match.group(1) if match else f"npm-{via.get('source')}"
            severity = str(via.get("severity", "")).upper() or "UNKNOWN"
            package = normalize("npm", via["name"])
            key = (package, identifier)
            if key not in findings:
                findings[key] = Finding(
                    "npm",
                    package,
                    str(via.get("range", "")),
                    {identifier},
                    severity,
                    identifier,
                )
    total = meta.get("total")
    if not isinstance(total, int):
        raise AuditError("npm audit report has no vulnerability total")
    if exit_code == 1 and total == 0:
        raise AuditError(
            "npm audit exited 1 without reporting a vulnerability (an error)"
        )
    if total > 0 and not findings:
        raise AuditError("npm audit counted vulnerabilities but listed no advisory")
    return list(findings.values())


def image_findings(
    image: str, report_path: Path, exit_code: int, *, fail_unfixed: bool = False
) -> list[Finding]:
    """Findings of one Grype JSON report (``grype -o json``, no ``--fail-on``)."""
    if exit_code != 0:
        raise AuditError(f"grype exited with {exit_code} for image {image} (an error)")
    report = _load_json(report_path, f"grype ({image})")
    descriptor = report.get("descriptor") if isinstance(report, dict) else None
    matches = report.get("matches") if isinstance(report, dict) else None
    if (
        not isinstance(descriptor, dict)
        or descriptor.get("name") != "grype"
        or not isinstance(matches, list)
    ):
        raise AuditError(f"grype report for image {image} is not the expected shape")
    source = report.get("source")
    if not isinstance(source, dict) or source.get("type") != "image":
        raise AuditError(f"grype report for image {image} did not scan an image")
    findings: dict[tuple[str, str, str], Finding] = {}
    for match in matches:
        vuln = match.get("vulnerability") if isinstance(match, dict) else None
        artifact = match.get("artifact") if isinstance(match, dict) else None
        if not isinstance(vuln, dict) or not isinstance(artifact, dict):
            raise AuditError(f"grype report for image {image} has a malformed match")
        identifier, name = vuln.get("id"), artifact.get("name")
        version, severity = artifact.get("version"), vuln.get("severity")
        fix = vuln.get("fix")
        if not all(isinstance(x, str) and x for x in (identifier, name)) or not (
            isinstance(version, str) and isinstance(severity, str)
        ):
            raise AuditError(f"grype report for image {image} has a malformed match")
        if not isinstance(fix, dict) or not isinstance(fix.get("state"), str):
            raise AuditError(f"grype report for image {image} has no fix state")
        related = match.get("relatedVulnerabilities", [])
        if not isinstance(related, list):
            raise AuditError(f"grype report for image {image} has malformed aliases")
        ids = {identifier} | {
            r["id"]
            for r in related
            if isinstance(r, dict) and isinstance(r.get("id"), str)
        }
        severity = severity.upper()
        key = (normalize("image", name), version, identifier)
        finding = findings.get(key)
        fixable = fail_unfixed or fix["state"] == "fixed"
        if finding is None:
            findings[key] = Finding(
                "image",
                key[0],
                version,
                ids,
                severity if severity in KNOWN_SEVERITIES else "UNKNOWN",
                identifier,
                fixable=fixable,
                where=image,
            )
        else:  # the same vulnerability found by several matchers
            finding.ids |= ids
            finding.fixable = finding.fixable or fixable
    return list(findings.values())


def _pairs(values: list[str], what: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for value in values:
        name, sep, rest = value.partition("=")
        if not sep or not IMAGE_NAME.match(name) or not rest:
            raise AuditError(f"{what} must be NAME=VALUE with a short lowercase name")
        if name in result:
            raise AuditError(f"{what} given twice for image {name}")
        result[name] = rest
    return result


def image_main(argv: list[str], today: datetime.date | None = None) -> int:
    parser = argparse.ArgumentParser(description="Container image scan gate")
    parser.add_argument("--report", action="append", default=[], required=True)
    parser.add_argument("--exit", action="append", default=[], required=True)
    parser.add_argument("--ignores", type=Path, required=True)
    parser.add_argument("--triage", type=Path)
    parser.add_argument("--release", choices=RELEASES)
    parser.add_argument("--fail-unfixed", action="store_true")
    parser.add_argument("--summary", type=Path)
    args = parser.parse_args(argv)
    if args.release and not args.triage:
        parser.error("--release needs --triage")
    today = today or datetime.datetime.now(datetime.UTC).date()
    try:
        ignores = [
            i for i in load_ignores(args.ignores, today) if i.ecosystem == "image"
        ]
        triage = load_triage(args.triage, today) if args.triage else []
    except PolicyError as exc:
        print(f"POLICY FAILURE: {exc}")
        return 1
    try:
        reports, exits = _pairs(args.report, "--report"), _pairs(args.exit, "--exit")
        if set(reports) != set(exits):
            raise AuditError("every image needs exactly one --report and one --exit")
        findings: list[Finding] = []
        for image in sorted(reports):
            try:
                code = int(exits[image])
            except ValueError:
                raise AuditError(f"--exit for image {image} is not a number") from None
            findings += image_findings(
                image, Path(reports[image]), code, fail_unfixed=args.fail_unfixed
            )
    except AuditError as exc:
        print(f"AUDIT ERROR (not a clean result): {exc}")
        return 2
    if args.triage:
        apply_triage(findings, triage, release=args.release)
    code, lines = evaluate(findings, ignores)
    rule = "High/Critical" + ("" if args.fail_unfixed else " with a fix available")
    if args.triage:
        rule += ", untriaged" + (
            f" or not accepted for {args.release}" if args.release else ""
        )
        lines += [
            f"unused triage entry: {t.id} for {', '.join(sorted(t.packages))}"
            for t in triage
            if not t.used and t.images <= set(reports)
        ]
    header = (
        f"PASS: no {rule} finding"
        if code == 0
        else f"FAIL: {rule} finding or ignore problem"
    )
    unfixed = sum(
        1
        for f in findings
        if f.ignored_by is None and f.effective_severity in FAILING and not f.fixable
    )
    counts = "listed, not failed"
    if args.triage:
        serious = [f for f in findings if f.triage and f.ignored_by is None]
        counts = ", ".join(
            f"{sum(f.triage == s for f in serious)} {s}"
            for s in ("untriaged", *TRIAGE_STATUSES, REVIEW_ONLY)
        )
    output = "\n".join(
        [
            header,
            (
                f"{len(findings)} finding(s) in {len(reports)} image(s); "
                f"{unfixed} High/Critical without a fix ({counts})"
            ),
            *(
                ["Pull-request check only: it does not allow running the images."]
                if args.triage and not args.release
                else []
            ),
            *(
                ["A 'pending' finding needs a human decision before a release."]
                if any(f.triage == "pending" for f in findings)
                else []
            ),
            *lines,
        ]
    )
    print(output)
    if args.summary:
        with args.summary.open("a", encoding="utf-8") as summary:
            summary.write("## Image scan\n\n```\n" + output + "\n```\n")
    return code


# ───────────────────────── Decision ─────────────────────────
def apply_ignores(findings: list[Finding], ignores: list[Ignore]) -> list[Ignore]:
    for finding in findings:
        for ignore in ignores:
            if (
                ignore.ecosystem == finding.ecosystem
                and ignore.package == finding.package
                and ignore.id in finding.ids
            ):
                finding.ignored_by = ignore.id
                ignore.used = True
    return [ignore for ignore in ignores if not ignore.used]


def evaluate(findings: list[Finding], ignores: list[Ignore]) -> tuple[int, list[str]]:
    stale = apply_ignores(findings, ignores)
    lines = []
    for f in sorted(
        findings, key=lambda f: (-_RANK.get(f.effective_severity, 3), f.package)
    ):
        state = (
            f"ignored ({f.ignored_by})"
            if f.ignored_by
            else ("FAIL" if f.fails else "listed")
        )
        shown = f.severity if f.severity != "UNKNOWN" else "UNKNOWN (treated as HIGH)"
        if f.ecosystem == "image" and not f.fixable:
            shown += ", no fix available"
        if f.triage:
            state = f"{'FAIL' if f.fails else 'listed'} ({f.triage})"
        scope = f"image {f.where}" if f.where else f.ecosystem
        lines.append(f"{scope} {f.package} {f.version} {f.primary} {shown}: {state}")
    for ignore in stale:
        lines.append(
            f"stale ignore: {ignore.id} for {ignore.ecosystem} {ignore.package} matches no finding"
        )
    failed = any(f.fails for f in findings) or bool(stale)
    return (1 if failed else 0), lines


def main(
    argv: list[str] | None = None,
    fetch: Fetch = osv_fetch,
    today: datetime.date | None = None,
) -> int:
    if argv is None:
        argv = sys.argv[1:]
    if argv[:1] == ["prepare-requirements"]:
        # prepare-requirements IN OUT: write IN without environment markers.
        if len(argv) != 3:
            print("usage: check_vulnerabilities.py prepare-requirements IN OUT")
            return 2
        try:
            prepared = strip_markers(Path(argv[1]).read_text(encoding="utf-8"))
        except (AuditError, OSError) as error:
            print(f"AUDIT ERROR: {error}")
            return 2
        Path(argv[2]).write_text(prepared, encoding="utf-8")
        return 0
    if argv[:1] == ["image"]:
        return image_main(argv[1:], today)
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--requirements", type=Path, required=True)
    parser.add_argument("--pip-report", type=Path, required=True)
    parser.add_argument("--pip-exit", type=int, required=True)
    parser.add_argument("--npm-report", type=Path, required=True)
    parser.add_argument("--npm-exit", type=int, required=True)
    parser.add_argument("--ignores", type=Path, required=True)
    parser.add_argument("--summary", type=Path)
    args = parser.parse_args(argv)
    today = today or datetime.datetime.now(datetime.UTC).date()
    try:
        ignores = [
            i
            for i in load_ignores(args.ignores, today)
            if i.ecosystem in DEPENDENCY_ECOSYSTEMS
        ]
    except PolicyError as exc:
        print(f"POLICY FAILURE: {exc}")
        return 1
    try:
        findings = pip_findings(
            args.pip_report, args.pip_exit, args.requirements, fetch
        )
        findings += npm_findings(args.npm_report, args.npm_exit)
    except AuditError as exc:
        print(f"AUDIT ERROR (not a clean result): {exc}")
        return 2
    code, lines = evaluate(findings, ignores)
    header = (
        "PASS: no High or Critical finding"
        if code == 0
        else "FAIL: High/Critical finding or ignore problem"
    )
    output = "\n".join([header, f"{len(findings)} finding(s)", *lines])
    print(output)
    if args.summary:
        with args.summary.open("a", encoding="utf-8") as summary:
            summary.write("## Dependency audit\n\n```\n" + output + "\n```\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
