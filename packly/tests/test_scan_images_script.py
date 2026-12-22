"""scripts/scan_images.sh hands on the gate's verdict as its exit status.

The operator and the publish workflow act on that status, and the output is
piped through ``tee``. Runs the real script and the real gate with a stand-in
``docker``; needs bash, so it is skipped on Windows (CI runs it on Linux).
"""

import datetime
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(os.name == "nt", reason="needs a Linux bash")

DOCKER = """#!/usr/bin/env bash
case "$*" in
  save*) : > "$3" ;;
  *anchore/syft*) echo '{}' ;;
  *anchore/grype*) cat "$REPORT"; exit "$GRYPE_EXIT" ;;
  *) exit 99 ;;
esac
"""
TRIAGE = """[[finding]]
ids = ["CVE-2026-1111"]
packages = ["lib"]
images = ["postgres"]
status = "pending"
evidence = "Nobody decided."
reviewed = {today}
expires = {today}

[[finding]]
ids = ["CVE-2026-3333"]
packages = ["lib"]
images = ["postgres"]
status = "accepted"
accepted_for = "review"
versions = ["1"]
approved_by = "somebody"
evidence = "Only behind the reviewers' gate."
reviewed = {today}
expires = {today}
"""


def report(*findings: tuple[str, str]) -> str:
    return json.dumps(
        {
            "descriptor": {"name": "grype"},
            "source": {"type": "image"},
            "matches": [
                {
                    "vulnerability": {
                        "id": identifier,
                        "severity": "Critical",
                        "fix": {"state": state},
                    },
                    "artifact": {"name": "lib", "version": "1"},
                }
                for identifier, state in findings
            ],
        }
    )


PENDING = ("CVE-2026-1111", "not-fixed")
REVIEW_ONLY = ("CVE-2026-3333", "not-fixed")


@pytest.mark.parametrize(
    ("findings", "release", "grype_exit", "expected", "verdict"),
    [
        ([], "1", 0, 0, "PASS"),
        ([PENDING], None, 0, 0, "PASS"),
        ([PENDING], "1", 0, 1, "FAIL"),  # undecided: not for a release
        ([PENDING], "review", 0, 1, "FAIL"),
        ([REVIEW_ONLY], "review", 0, 0, "PASS"),
        ([REVIEW_ONLY], "1", 0, 1, "FAIL"),  # never for production
        ([("CVE-2026-2222", "not-fixed")], None, 0, 1, "FAIL"),  # untriaged
        ([("CVE-2026-1111", "fixed")], None, 0, 1, "FAIL"),
        ([], None, 1, 2, "AUDIT ERROR"),  # the scanner itself failed
        ([], "yes", 0, 2, None),  # a misspelled switch is not "off"
    ],
)
def test_exit_status_is_the_gates(
    tmp_path, findings, release, grype_exit, expected, verdict
):
    repo, fake, out = tmp_path / "repo", tmp_path / "bin", tmp_path / "out"
    (repo / "packly" / "scripts").mkdir(parents=True)
    (repo / "security").mkdir()
    for name in ("scan_images.sh", "check_vulnerabilities.py"):
        shutil.copy(ROOT / "packly" / "scripts" / name, repo / "packly" / "scripts")
    (repo / "security" / "vulnerability-ignores.toml").write_text("")
    today = datetime.datetime.now(datetime.UTC).date().isoformat()
    (repo / "security" / "image-triage.toml").write_text(TRIAGE.format(today=today))
    fake.mkdir()
    (fake / "docker").write_text(DOCKER)
    (fake / "docker").chmod(0o755)
    (tmp_path / "report.json").write_text(report(*findings))
    out.mkdir()
    (out / "gate.txt").write_text("PASS from an older scan")
    env = {
        "PATH": f"{fake}:{os.environ['PATH']}",
        "REPORT": str(tmp_path / "report.json"),
        "GRYPE_EXIT": str(grype_exit),
    }
    if release is not None:
        env["PACKLY_RELEASE_GATE"] = release
    done = subprocess.run(
        [
            "bash",
            str(repo / "packly/scripts/scan_images.sh"),
            str(out),
            "postgres=x:y",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == expected, done.stdout + done.stderr
    if verdict is None:
        assert not (out / "gate.txt").exists()
    else:
        assert (out / "gate.txt").read_text() == done.stdout
        assert done.stdout.startswith(verdict)
