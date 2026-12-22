"""deploy/selfhosted/systemd/: the backup and host-check unit templates.

Structure is checked everywhere; ``systemd-analyze verify`` runs where it is
installed (the CI runner, the backup rehearsal image), on copies installed
with mode 0644 next to a stub ``docker.service``.
"""

from __future__ import annotations

import configparser
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
UNITS = ROOT / "deploy" / "selfhosted" / "systemd"
OPS = ROOT / "deploy" / "selfhosted" / "ops"
RELEASE = "/opt/packly/current"  # root-owned; never a user's checkout
OPS_ENV = "/opt/packly/env/ops.env"
NAMES = (
    "packly-backup.service",
    "packly-backup.timer",
    "packly-hostcheck.service",
    "packly-hostcheck.timer",
)


def _unit(name: str) -> configparser.ConfigParser:
    parser = configparser.ConfigParser(strict=True, interpolation=None)
    parser.optionxform = str  # type: ignore[assignment,method-assign]
    parser.read_string((UNITS / name).read_text(encoding="utf-8"))
    return parser


def _seconds(value: str) -> int:
    units = {"s": 1, "min": 60, "h": 3600}
    total = 0
    for number, unit in re.findall(r"(\d+)\s*(min|h|s)", value):
        total += int(number) * units[unit]
    return total


def test_exactly_the_four_templates_exist():
    assert sorted(p.name for p in UNITS.iterdir()) == sorted(NAMES)


@pytest.mark.parametrize(
    ("service", "script"),
    [
        ("packly-backup.service", "backup-run.sh"),
        ("packly-hostcheck.service", "host-check.sh"),
    ],
)
def test_services_run_the_repo_script_as_root_oneshot(service, script):
    unit = _unit(service)
    s = unit["Service"]
    assert s["Type"] == "oneshot"
    assert s["User"] == "root" and s["Group"] == "root"
    # A missing env file must fail the unit: no "-" prefix.
    assert s["EnvironmentFile"] == OPS_ENV
    # bash is explicit, so the run never depends on the executable bit.
    assert s["ExecStart"] == f"/usr/bin/bash {RELEASE}/deploy/selfhosted/ops/{script}"
    assert (OPS / script).is_file()
    assert s["UMask"] == "0077"
    assert s["NoNewPrivileges"] == "yes"
    assert s["PrivateTmp"] == "yes"
    assert s["ProtectSystem"] == "full"
    assert s["ProtectHome"] == "yes"
    assert s["Environment"] == "DOCKER_CONFIG=/opt/packly/docker-cli"
    assert "docker.service" in unit["Unit"]["Requires"]
    assert "docker.service" in unit["Unit"]["After"]
    # Started by the timer only.
    assert not unit.has_section("Install")


def test_backup_timeout_leaves_room_for_the_wrapper_bound():
    service = _unit("packly-backup.service")["Service"]
    wrapper = (OPS / "backup-run.sh").read_text(encoding="utf-8")
    default = int(re.search(r"PACKLY_BACKUP_TIMEOUT:-(\d+)", wrapper).group(1))  # type: ignore[union-attr]
    kill_after = int(re.search(r"--kill-after=(\d+)", wrapper).group(1))  # type: ignore[union-attr]
    assert _seconds(service["TimeoutStartSec"]) > default + kill_after


def test_hostcheck_timeout_is_short():
    service = _unit("packly-hostcheck.service")["Service"]
    assert 0 < _seconds(service["TimeoutStartSec"]) <= 300


def test_timers_schedule_their_services():
    backup = _unit("packly-backup.timer")
    assert backup["Timer"]["OnCalendar"] == "*-*-* 02:30:00 UTC"
    assert backup["Timer"]["Persistent"] == "true"
    assert backup["Install"]["WantedBy"] == "timers.target"
    hostcheck = _unit("packly-hostcheck.timer")
    assert hostcheck["Timer"]["OnCalendar"] == "*:0/15"
    assert hostcheck["Install"]["WantedBy"] == "timers.target"
    # Unit= defaults to the same name: no override pointing elsewhere.
    assert "Unit" not in backup["Timer"] and "Unit" not in hostcheck["Timer"]


def test_templates_hold_no_secret_values():
    for name in NAMES:
        text = (UNITS / name).read_text(encoding="utf-8")
        settings = [
            line for line in text.splitlines() if line.startswith("Environment=")
        ]
        assert settings in ([], ["Environment=DOCKER_CONFIG=/opt/packly/docker-cli"]), (
            name
        )
        assert not re.search(r"(?i)(password|secret|token)\s*=", text)


# systemd-analyze also loads the machine's own units and prints their warnings.
# On GitHub's Ubuntu 26.04 runner (systemd 259) three of them use an option that
# systemd has removed. Exactly these lines are not about Packly; every other
# line, from whatever file, still fails the test.
HOST_WARNING = re.compile(
    r"/usr/lib/systemd/system/"
    r"(?:xfs_scrub_all\.service|system-xfs_scrub\.slice|walinuxagent\.service)"
    r":\d+: Support for option CPUAccounting= has been removed and it is ignored"
)

needs_systemd = pytest.mark.skipif(
    shutil.which("systemd-analyze") is None, reason="systemd-analyze not installed"
)


def _complaints(stderr: str) -> list[str]:
    """What systemd-analyze printed, without the known host warnings."""
    lines = (line.strip() for line in stderr.splitlines())
    return [line for line in lines if line and not HOST_WARNING.fullmatch(line)]


def _verify(directory: Path, changes: dict[str, tuple[str, str]]) -> dict[str, str]:
    """Verify all four units as installed (0644, next to a stub docker.service),
    after replacing text in some; returns each unit's problems, if any."""
    for name in NAMES:
        text = (UNITS / name).read_text(encoding="utf-8")
        if name in changes:
            old, new = changes[name]
            assert text.count(old) == 1, old
            text = text.replace(old, new)
        (directory / name).write_text(text, encoding="utf-8")
        (directory / name).chmod(0o644)
    stub = directory / "docker.service"
    stub.write_text("[Unit]\nDescription=stub\n[Service]\nExecStart=/usr/bin/true\n")
    stub.chmod(0o644)
    problems = {}
    for name in NAMES:
        result = subprocess.run(
            ["systemd-analyze", "verify", "--man=no", str(directory / name)],
            env={"SYSTEMD_UNIT_PATH": f"{directory}:", "PATH": "/usr/bin:/bin"},
            capture_output=True,
            text=True,
            check=False,
        )
        complaints = _complaints(result.stderr)
        if result.returncode != 0 or complaints:
            problems[name] = f"exit {result.returncode}: " + "\n".join(complaints)
    return problems


@needs_systemd
def test_systemd_analyze_verify(tmp_path):
    assert _verify(tmp_path, {}) == {}


@needs_systemd
@pytest.mark.parametrize(
    ("name", "old", "new"),
    [
        # An unknown option is only a warning: exit status 0.
        ("packly-backup.service", "NoNewPrivileges=yes", "NoNewPrivilegs=yes"),
        ("packly-hostcheck.service", "TimeoutStartSec=2min", "TimeoutStartSec=soon"),
        ("packly-hostcheck.service", "=/usr/bin/bash ", "=/usr/bin/no-such-shell "),
        ("packly-backup.timer", "OnCalendar=*-*-* 02:30:00 UTC", "OnCalendar=nightly"),
        ("packly-hostcheck.timer", "[Timer]", "[Tmer]"),
    ],
)
def test_systemd_analyze_still_catches_a_mistake_in_our_units(tmp_path, name, old, new):
    problems = _verify(tmp_path, {name: (old, new)})
    assert name in problems
    assert name in problems[name] or new.strip("=[] ") in problems[name], problems


def test_only_the_three_known_host_warnings_are_ignored():
    """The runner's exact output, and near misses that must keep failing."""
    text = "Support for option CPUAccounting= has been removed and it is ignored"
    host = [
        f"/usr/lib/systemd/system/xfs_scrub_all.service:26: {text}",
        f"/usr/lib/systemd/system/system-xfs_scrub.slice:15: {text}",
        f"/usr/lib/systemd/system/walinuxagent.service:21: {text}",
    ]
    assert _complaints("\n".join(host) + "\n") == []
    kept = [
        f"/tmp/x/packly-backup.service:41: {text}",  # the same warning, about ours
        f"/etc/systemd/system/packly-hostcheck.service:9: {text}",
        f"/usr/lib/systemd/system/other.service:3: {text}",  # another host unit
        "/usr/lib/systemd/system/walinuxagent.service:21: Unknown key 'X' in section [Service], ignoring.",
        "packly-backup.service: Command /usr/bin/no-such-shell is not executable: No such file or directory",
        f"{host[0]} packly-backup.service:1: Unknown key",
    ]
    assert _complaints("\n".join([*host, *kept])) == kept


def test_no_unit_refers_to_a_user_home():
    for name in NAMES:
        text = (UNITS / name).read_text(encoding="utf-8")
        assert "/home/" not in text, name
        assert "/root/" not in text, name
