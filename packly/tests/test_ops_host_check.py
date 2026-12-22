"""deploy/selfhosted/ops/host-check.sh: minimal host and container checks.

The real script runs under bash with a fake ``docker`` first on PATH that
answers ``info``, ``ps`` and ``inspect`` from environment variables, and
records every call. Disk (``df``) and memory (``/proc/meminfo``) are the real
host's, driven past or under their thresholds by the threshold variables.
Server certificates are generated with openssl into a temporary TLS dir.
No container, network or ping URL is used.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "deploy" / "selfhosted" / "ops" / "host-check.sh"
SERVICES = ("web", "api", "worker", "clamav", "postgres", "redis", "backup-proxy")
READ_ONLY = {"info", "ps", "inspect"}

FAKE_DOCKER = r"""#!/usr/bin/env bash
echo "$*" >> "$FAKE_LOG"
case "$1" in
  info) echo "$FAKE_DOCKER_ROOT" ;;
  ps)
    service=""
    for arg in "$@"; do
      case "$arg" in label=com.docker.compose.service=*) service="${arg#*=*=}" ;; esac
    done
    case " ${FAKE_MISSING:-} " in *" $service "*) exit 0 ;; esac
    echo "id-$service"
    ;;
  inspect)
    id="${!#}"
    var="FAKE_STATE_${id#id-}"; var="${var//-/_}"
    echo "${!var:-running healthy false}"
    ;;
  *) echo "unexpected docker call: $*" >&2; exit 99 ;;
esac
"""


def _bash() -> str:
    if sys.platform == "win32":  # Git Bash, never WSL's bash.exe
        git_bash = Path(r"C:\Program Files\Git\bin\bash.exe")
        if git_bash.exists():
            return str(git_bash)
        pytest.skip("Git Bash is required on Windows")
    found = shutil.which("bash")
    if found is None:
        pytest.skip("bash is required")
    return found


def _posix(path: Path) -> str:
    if sys.platform != "win32":
        return str(path)
    drive, rest = str(path.resolve()).split(":", 1)
    return "/" + drive.lower() + rest.replace("\\", "/")


def _linux_host() -> None:
    meminfo = Path("/proc/meminfo")
    if sys.platform == "win32" or not meminfo.exists():
        pytest.skip("needs a Linux /proc/meminfo with MemAvailable")
    if "MemAvailable:" not in meminfo.read_text():
        pytest.skip("needs a Linux /proc/meminfo with MemAvailable")


class Host:
    def __init__(self, tmp_path: Path) -> None:
        self.tmp = tmp_path
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        self.log = tmp_path / "docker.log"
        self.log.touch()
        docker = self.bin / "docker"
        docker.write_bytes(FAKE_DOCKER.encode())
        docker.chmod(0o755)
        # The installed copy, in a tree only its owner can write (as root's
        # /opt/packly/releases/<commit> in production).
        self.script = self.install(tmp_path / "release", 0o755)

    def install(self, directory: Path, mode: int) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        directory.chmod(mode)
        copy = directory / "host-check.sh"
        shutil.copyfile(SCRIPT, copy)
        copy.chmod(0o755)
        return copy

    def certs(self, days: int) -> Path:
        openssl = shutil.which("openssl")
        if openssl is None:
            pytest.skip("openssl is required")
        tls = self.tmp / f"tls-{days}"
        for name in ("postgres", "redis"):
            (tls / name).mkdir(parents=True)
            subprocess.run(
                [
                    openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                    "-days", str(days), "-subj", f"/CN={name}",
                    "-keyout", str(tls / name / f"{name}.key"),
                    "-out", str(tls / name / f"{name}.crt"),
                ],
                capture_output=True,
                check=True,
            )  # fmt: skip
        return tls

    def run(
        self, script: Path | None = None, **env: str
    ) -> subprocess.CompletedProcess[str]:
        full = {
            **os.environ,
            "FAKE_BIN": _posix(self.bin),
            "FAKE_LOG": _posix(self.log),
            "FAKE_DOCKER_ROOT": "/",
            # Thresholds every real host passes, unless a test changes one.
            "PACKLY_DISK_MAX_PCT": "101",
            "PACKLY_MEM_MIN_PCT": "0",
            **env,
        }
        for name in ("PACKLY_HOSTCHECK_PING_URL", "PACKLY_COMPOSE_PROJECT"):
            if name not in env:
                full.pop(name, None)
        if "PACKLY_TLS_DIR" not in env:
            full.pop("PACKLY_TLS_DIR", None)
        # PATH set INSIDE bash: Git Bash's launcher reorders an outside PATH.
        return subprocess.run(
            [
                _bash(),
                "-c",
                'PATH="$FAKE_BIN:$PATH"; exec bash "$0"',
                _posix(script or self.script),
            ],
            env=full,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,  # the tests assert on the exit status
        )

    def subcommands(self) -> set[str]:
        return {line.split()[0] for line in self.log.read_text().splitlines()}


@pytest.fixture
def host(tmp_path: Path) -> Host:
    return Host(tmp_path)


def _fails(result: subprocess.CompletedProcess[str]) -> list[str]:
    return [line for line in result.stdout.splitlines() if line.startswith("FAIL")]


def test_healthy_host_passes_and_only_reads(host):
    _linux_host()
    result = host.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert _fails(result) == []
    for service in SERVICES:
        assert f"ok:   {service}: running (healthy)" in result.stdout
    assert host.subcommands() <= READ_ONLY
    ps_calls = [c for c in host.log.read_text().splitlines() if c.startswith("ps")]
    assert all("label=com.docker.compose.project=packly" in c for c in ps_calls)
    assert all("label=com.docker.compose.oneoff=False" in c for c in ps_calls)


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ("running unhealthy false", "FAIL: api: unhealthy"),
        ("exited none false", "FAIL: api: exited"),
        ("restarting starting false", "FAIL: api: restarting"),
        ("running healthy true", "FAIL: api: OOM-killed"),
    ],
)
def test_bad_container_state_fails(host, state, expected):
    result = host.run(FAKE_STATE_api=state)
    assert result.returncode == 1
    assert expected in result.stdout
    assert host.subcommands() <= READ_ONLY


def test_missing_container_fails(host):
    result = host.run(FAKE_MISSING="worker")
    assert result.returncode == 1
    assert "FAIL: worker: no container" in result.stdout


def test_disk_over_threshold_fails(host):
    result = host.run(PACKLY_DISK_MAX_PCT="0")
    assert result.returncode == 1
    assert any(line.startswith("FAIL: disk /") for line in _fails(result))


def test_unreadable_disk_path_fails_clearly(host):
    result = host.run(FAKE_DOCKER_ROOT="/nonexistent/docker-root")
    assert result.returncode == 1
    assert "FAIL: disk /nonexistent/docker-root: cannot read its usage" in result.stdout


def test_low_memory_fails(host):
    _linux_host()
    result = host.run(PACKLY_MEM_MIN_PCT="101")
    assert result.returncode == 1
    assert any(line.startswith("FAIL: memory available") for line in _fails(result))


def test_certificates_valid_long_enough_pass(host):
    _linux_host()
    tls = host.certs(days=90)
    result = host.run(PACKLY_TLS_DIR=_posix(tls))
    assert result.returncode == 0, result.stdout
    assert "ok:   postgres.crt valid for more than 30 days" in result.stdout
    assert "ok:   redis.crt valid for more than 30 days" in result.stdout


def test_certificate_expiring_soon_fails(host):
    tls = host.certs(days=10)
    result = host.run(PACKLY_TLS_DIR=_posix(tls))
    assert result.returncode == 1
    assert "postgres.crt expires within 30 days" in result.stdout
    assert "redis.crt expires within 30 days" in result.stdout


def test_missing_certificate_fails(host):
    tls = host.certs(days=90)
    (tls / "redis" / "redis.crt").unlink()
    result = host.run(PACKLY_TLS_DIR=_posix(tls))
    assert result.returncode == 1
    assert "FAIL: missing" in result.stdout
    assert "redis.crt" in result.stdout


@pytest.mark.skipif(
    sys.platform == "win32", reason="modes are not representable in Git Bash"
)
def test_refuses_to_run_from_an_untrusted_directory(host, tmp_path):
    # As if run from a checkout another account can write (not sticky).
    copy = host.install(tmp_path / "shared-checkout", 0o777)
    result = host.run(script=copy)
    assert result.returncode == 1
    assert "UNTRUSTED" in result.stderr
    assert "shared-checkout" in result.stderr
    assert host.log.read_text() == ""  # nothing ran


@pytest.mark.skipif(
    sys.platform == "win32", reason="modes are not representable in Git Bash"
)
def test_refuses_a_group_writable_copy(host):
    host.script.chmod(0o775)
    result = host.run()
    assert result.returncode == 1
    assert "UNTRUSTED" in result.stderr
    assert host.log.read_text() == ""


@pytest.mark.parametrize("healthy", [True, False])
def test_pings_success_or_failure_and_never_prints_the_url(host, tmp_path, healthy):
    _linux_host()
    curl = host.bin / "curl"
    curl.write_bytes(b'#!/usr/bin/env bash\necho "${@: -1}" >> "$FAKE_PINGS"\n')
    curl.chmod(0o755)
    pings, url = tmp_path / "pings.log", "https://ping.invalid/77aa-secret"
    state = {} if healthy else {"FAKE_STATE_api": "running unhealthy false"}
    result = host.run(PACKLY_HOSTCHECK_PING_URL=url, FAKE_PINGS=_posix(pings), **state)
    assert result.returncode == (0 if healthy else 1)
    assert pings.read_text().split() == [url if healthy else f"{url}/fail"]
    assert url not in result.stdout + result.stderr
