"""Step 2.8 (H8, D9): the dependency audit gate, scripts/check_vulnerabilities.py.

No network: OSV is a fake ``fetch`` (or a patched urlopen for the HTTP-level
cases), and reports are small JSON documents shaped like pip-audit 2.10.1 and
npm 11 output (shapes recorded from runs against public test packages).
Exit codes: 0 pass, 1 policy failure, 2 audit infrastructure failure.
"""

import datetime
import email.message
import importlib.util
import io
import json
import urllib.error
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "check_vulnerabilities",
    Path(__file__).resolve().parents[1] / "scripts" / "check_vulnerabilities.py",
)
assert _SPEC and _SPEC.loader
cv = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(cv)

TODAY = datetime.date(2026, 12, 7)
GHSA_HIGH = "GHSA-cfgh-jmpq-rvwx"
GHSA_MOD = "GHSA-2345-6789-cfgh"
GHSA_CRIT = "GHSA-wxwx-qrqr-mpmp"
OSV = {
    GHSA_HIGH: {
        "aliases": ["CVE-2026-0001", "PYSEC-2026-1"],
        "database_specific": {"severity": "HIGH"},
    },
    GHSA_MOD: {
        "aliases": ["PYSEC-2026-2"],
        "database_specific": {"severity": "MODERATE"},
    },
    GHSA_CRIT: {"aliases": [], "database_specific": {"severity": "CRITICAL"}},
    "PYSEC-2026-1": {"aliases": ["CVE-2026-0001", GHSA_HIGH]},
    "PYSEC-2026-2": {"aliases": [GHSA_MOD]},
    "PYSEC-2026-9": {"aliases": []},  # no GHSA: severity unknown
}


def fetch(identifier):
    return OSV.get(identifier)  # None = 404


class Workspace:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.requirements("idna==3.10", "six==1.17.0")
        self.pip([("idna", "3.10", []), ("six", "1.17.0", [])])
        self.npm({})
        self.ignores("")

    def requirements(self, *lines: str) -> None:
        text = "\n".join(f"{line} \\\n    --hash=sha256:{'0' * 64}" for line in lines)
        (self.root / "req.txt").write_text(text + "\n", encoding="utf-8")

    def pip(self, deps) -> None:
        report = {
            "dependencies": [
                {
                    "name": n,
                    "version": v,
                    "vulns": [
                        {"id": i, "fix_versions": [], "aliases": a, "description": ""}
                        for i, a in vulns
                    ],
                }
                for n, v, vulns in deps
            ],
            "fixes": [],
        }
        (self.root / "pip.json").write_text(json.dumps(report), encoding="utf-8")

    def npm(self, advisories: dict) -> None:
        vulns = {}
        for package, (ghsa, severity) in advisories.items():
            vulns[package] = {
                "name": package,
                "severity": severity,
                "isDirect": True,
                "range": "<1.0.0",
                "nodes": [f"node_modules/{package}"],
                "effects": [],
                "fixAvailable": True,
                "via": [
                    {
                        "source": 1,
                        "name": package,
                        "dependency": package,
                        "title": "t",
                        "url": f"https://github.com/advisories/{ghsa}",
                        "severity": severity,
                        "cwe": [],
                        "cvss": {},
                        "range": "<1.0.0",
                    }
                ],
            }
        counts = {"info": 0, "low": 0, "moderate": 0, "high": 0, "critical": 0}
        for _, severity in advisories.values():
            counts[severity] += 1
        report = {
            "auditReportVersion": 2,
            "vulnerabilities": vulns,
            "metadata": {"vulnerabilities": {**counts, "total": len(advisories)}},
        }
        (self.root / "npm.json").write_text(json.dumps(report), encoding="utf-8")

    def ignores(self, text: str) -> None:
        (self.root / "ignores.toml").write_text(text, encoding="utf-8")

    def run(self, pip_exit=0, npm_exit=0, fetcher=fetch) -> int:
        args = [
            "--requirements",
            str(self.root / "req.txt"),
            "--pip-report",
            str(self.root / "pip.json"),
            "--pip-exit",
            str(pip_exit),
            "--npm-report",
            str(self.root / "npm.json"),
            "--npm-exit",
            str(npm_exit),
            "--ignores",
            str(self.root / "ignores.toml"),
        ]
        return cv.main(args, fetch=fetcher, today=TODAY)


@pytest.fixture
def ws(tmp_path) -> Workspace:
    return Workspace(tmp_path)


def ignore_entry(
    id_=GHSA_HIGH,
    package="idna",
    ecosystem="pypi",
    added="2026-12-01",
    expires="2027-02-01",
) -> str:
    return (
        f'[[ignore]]\nid = "{id_}"\npackage = "{package}"\necosystem = "{ecosystem}"\n'
        f'reason = "Not reachable: evidence in PR #1"\napproved_by = "maintainer"\n'
        f"added = {added}\nexpires = {expires}\n"
    )


# ───────────────────────── Threshold ─────────────────────────
def test_clean_audit_passes(ws, capsys):
    assert ws.run() == 0
    assert "PASS" in capsys.readouterr().out


def test_high_python_finding_fails(ws):
    ws.pip(
        [("idna", "3.10", [("PYSEC-2026-1", ["CVE-2026-0001"])]), ("six", "1.17.0", [])]
    )
    assert ws.run(pip_exit=1) == 1


def test_critical_npm_finding_fails(ws):
    ws.npm({"lodash": (GHSA_CRIT, "critical")})
    assert ws.run(npm_exit=1) == 1


def test_moderate_findings_are_listed_but_pass(ws, capsys):
    ws.pip([("idna", "3.10", [("PYSEC-2026-2", [])]), ("six", "1.17.0", [])])
    ws.npm({"left-pad": ("GHSA-mmmm-pppp-qqqq", "moderate")})
    assert ws.run(pip_exit=1, npm_exit=1) == 0
    out = capsys.readouterr().out
    assert "PYSEC-2026-2 MODERATE: listed" in out and "left-pad" in out


def test_missing_severity_is_treated_as_high(ws, capsys):
    ws.pip([("idna", "3.10", [("PYSEC-2026-9", [])]), ("six", "1.17.0", [])])
    assert ws.run(pip_exit=1) == 1
    assert "UNKNOWN (treated as HIGH): FAIL" in capsys.readouterr().out


def test_npm_advisory_without_severity_is_high(ws):
    ws.npm({"x": ("GHSA-xxxx-wwww-vvvv", "low")})
    report = json.loads((ws.root / "npm.json").read_text())
    del report["vulnerabilities"]["x"]["via"][0]["severity"]
    (ws.root / "npm.json").write_text(json.dumps(report))
    assert ws.run(npm_exit=1) == 1


# ───────────────────────── OSV resolution ─────────────────────────
def test_highest_ghsa_severity_across_aliases_wins():
    calls = []

    def recording(identifier):
        calls.append(identifier)
        return {
            "PYSEC-1": {"aliases": [GHSA_MOD, GHSA_HIGH]},
            GHSA_MOD: {"aliases": [], "database_specific": {"severity": "MODERATE"}},
            GHSA_HIGH: {"aliases": [], "database_specific": {"severity": "HIGH"}},
        }.get(identifier)

    severity, ids = cv.resolve_severity({"PYSEC-1"}, recording)
    assert severity == "HIGH"
    assert {GHSA_MOD, GHSA_HIGH, "PYSEC-1"} <= ids
    assert calls == ["PYSEC-1", *sorted([GHSA_HIGH, GHSA_MOD])]  # one level, no repeats


def test_unknown_ids_404_are_skipped():
    severity, _ = cv.resolve_severity({"CVE-2026-9999", GHSA_MOD}, fetch)
    assert severity == "MODERATE"


def test_only_ghsa_severities_count():
    record = {"aliases": [], "database_specific": {"severity": "CRITICAL"}}
    assert cv.resolve_severity({"PYSEC-2026-7"}, lambda _id: record)[0] == "UNKNOWN"


def test_malformed_osv_aliases_are_an_audit_error():
    with pytest.raises(cv.AuditError):
        cv.resolve_severity({GHSA_HIGH}, lambda _id: {"aliases": "nope"})


def test_osv_failure_is_an_audit_error_not_a_pass(ws):
    ws.pip([("idna", "3.10", [(GHSA_HIGH, [])]), ("six", "1.17.0", [])])

    def broken(_id):
        raise cv.AuditError("OSV unreachable (URLError)")

    assert ws.run(pip_exit=1, fetcher=broken) == 2


class _Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.mark.parametrize(
    ("responses", "expected"),
    [
        ([urllib.error.HTTPError("u", 404, "nf", email.message.Message(), None)], None),
        ([_Response(b'{"aliases": []}')], {"aliases": []}),
        (
            [
                urllib.error.HTTPError("u", 429, "rl", email.message.Message(), None),
                _Response(b'{"id": "x"}'),
            ],
            {"id": "x"},
        ),
        (
            [
                urllib.error.HTTPError("u", 503, "x", email.message.Message(), None),
                _Response(b'{"id": "y"}'),
            ],
            {"id": "y"},
        ),
    ],
)
def test_osv_http_behaviour(monkeypatch, responses, expected):
    queue = list(responses)

    def urlopen(request, timeout):
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr(cv.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(cv.time, "sleep", lambda _s: None)
    assert cv.osv_fetch(GHSA_HIGH) == expected


@pytest.mark.parametrize(
    "failure",
    [
        [urllib.error.HTTPError("u", 429, "rl", email.message.Message(), None)] * 4,
        [urllib.error.HTTPError("u", 500, "x", email.message.Message(), None)] * 4,
        [urllib.error.URLError("dns")] * 4,
        [TimeoutError()] * 4,
        [urllib.error.HTTPError("u", 400, "bad", email.message.Message(), None)],
        [_Response(b"not json")],
        [_Response(b"[1, 2]")],
    ],
)
def test_osv_failures_raise_audit_error(monkeypatch, failure):
    queue = list(failure)
    monkeypatch.setattr(cv.urllib.request, "urlopen", lambda r, timeout: _pop(queue))
    monkeypatch.setattr(cv.time, "sleep", lambda _s: None)
    with pytest.raises(cv.AuditError):
        cv.osv_fetch(GHSA_HIGH)


def _pop(queue):
    item = queue.pop(0)
    if isinstance(item, BaseException):
        raise item
    return item


# ───────────────────────── Infrastructure failures (exit 2) ─────────────────────────
@pytest.mark.parametrize("pip_exit", [2, 127, -1])
def test_unexpected_pip_audit_exit_codes_fail(ws, pip_exit):
    assert ws.run(pip_exit=pip_exit) == 2


def test_pip_audit_exit_1_without_findings_is_an_error(ws):
    assert ws.run(pip_exit=1) == 2


def test_pip_audit_exit_0_with_findings_is_inconsistent(ws):
    ws.pip([("idna", "3.10", [(GHSA_MOD, [])]), ("six", "1.17.0", [])])
    assert ws.run(pip_exit=0) == 2


def test_missing_pip_report_is_an_error(ws):
    (ws.root / "pip.json").unlink()
    assert ws.run(pip_exit=1) == 2


@pytest.mark.parametrize(
    "content", ["", "{", "[]", '{"dependencies": 3}', '{"dependencies": [{"name": 1}]}']
)
def test_malformed_pip_report_is_an_error(ws, content):
    (ws.root / "pip.json").write_text(content)
    assert ws.run() == 2


def test_partial_pip_report_is_an_error(ws):
    ws.pip([("idna", "3.10", [])])  # six missing from the report
    assert ws.run() == 2


def test_skipped_dependency_is_an_error(ws):
    report = json.loads((ws.root / "pip.json").read_text())
    report["dependencies"][1] = {"name": "six", "skip_reason": "could not be audited"}
    (ws.root / "pip.json").write_text(json.dumps(report))
    assert ws.run() == 2


@pytest.mark.parametrize("npm_exit", [2, 254])
def test_unexpected_npm_exit_codes_fail(ws, npm_exit):
    assert ws.run(npm_exit=npm_exit) == 2


@pytest.mark.parametrize(
    "content",
    [
        "",
        '{"error": {"code": "ENOLOCK"}}',
        '{"auditReportVersion": 1}',
        '{"auditReportVersion": 2, "vulnerabilities": {}, "metadata": {"vulnerabilities": {}}}',
    ],
)
def test_malformed_npm_report_is_an_error(ws, content):
    (ws.root / "npm.json").write_text(content)
    assert ws.run() == 2


def test_npm_exit_1_without_vulnerabilities_is_an_error(ws):
    assert ws.run(npm_exit=1) == 2


# ───────────────────────── Ignore policy ─────────────────────────
def test_valid_ignore_suppresses_exactly_its_finding(ws, capsys):
    ws.pip([("idna", "3.10", [("PYSEC-2026-1", [])]), ("six", "1.17.0", [])])
    ws.ignores(ignore_entry())  # by the GHSA alias resolved through OSV
    assert ws.run(pip_exit=1) == 0
    assert f"ignored ({GHSA_HIGH})" in capsys.readouterr().out


def test_ignore_for_another_package_does_not_apply(ws):
    ws.pip([("idna", "3.10", [(GHSA_HIGH, [])]), ("six", "1.17.0", [])])
    ws.ignores(ignore_entry(package="six"))
    assert ws.run(pip_exit=1) == 1


def test_stale_ignore_fails(ws, capsys):
    ws.ignores(ignore_entry())
    assert ws.run() == 1
    assert "stale ignore" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        (ignore_entry(added="2026-10-01", expires="2026-12-06"), "expired"),
        (ignore_entry(added="2026-12-01", expires="2027-03-02"), "more than 90 days"),
        (ignore_entry(added="2026-12-08", expires="2027-01-01"), "in the future"),
        (ignore_entry(id_="GHSA-*"), "exact GHSA"),
        (ignore_entry(package="id*"), "no wildcards"),
        (ignore_entry(ecosystem="maven"), "'pypi', 'npm' or 'image'"),
        (
            ignore_entry().replace(
                'reason = "Not reachable: evidence in PR #1"', 'reason = ""'
            ),
            "non-empty",
        ),
        (
            ignore_entry().replace('approved_by = "maintainer"\n', ""),
            "exactly the fields",
        ),
        (ignore_entry() + ignore_entry(), "duplicate"),
        ('[[ignore]]\nid = "x"', "exactly the fields"),
        ("this is not toml = = =", "not TOML"),
        ("other = 1\n", "unknown top-level keys"),
        (
            ignore_entry().replace("expires = 2027-02-01", 'expires = "2027-02-01"'),
            "TOML dates",
        ),
    ],
)
def test_invalid_ignore_files_fail(ws, capsys, entry, message):
    ws.ignores(entry)
    assert ws.run() == 1
    assert message in capsys.readouterr().out


def test_the_repository_ignore_file_is_valid():
    path = (
        Path(__file__).resolve().parents[2] / "security" / "vulnerability-ignores.toml"
    )
    assert cv.load_ignores(path, datetime.date.today()) is not None


# ───────────────────────── Requirements preparation ─────────────────────────
NL = chr(10)
CONT = " " + chr(92) + NL  # line continuation: space, backslash, newline
EXPORT = (
    "# generated by uv"
    + NL
    + "anyio==4.12.0"
    + CONT
    + "    --hash=sha256:"
    + "1" * 64
    + NL
    + "colorama==0.4.6 ; sys_platform == 'win32'"
    + CONT
    + "    --hash=sha256:"
    + "2" * 64
    + NL
    + "uvloop==0.23.0 ; platform_python_implementation != 'PyPy' and sys_platform != 'win32'"
    + CONT
    + "    --hash=sha256:"
    + "3" * 64
    + NL
)


def test_markers_are_stripped_so_every_package_is_audited():
    prepared = cv.strip_markers(EXPORT)
    assert ";" not in prepared
    assert "colorama==0.4.6" + CONT + "    --hash=sha256:" + "2" * 64 in prepared
    assert "uvloop==0.23.0" + CONT in prepared
    assert prepared.count("--hash=sha256:") == 3


def test_prepare_requirements_command(tmp_path):
    source, target = tmp_path / "req.txt", tmp_path / "req-all.txt"
    source.write_text(EXPORT, encoding="utf-8")
    assert cv.main(["prepare-requirements", str(source), str(target)]) == 0
    names = cv.requirement_names(target)
    assert names == {"anyio", "colorama", "uvloop"}


def test_an_empty_requirements_export_is_an_audit_error(ws):
    (ws.root / "req.txt").write_text("# nothing pinned\n", encoding="utf-8")
    ws.pip([])
    assert ws.run() == 2


def test_a_report_for_a_different_version_is_an_audit_error(ws):
    ws.pip([("idna", "3.9", []), ("six", "1.17.0", [])])
    assert ws.run() == 2


def test_a_report_with_unlocked_packages_is_an_audit_error(ws):
    ws.pip([("idna", "3.10", []), ("six", "1.17.0", []), ("evil", "1.0", [])])
    assert ws.run() == 2


def test_a_package_listed_twice_in_the_report_is_an_audit_error(ws):
    ws.pip([("idna", "3.10", []), ("six", "1.17.0", []), ("six", "1.17.0", [])])
    assert ws.run() == 2


def test_extras_and_versions_survive_marker_stripping():
    text = (
        "uvicorn[standard]==0.38.0 ; sys_platform != 'win32'"
        + CONT
        + "    --hash=sha256:"
        + "4" * 64
        + NL
    )
    prepared = cv.strip_markers(text)
    assert prepared.startswith("uvicorn[standard]==0.38.0" + CONT)
    assert cv._pins(prepared.splitlines()) == [("uvicorn", "[standard]", "0.38.0")]


def test_a_package_pinned_twice_fails_preparation(tmp_path):
    text = (
        "numpy==1.26.4 ; python_version < '3.12'"
        + CONT
        + "    --hash=sha256:"
        + "5" * 64
        + NL
        + "numpy==2.3.0 ; python_version >= '3.12'"
        + CONT
        + "    --hash=sha256:"
        + "6" * 64
        + NL
    )
    with pytest.raises(cv.AuditError, match="more than once"):
        cv.strip_markers(text)
    source = tmp_path / "req.txt"
    source.write_text(text, encoding="utf-8")
    assert cv.main(["prepare-requirements", str(source), str(tmp_path / "o.txt")]) == 2
    assert not (tmp_path / "o.txt").exists()


def test_an_unrecognized_marker_line_fails_closed():
    # A requirement the stripping pattern does not understand must not pass
    # through with its marker (pip-audit would skip it on this platform).
    text = (
        "weird @ https://example.invalid/weird-1.0.whl ; sys_platform == 'win32'" + NL
    )
    with pytest.raises(cv.AuditError):
        cv.strip_markers(text)


def test_an_export_with_no_pins_fails_preparation():
    with pytest.raises(cv.AuditError):
        cv.strip_markers("# empty" + NL)


# ───────────────────────── Container images (Phase 7.1D-1) ─────────────────────────
CVE_A = "CVE-2026-1111"
CVE_B = "CVE-2026-2222"


def grype_match(
    identifier=CVE_A,
    *,
    package="openssl",
    version="3.0.1-1",
    severity="High",
    fix_state="fixed",
    related=(),
):
    """One entry of ``grype -o json`` (the fields the gate reads)."""
    return {
        "vulnerability": {
            "id": identifier,
            "severity": severity,
            "fix": {
                "state": fix_state,
                "versions": ["3.0.2-1"] if fix_state == "fixed" else [],
            },
        },
        "relatedVulnerabilities": [{"id": r} for r in related],
        "artifact": {"name": package, "version": version, "type": "deb"},
    }


def grype_report(*matches, source_type="image"):
    return {
        "matches": list(matches),
        "source": {"type": source_type, "target": {"userInput": "packly-api:ci"}},
        "descriptor": {"name": "grype", "version": "0.104.0"},
    }


class Images:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.reports: dict[str, object] = {}
        self.exits: dict[str, int] = {}
        (root / "ignores.toml").write_text("", encoding="utf-8")

    def image(self, name, report, exit_code=0) -> None:
        self.reports[name] = report
        self.exits[name] = exit_code

    def ignores(self, text: str) -> None:
        (self.root / "ignores.toml").write_text(text, encoding="utf-8")

    def run(self, *extra: str) -> int:
        args = ["image", "--ignores", str(self.root / "ignores.toml"), *extra]
        for name, report in self.reports.items():
            path = self.root / f"grype-{name}.json"
            path.write_text(
                report if isinstance(report, str) else json.dumps(report),
                encoding="utf-8",
            )
            args += [
                "--report",
                f"{name}={path}",
                "--exit",
                f"{name}={self.exits[name]}",
            ]
        return cv.main(args, today=TODAY)


@pytest.fixture
def images(tmp_path):
    return Images(tmp_path)


def test_image_clean_scan_passes(images, capsys):
    images.image("api", grype_report())
    images.image("web", grype_report(grype_match(severity="Medium")))
    assert images.run() == 0
    assert (
        "PASS: no High/Critical with a fix available finding" in capsys.readouterr().out
    )


@pytest.mark.parametrize("severity", ["High", "Critical", "Unknown"])
def test_image_high_or_critical_with_a_fix_fails(images, capsys, severity):
    images.image("api", grype_report(grype_match(severity=severity)))
    assert images.run() == 1
    out = capsys.readouterr().out
    assert "image api openssl 3.0.1-1 CVE-2026-1111" in out and "FAIL" in out


def test_image_high_without_a_fix_is_listed_not_failed(images, capsys):
    images.image("api", grype_report(grype_match(fix_state="not-fixed")))
    assert images.run() == 0
    out = capsys.readouterr().out
    assert "1 High/Critical without a fix (listed, not failed)" in out
    assert "no fix available: listed" in out


def test_image_fail_unfixed_makes_every_high_fail(images):
    images.image("api", grype_report(grype_match(fix_state="wont-fix")))
    assert images.run("--fail-unfixed") == 1


def triage_entry(status="not_applicable", **changes) -> str:
    fields = {
        "ids": f'["{CVE_A}"]',
        "packages": '["openssl"]',
        "images": '["api"]',
        "status": f'"{status}"',
        "evidence": '"The affected program is not in the image."',
        "reviewed": "2026-12-01",
        "expires": "2027-02-01",
    }
    if status == "accepted":
        fields["approved_by"] = '"founder"'
        fields["accepted_for"] = '"production"'
        fields["versions"] = '["3.0.1-1"]'
    fields |= changes
    lines = [f"{k} = {v}" for k, v in fields.items() if v is not None]
    return "[[finding]]\n" + "\n".join(lines) + "\n"


def run_triage(images, text: str, *extra: str) -> int:
    path = images.root / "triage.toml"
    path.write_text(text, encoding="utf-8")
    return images.run("--triage", str(path), *extra)


@pytest.mark.parametrize(
    ("status", "pull_request", "release"),
    [("not_applicable", 0, 0), ("accepted", 0, 0), ("pending", 0, 1)],
)
def test_triage_status_decides_an_unfixed_finding(
    images, capsys, status, pull_request, release
):
    images.image("api", grype_report(grype_match(fix_state="wont-fix")))
    text = triage_entry(status)
    assert run_triage(images, text) == pull_request
    out = capsys.readouterr().out
    assert f"1 {status}" in out and f"listed ({status})" in out
    for target in ("review", "production"):
        assert run_triage(images, text, "--release", target) == release
    assert ("needs a human decision" in out) == (status == "pending")


@pytest.mark.parametrize("severity", ["High", "Critical", "Unknown"])
def test_triage_an_unfixed_finding_nobody_looked_at_fails(images, capsys, severity):
    images.image(
        "api", grype_report(grype_match(severity=severity, fix_state="not-fixed"))
    )
    assert run_triage(images, "") == 1
    assert "FAIL (untriaged)" in capsys.readouterr().out


@pytest.mark.parametrize("status", ["not_applicable", "accepted", "pending"])
def test_triage_never_covers_a_finding_that_has_a_fix(images, status):
    images.image("api", grype_report(grype_match(fix_state="fixed")))
    assert run_triage(images, triage_entry(status)) == 1


@pytest.mark.parametrize(
    "change",
    [
        {"ids": f'["{CVE_B}"]'},
        {"packages": '["zlib"]'},
        {"images": '["web"]'},
    ],
)
def test_triage_applies_only_to_its_id_package_and_image(images, change):
    images.image("api", grype_report(grype_match(fix_state="wont-fix")))
    assert run_triage(images, triage_entry(**change)) == 1


def test_triage_reports_entries_that_match_nothing(images, capsys):
    images.image("api", grype_report())
    assert run_triage(images, triage_entry()) == 0
    assert f"unused triage entry: {CVE_A}" in capsys.readouterr().out


@pytest.mark.parametrize(
    "text",
    [
        "not toml",
        "[other]\n",
        triage_entry("accepted", approved_by=None),  # nobody's name
        triage_entry("accepted", approved_by='" "'),
        triage_entry("accepted", accepted_for=None),  # for what?
        triage_entry("accepted", accepted_for='"everything"'),
        triage_entry("accepted", versions=None),  # of what?
        triage_entry("accepted", versions="[]"),
        triage_entry("pending", versions='["3.0.1-1"]'),
        triage_entry("pending", accepted_for='"review"'),
        triage_entry(approved_by='"x"'),  # only an accepted risk has an approver
        triage_entry("ignored"),
        triage_entry(evidence='""'),
        triage_entry(evidence=None),
        triage_entry(ids='["CVE-2026-*"]'),
        triage_entry(ids="[]"),
        triage_entry(packages='["lib*"]'),
        triage_entry(images='["*"]'),
        triage_entry(reviewed="2026-12-08"),  # in the future
        triage_entry(expires="2027-03-02"),  # 91 days
        triage_entry(reviewed="2026-09-01", expires="2026-11-30"),  # expired
        triage_entry() + triage_entry("pending"),  # covered twice
    ],
)
def test_an_invalid_triage_file_fails(images, capsys, text):
    images.image("api", grype_report())
    assert run_triage(images, text) == 1
    assert "POLICY FAILURE" in capsys.readouterr().out


def test_release_mode_needs_the_triage_file(images):
    images.image("api", grype_report())
    with pytest.raises(SystemExit) as error:
        images.run("--release", "review")
    assert error.value.code == 2


def test_the_repository_triage_file_is_valid_and_accepts_nothing_silently():
    path = Path(__file__).resolve().parents[2] / "security" / "image-triage.toml"
    entries = cv.tomllib.loads(path.read_text(encoding="utf-8"))["finding"]
    assert cv.load_triage(path, max(e["reviewed"] for e in entries))
    for entry in entries:
        assert (entry["status"] == "accepted") == ("approved_by" in entry)


def test_a_risk_accepted_for_review_never_passes_the_production_gate(images, capsys):
    images.image("api", grype_report(grype_match(fix_state="wont-fix")))
    text = triage_entry("accepted", accepted_for='"review"')
    assert run_triage(images, text) == 0
    assert run_triage(images, text, "--release", "review") == 0
    assert "1 accepted for review only" in capsys.readouterr().out
    assert run_triage(images, text, "--release", "production") == 1
    assert "FAIL (accepted for review only)" in capsys.readouterr().out


@pytest.mark.parametrize(
    "changed",
    [
        {"version": "3.0.1-2"},  # rebuilt with another package version
        {"identifier": CVE_B},  # a new vulnerability in the same package
        {"package": "libssl3"},  # the same one in another package
        {"fix_state": "fixed"},  # Debian published a fix
    ],
    ids=lambda c: next(iter(c)),
)
@pytest.mark.parametrize("extra", [(), ("--release", "review")])
def test_an_acceptance_does_not_survive_a_change(images, changed, extra):
    text = triage_entry("accepted", accepted_for='"review"')
    match = {"fix_state": "wont-fix"}
    images.image("api", grype_report(grype_match(**match)))
    assert run_triage(images, text, *extra) == 0
    images.image("api", grype_report(grype_match(**(match | changed))))
    assert run_triage(images, text, *extra) == 1
    images.image("api", grype_report())  # nor for another image
    images.image("web", grype_report(grype_match(**match)))
    assert run_triage(images, text, *extra) == 1


def test_the_pull_request_check_says_that_it_is_not_a_release_verdict(images, capsys):
    images.image("api", grype_report())
    note = "Pull-request check only: it does not allow running the images."
    assert run_triage(images, "") == 0
    assert note in capsys.readouterr().out
    assert run_triage(images, "", "--release", "production") == 0
    assert note not in capsys.readouterr().out


@pytest.mark.parametrize("extra", [(), ("--release", "review")])
def test_an_accepted_risk_stops_every_gate_after_its_last_day(images, extra):
    images.image("api", grype_report(grype_match(fix_state="wont-fix")))
    last_day = triage_entry("accepted", accepted_for='"review"', expires="2026-12-07")
    assert run_triage(images, last_day, *extra) == 0  # TODAY
    ended = triage_entry("accepted", accepted_for='"review"', expires="2026-12-06")
    assert run_triage(images, ended, *extra) == 1


def test_image_one_failing_image_fails_the_build(images):
    images.image("api", grype_report())
    images.image("backup", grype_report(grype_match(severity="Critical")))
    assert images.run() == 1


def test_image_duplicate_matches_count_once_and_keep_the_fix(images, capsys):
    images.image(
        "api",
        grype_report(
            grype_match(fix_state="not-fixed"),
            grype_match(fix_state="fixed", related=[CVE_B]),
        ),
    )
    assert images.run() == 1
    assert "1 finding(s) in 1 image(s)" in capsys.readouterr().out


def test_image_ignore_applies_through_a_related_id(images):
    images.image(
        "api", grype_report(grype_match("GHSA-cfgh-jmpq-rvwx", related=[CVE_A]))
    )
    images.ignores(ignore_entry(id_=CVE_A, package="openssl", ecosystem="image"))
    assert images.run() == 0


def test_image_ignore_for_another_package_does_not_apply_and_is_stale(images, capsys):
    images.image("api", grype_report(grype_match()))
    images.ignores(ignore_entry(id_=CVE_A, package="zlib", ecosystem="image"))
    assert images.run() == 1
    assert "stale ignore" in capsys.readouterr().out


def test_image_ignores_and_dependency_ignores_never_meet(images, ws):
    """Each mode stale-checks only its own ecosystems' ignores."""
    both = (
        ignore_entry(id_=CVE_A, package="openssl", ecosystem="image") + ignore_entry()
    )
    images.image("api", grype_report(grype_match()))
    images.ignores(both)
    assert images.run() == 0  # the pypi entry is not "stale" for images
    ws.pip([("idna", "3.10", [(GHSA_HIGH, [])]), ("six", "1.17.0", [])])
    ws.ignores(both)
    assert ws.run(pip_exit=1) == 0  # and the image entry is not stale for pypi


def test_image_expired_ignore_fails(images):
    images.image("api", grype_report(grype_match()))
    images.ignores(
        ignore_entry(
            id_=CVE_A,
            package="openssl",
            ecosystem="image",
            added="2026-09-01",
            expires="2026-11-30",
        )
    )
    assert images.run() == 1


@pytest.mark.parametrize(
    ("report", "exit_code", "message"),
    [
        (grype_report(), 1, "grype exited with 1"),
        ("not json", 0, "not JSON"),
        ({"matches": []}, 0, "not the expected shape"),
        (grype_report(source_type="directory"), 0, "did not scan an image"),
        (grype_report({"vulnerability": {"id": CVE_A}}), 0, "malformed match"),
        (
            grype_report(
                {
                    "vulnerability": {"id": CVE_A, "severity": "High"},
                    "artifact": {"name": "x", "version": "1"},
                }
            ),
            0,
            "no fix state",
        ),
    ],
)
def test_image_scanner_problems_are_audit_errors(
    images, capsys, report, exit_code, message
):
    images.image("api", report, exit_code)
    assert images.run() == 2
    assert message in capsys.readouterr().out


def test_image_an_image_without_an_exit_code_is_a_usage_error(tmp_path):
    (tmp_path / "i.toml").write_text("", encoding="utf-8")
    with pytest.raises(SystemExit) as stop:
        cv.main(
            ["image", "--ignores", str(tmp_path / "i.toml"), "--report", "api=x.json"],
            today=TODAY,
        )
    assert stop.value.code == 2


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (
            ["--report", "api=x.json", "--exit", "web=0"],
            "exactly one --report and one --exit",
        ),
        (["--report", "API=x.json", "--exit", "API=0"], "short lowercase name"),
        (
            [
                "--report",
                "api=x.json",
                "--exit",
                "api=0",
                "--report",
                "api=y.json",
                "--exit",
                "api=0",
            ],
            "given twice",
        ),
        (["--report", "api=x.json", "--exit", "api=zero"], "is not a number"),
    ],
)
def test_image_arguments_must_pair_every_image(tmp_path, capsys, args, message):
    (tmp_path / "i.toml").write_text("", encoding="utf-8")
    assert (
        cv.main(["image", "--ignores", str(tmp_path / "i.toml"), *args], today=TODAY)
        == 2
    )
    assert message in capsys.readouterr().out
