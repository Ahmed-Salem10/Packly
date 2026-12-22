"""Step 2.8 (H4, D6): GitHub Actions are pinned and least-privilege.

Every third-party ``uses:`` must be a full 40-character commit SHA followed by
a ``# v<version>`` comment (the tag it was verified against). Workflows keep
``permissions: contents: read`` and never ask for write scopes, except the
one publication workflow (Phase 7.1D-2), held to the narrow rules below.
"""

import re
from pathlib import Path

import pytest
import yaml  # type: ignore[import-untyped]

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


# Phase 7.1D-2: ONE workflow may publish. Only publish.yml may request write
# scopes, only these three, and only at job level; its only trigger is a
# manual dispatch, and every job is gated by the repository variable AND the
# protected environment. No workflow anywhere creates releases or tags, or
# deploys.
PUBLISH = "publish.yml"
PUBLISH_WRITE_SCOPES = {"packages", "id-token", "attestations"}
PUBLISH_GATE = "vars.PACKLY_PUBLISH_ENABLED == 'true'"
PUBLISH_ENVIRONMENT = "ghcr-publish"
FORBIDDEN = (
    (re.compile(r"\bgh\s+release\b"), "creates a release"),
    (re.compile(r"\bgit\s+tag\b"), "creates a git tag"),
    (re.compile(r"\bgit\s+push\b"), "pushes to the repository"),
    (re.compile(r"/releases\b|/git/(?:refs|tags)\b"), "calls the release or tag API"),
    (
        re.compile(r"action-gh-release|create-release|upload-release-asset"),
        "uses a release action",
    ),
    (re.compile(r"/deployments\b|\bdeploy-?\w*@"), "deploys"),
    (re.compile(r"\bvisibility\b"), "changes package visibility"),
)


def _triggers(doc: dict) -> set[str]:
    # YAML 1.1 reads a bare `on:` key as boolean True.
    on = doc.get("on", doc.get(True))
    if isinstance(on, str):
        return {on}
    if isinstance(on, list):
        return set(on)
    return set(on or {})


def _write_scopes(permissions: object) -> set[str]:
    if permissions in ("write-all",):
        return {"*"}
    if not isinstance(permissions, dict):
        return set()
    return {k for k, v in permissions.items() if str(v).strip() == "write"}


def policy_problems(name: str, text: str) -> list[str]:
    """Every rule a workflow breaks (an empty list: compliant)."""
    problems: list[str] = []
    doc = yaml.safe_load(text)
    if not re.search(r"^permissions:\n  contents: read\n", text, re.MULTILINE):
        problems.append("top-level permissions must be exactly contents: read")
    if "write-all" in text:
        problems.append("write-all")
    if _write_scopes(doc.get("permissions")):
        problems.append("write scope at workflow level")
    jobs = doc.get("jobs") or {}
    for job_name, job in jobs.items():
        scopes = _write_scopes(job.get("permissions"))
        if name != PUBLISH and scopes:
            problems.append(f"{job_name}: write scope outside {PUBLISH}")
        if name == PUBLISH and scopes - PUBLISH_WRITE_SCOPES:
            problems.append(
                f"{job_name}: write scope beyond {sorted(PUBLISH_WRITE_SCOPES)}"
            )
    if name == PUBLISH:
        if _triggers(doc) != {"workflow_dispatch"}:
            problems.append(
                "publish.yml must have workflow_dispatch as its only trigger"
            )
        for job_name, job in jobs.items():
            if PUBLISH_GATE not in str(job.get("if", "")):
                problems.append(f"{job_name}: missing the {PUBLISH_GATE} condition")
            environment = job.get("environment")
            if isinstance(environment, dict):
                environment = environment.get("name")
            if environment != PUBLISH_ENVIRONMENT:
                problems.append(
                    f"{job_name}: missing the {PUBLISH_ENVIRONMENT} environment"
                )
    elif re.search(r"^\s*environment:", text, re.MULTILINE):
        problems.append("only publish.yml may name an environment")
    # Whole-line comments are documentation, not steps.
    code = "\n".join(
        line for line in text.splitlines() if not line.lstrip().startswith("#")
    )
    for pattern, what in FORBIDDEN:
        if pattern.search(code):
            problems.append(f"{what} ({pattern.pattern})")
    return problems


@pytest.mark.parametrize("path", workflow_files(), ids=lambda p: p.name)
def test_workflow_permissions_and_publication_policy(path):
    assert policy_problems(path.name, path.read_text(encoding="utf-8")) == []


def test_the_publish_workflow_exists_and_is_gated_three_ways():
    text = (WORKFLOWS / PUBLISH).read_text(encoding="utf-8")
    doc = yaml.safe_load(text)
    assert _triggers(doc) == {"workflow_dispatch"}
    (job,) = doc["jobs"].values()
    assert job["if"] == PUBLISH_GATE
    assert job["environment"] == PUBLISH_ENVIRONMENT
    assert _write_scopes(job["permissions"]) == PUBLISH_WRITE_SCOPES


def _mutated(old: str, new: str, name: str = PUBLISH) -> list[str]:
    text = (WORKFLOWS / PUBLISH).read_text(encoding="utf-8")
    assert old in text, old
    return policy_problems(name, text.replace(old, new, 1))


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ("  workflow_dispatch:\n", "  push:\n  workflow_dispatch:\n", "only trigger"),
        ("    if: vars.PACKLY_PUBLISH_ENABLED == 'true'\n", "", "condition"),
        (
            "    if: vars.PACKLY_PUBLISH_ENABLED == 'true'\n",
            "    if: true\n",
            "condition",
        ),
        ("    environment: ghcr-publish\n", "", "environment"),
        (
            "      packages: write\n",
            "      packages: write\n      contents: write\n",
            "beyond",
        ),
        (
            "permissions:\n  contents: read\n",
            "permissions:\n  contents: read\n  packages: write\n",
            "workflow level",
        ),
        (
            "          docker logout ghcr.io\n",
            "          docker logout ghcr.io\n          gh release create v1\n",
            "release",
        ),
        (
            "          docker logout ghcr.io\n",
            "          docker logout ghcr.io\n          git tag v1\n",
            "git tag",
        ),
        (
            "          docker logout ghcr.io\n",
            "          docker logout ghcr.io\n          gh api -X PATCH /user/packages/container/packly-api -f visibility=public\n",
            "visibility",
        ),
    ],
    ids=[
        "push-trigger",
        "no-gate",
        "weak-gate",
        "no-environment",
        "extra-scope",
        "top-level-write",
        "release",
        "tag",
        "visibility",
    ],
)
def test_the_policy_rejects_an_unsafe_publish_workflow(old, new, expected):
    assert any(expected in problem for problem in _mutated(old, new)), _mutated(
        old, new
    )


def test_the_policy_rejects_write_scopes_and_environments_elsewhere():
    ci = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
    anchor = "    name: Release dry run (image scan and SBOM, nothing published)\n"
    assert anchor in ci
    writes = ci.replace(anchor, anchor + "    permissions:\n      packages: write\n", 1)
    assert any("outside" in p for p in policy_problems("ci.yml", writes))
    env = ci.replace(anchor, anchor + "    environment: ghcr-publish\n", 1)
    assert any("environment" in p for p in policy_problems("ci.yml", env))
    # The publish workflow's own text is not allowed under another name.
    publish = (WORKFLOWS / PUBLISH).read_text(encoding="utf-8")
    assert any("outside" in p for p in policy_problems("other.yml", publish))


@pytest.mark.parametrize("path", workflow_files(), ids=lambda p: p.name)
def test_workflows_use_no_repository_secrets(path):
    assert "secrets." not in path.read_text(encoding="utf-8")


def test_every_browser_runs_the_whole_suite_without_retries():
    """WebKit runs against the production build, not the dev server, but it
    runs everything: no filter, no retry, no skipped test."""
    job = yaml.safe_load((WORKFLOWS / "ci.yml").read_text(encoding="utf-8"))["jobs"][
        "e2e"
    ]
    matrix = {m["browser"]: m["config"] for m in job["strategy"]["matrix"]["include"]}
    assert matrix == {
        "chromium": "playwright.config.ts",
        "firefox": "playwright.config.ts",
        "webkit": "playwright.prod.config.ts",
    }
    run = [s["run"] for s in job["steps"] if s.get("name") == "Browser tests"]
    assert run == [
        "npm run e2e -- -c ${{ matrix.config }} --project=${{ matrix.browser }}"
    ]
    frontend = WORKFLOWS.parents[1] / "frontend"
    base = (frontend / "playwright.config.ts").read_text(encoding="utf-8")
    prod = (frontend / "playwright.prod.config.ts").read_text(encoding="utf-8")
    assert "retries: 0" in base and "...base," in prod
    for word in ("retries", "grep", "testIgnore", "testMatch"):
        assert word not in prod, word
    spec = (frontend / "e2e" / "auth-browser.spec.ts").read_text(encoding="utf-8")
    bt10 = spec[spec.index('test("BT10: ') :].split("\n});\n", 1)[0]
    assert "test.skip" not in bt10 and "setTimeout" not in bt10


def test_dependabot_watches_github_actions():
    text = (WORKFLOWS.parent / "dependabot.yml").read_text(encoding="utf-8")
    assert re.search(r"^\s*- package-ecosystem: github-actions$", text, re.MULTILINE)


def _dependabot_updates() -> list[dict]:
    config = yaml.safe_load(
        (WORKFLOWS.parent / "dependabot.yml").read_text(encoding="utf-8")
    )
    assert config["version"] == 2
    return config["updates"]


# Phase 7.1A: every dependency manifest in the repository is watched.
EXPECTED_ECOSYSTEMS = {
    ("github-actions", "/"),
    ("uv", "/packly"),
    ("npm", "/frontend"),
    ("docker", "/packly"),
    ("docker", "/frontend"),
}
_MANIFEST = {"uv": "uv.lock", "npm": "package-lock.json", "docker": "Dockerfile"}


def test_dependabot_covers_every_ecosystem():
    seen = {(u["package-ecosystem"], u["directory"]) for u in _dependabot_updates()}
    assert EXPECTED_ECOSYSTEMS <= seen, EXPECTED_ECOSYSTEMS - seen
    root = WORKFLOWS.parents[1]
    for ecosystem, directory in seen:
        marker = _MANIFEST.get(ecosystem)
        if marker:  # the watched directory really holds that manifest
            assert (root / directory.strip("/") / marker).is_file(), directory


def test_dependabot_updates_are_bounded_and_delayed():
    for update in _dependabot_updates():
        name = update["package-ecosystem"]
        assert update["schedule"]["interval"] in {"weekly", "monthly"}, name
        assert 1 <= update["open-pull-requests-limit"] <= 5, name
        # A fresh release waits before it is proposed (version updates only).
        assert update["cooldown"]["default-days"] >= 3, name


def test_security_policy_asks_for_private_reports():
    text = (WORKFLOWS.parents[1] / "SECURITY.md").read_text(encoding="utf-8")
    assert "private vulnerability reporting" in text
    assert "**do not** open a public issue" in text


def test_the_pattern_rejects_tags_and_short_shas():
    for bad in [
        "actions/checkout@v6",
        "actions/checkout@d23441a",
        "actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803",
        "actions/checkout@main # v6",
    ]:
        assert not PINNED.match(bad)
