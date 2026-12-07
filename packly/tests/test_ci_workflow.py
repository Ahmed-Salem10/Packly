"""Step 2.8 (H4, D6): GitHub Actions are pinned and least-privilege.

Every third-party ``uses:`` must be a full 40-character commit SHA followed by
a ``# v<version>`` comment (the tag it was verified against). Workflows keep
``permissions: contents: read`` and never ask for write scopes.
"""

import re
from pathlib import Path

import pytest

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"
PINNED = re.compile(r"^[\w.-]+/[\w.-]+(/[\w./-]+)?@[0-9a-f]{40} # v\d+(\.\d+){0,2}$")


def workflow_files() -> list[Path]:
    files = sorted(WORKFLOWS.glob("*.yml")) + sorted(WORKFLOWS.glob("*.yaml"))
    assert files, "no workflows found"
    return files


def uses_lines(path: Path) -> list[str]:
    lines = []
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^\s*(?:-\s+)?uses:\s*(.+?)\s*$", line)
        if match:
            lines.append(match.group(1))
    return lines


@pytest.mark.parametrize("path", workflow_files(), ids=lambda p: p.name)
def test_every_action_is_pinned_to_a_commit_sha(path):
    uses = uses_lines(path)
    assert uses, f"{path.name} uses no actions?"
    for value in uses:
        if value.startswith("./"):
            continue  # local actions are part of this repository
        assert PINNED.match(value), (
            f"{path.name}: not SHA-pinned with a version comment: {value}"
        )


@pytest.mark.parametrize("path", workflow_files(), ids=lambda p: p.name)
def test_workflow_permissions_are_read_only(path):
    text = path.read_text(encoding="utf-8")
    assert re.search(r"^permissions:\n  contents: read\n", text, re.MULTILINE)
    # No scope anywhere may be granted write (or write-all) access.
    assert not re.search(r"^\s*[\w-]+:\s*write\s*$", text, re.MULTILINE)
    assert "write-all" not in text


@pytest.mark.parametrize("path", workflow_files(), ids=lambda p: p.name)
def test_workflows_use_no_repository_secrets(path):
    assert "secrets." not in path.read_text(encoding="utf-8")


def test_dependabot_watches_github_actions():
    text = (WORKFLOWS.parent / "dependabot.yml").read_text(encoding="utf-8")
    assert re.search(r"^\s*- package-ecosystem: github-actions$", text, re.MULTILINE)


def test_the_pattern_rejects_tags_and_short_shas():
    for bad in [
        "actions/checkout@v6",
        "actions/checkout@d23441a",
        "actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803",
        "actions/checkout@main # v6",
    ]:
        assert not PINNED.match(bad)
