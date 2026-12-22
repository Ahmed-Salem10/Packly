"""deploy/selfhosted/ops/backup-run.sh: the trust guard and the plaintext
staging cleanup.

Each test builds the production layout in a temporary directory: a release
(``opt/packly/releases/<commit>/deploy``) holding the compose files and an
installed copy of the wrapper, the ``current`` link to it, and the private
env files. The installed copy runs under bash with a fake ``docker`` first
on PATH, which plays the backup CLI: it creates the run's staging directory
(where the real one appears through the /backup mount) and exits with the
chosen code. No Docker, database or network is used.

Linux only: the guard reads owners and modes, which Git Bash on Windows
cannot represent (every file shows 0644 or 0755). CI and the backup
rehearsal container run these tests.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    sys.platform == "win32", reason="owners and modes are not representable in Git Bash"
)

ROOT = Path(__file__).resolve().parents[2]
WRAPPER = ROOT / "deploy" / "selfhosted" / "ops" / "backup-run.sh"

FAKE_DOCKER = r"""#!/usr/bin/env bash
# Records every call; for `compose ... --work-dir /backup/<run>` it creates
# the staging directory under $FAKE_HOST_WORK (or a symbolic link) and exits
# with $FAKE_EXIT.
echo "$*" >> "$FAKE_LOG"
[ "$1" = compose ] || exit 0
run=""
prev=""
for arg in "$@"; do
  [ "$prev" = "--work-dir" ] && run="${arg#/backup/}"
  prev="$arg"
done
[ -n "$run" ] || exit 0
if [ -n "${FAKE_SYMLINK_TO:-}" ]; then
  ln -s "$FAKE_SYMLINK_TO" "$FAKE_HOST_WORK/$run"
else
  mkdir -p "$FAKE_HOST_WORK/$run/files"
  echo plaintext > "$FAKE_HOST_WORK/$run/db.dump"
fi
exit "${FAKE_EXIT:-0}"
"""

# An `rm` that reports success and removes nothing: the failure seen when the
# host path is not the mounted directory, or a removal silently does not happen.
FAKE_RM_NOOP = "#!/usr/bin/env bash\nexit 0\n"


def _bash() -> str:
    found = shutil.which("bash")
    if found is None:
        pytest.skip("bash is required")
    return found


def _dir(path: Path, mode: int = 0o755) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    path.chmod(mode)  # explicit: never depend on the umask
    return path


def _file(path: Path, text: str, mode: int = 0o644) -> Path:
    path.write_text(text)
    path.chmod(mode)
    return path


class Env:
    def __init__(self, tmp_path: Path) -> None:
        self.tmp = tmp_path
        self.bin = _dir(tmp_path / "bin")
        _file(self.bin / "docker", FAKE_DOCKER, 0o755)
        self.log = _file(tmp_path / "docker.log", "")
        # The root-owned layout (owned by the test user here).
        self.packly = _dir(tmp_path / "opt" / "packly")
        self.release = _dir(self.packly / "releases" / "0123abc")
        deploy = _dir(self.release / "deploy")
        _file(deploy / "compose.prod.yml", "name: packly\n")
        _dir(deploy / "selfhosted")
        _file(deploy / "selfhosted" / "compose.datastores.yml", "services: {}\n")
        _dir(deploy / "selfhosted" / "ops")
        self.wrapper = deploy / "selfhosted" / "ops" / "backup-run.sh"
        shutil.copyfile(WRAPPER, self.wrapper)
        self.wrapper.chmod(0o755)
        self.current = self.packly / "current"
        self.current.symlink_to(Path("releases") / "0123abc")
        env_dir = _dir(self.packly / "env", 0o700)
        self.backup_env = _file(env_dir / "backup.env", "RESTIC_REPOSITORY=/x\n", 0o600)
        self.prod_env = _file(
            env_dir / "prod.env", f"PACKLY_BACKUP_ENV_FILE={self.backup_env}\n", 0o600
        )
        self.work = _dir(tmp_path / "work", 0o700)
        # Something else in the work directory that must never be touched.
        _dir(self.work / "repo")
        _file(self.work / "repo" / "config", "restic repository")
        _dir(self.work / "run-keep-me")

    def no_op_rm(self) -> None:
        _file(self.bin / "rm", FAKE_RM_NOOP, 0o755)

    def run(
        self, *, work_dir: str | None = None, script: Path | None = None, **fake: str
    ) -> subprocess.CompletedProcess[str]:
        env = {
            **os.environ,
            "FAKE_BIN": str(self.bin),
            "PACKLY_RELEASE_DIR": str(self.current),
            "PACKLY_ENV_FILE": str(self.prod_env),
            "PACKLY_BACKUP_WORK_DIR": work_dir
            if work_dir is not None
            else str(self.work),
            "PACKLY_BACKUP_TIMEOUT": "60",
            "FAKE_LOG": str(self.log),
            "FAKE_HOST_WORK": str(self.work),
            **fake,
        }
        for name in (
            "PACKLY_BACKUP_PING_URL",
            "PACKLY_COMPOSE_PROJECT",
            "PACKLY_BACKUP_ENV_FILE",
        ):
            if name not in fake:
                env.pop(name, None)
        return subprocess.run(
            [
                _bash(),
                "-c",
                'PATH="$FAKE_BIN:$PATH"; exec bash "$0"',
                str(script or self.wrapper),
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,  # the tests assert on the exit status
        )

    def staging(self) -> list[Path]:
        return sorted(self.work.glob("run-2*"))

    def docker_calls(self) -> list[str]:
        return self.log.read_text().splitlines()


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


def _untouched(env: Env) -> None:
    assert (env.work / "repo" / "config").read_text() == "restic repository"
    assert (env.work / "run-keep-me").is_dir()


def _refused(env: Env, result: subprocess.CompletedProcess[str], needle: str) -> None:
    assert result.returncode == 1, result.stdout + result.stderr
    assert "UNTRUSTED" in result.stderr
    assert needle in result.stderr
    assert env.docker_calls() == []
    assert env.staging() == []
    _untouched(env)


# ─────────────────────────── staging cleanup ───────────────────────────
def test_restorable_run_removes_exactly_its_staging_directory(env):
    result = env.run(FAKE_EXIT="0")
    assert result.returncode == 0, result.stderr
    assert "removed (confirmed)" in result.stdout
    assert env.staging() == []
    _untouched(env)
    [call] = env.docker_calls()
    assert " -p packly " in f" {call} "
    # The compose files come from the release the link names.
    assert f"-f {env.release}/deploy/compose.prod.yml" in call
    assert f"-f {env.release}/deploy/selfhosted/compose.datastores.yml" in call
    assert (
        "run --rm --no-deps --no-TTY backup packly.cli.backup --work-dir /backup/run-"
        in call
    )


def test_cleanup_that_leaves_the_directory_fails_loudly(env):
    env.no_op_rm()
    result = env.run(FAKE_EXIT="0")
    assert result.returncode == 3
    assert "CLEANUP FAILED" in result.stderr
    assert "still exists after removal" in result.stderr
    assert "removed (confirmed)" not in result.stdout
    [left] = env.staging()
    assert (left / "db.dump").exists()
    _untouched(env)


def test_staging_missing_on_the_host_fails_loudly(env, tmp_path):
    # The work dir given to the wrapper is not the one mounted at /backup.
    elsewhere = _dir(tmp_path / "mounted-elsewhere")
    result = env.run(FAKE_EXIT="0", FAKE_HOST_WORK=str(elsewhere))
    assert result.returncode == 3
    assert "not found on this host" in result.stderr
    assert list(elsewhere.glob("run-2*"))  # the plaintext is still there: reported
    _untouched(env)


def test_symbolic_link_staging_is_never_followed(env, tmp_path):
    victim = _dir(tmp_path / "victim")
    _file(victim / "precious", "keep")
    result = env.run(FAKE_EXIT="0", FAKE_SYMLINK_TO=str(victim))
    assert result.returncode == 3
    assert "symbolic link" in result.stderr
    assert (victim / "precious").read_text() == "keep"
    _untouched(env)


@pytest.mark.parametrize("code", ["1", "2"])
def test_not_restorable_keeps_the_staging_copy(env, code):
    result = env.run(FAKE_EXIT=code)
    assert result.returncode == 1
    assert "NOT restorable" in result.stderr
    [kept] = env.staging()
    assert (kept / "db.dump").exists()
    _untouched(env)


@pytest.mark.parametrize(
    "work_dir",
    ["relative/work", "/", "//", "/tmp/../tmp", "/tmp/./x", "/nonexistent/packly-work"],
)
def test_unsafe_work_directory_is_refused_before_anything_runs(env, work_dir):
    result = env.run(work_dir=work_dir, FAKE_EXIT="0")
    assert result.returncode == 1
    assert env.docker_calls() == []
    assert env.staging() == []
    _untouched(env)


# ──────────────────────────────── pings ────────────────────────────────
FAKE_CURL = (
    '#!/usr/bin/env bash\necho "${@: -1}" >> "$FAKE_PINGS"\nexit ${FAKE_CURL_EXIT:-0}\n'
)
PING = "https://ping.invalid/0b7d-secret"


def _pings(
    env: Env, exit_code: str, curl_exit: str = "0"
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    _file(env.bin / "curl", FAKE_CURL, 0o755)
    log = _file(env.tmp / "pings.log", "")
    result = env.run(
        PACKLY_BACKUP_PING_URL=PING,
        FAKE_PINGS=str(log),
        FAKE_EXIT=exit_code,
        FAKE_CURL_EXIT=curl_exit,
    )
    assert PING not in result.stdout + result.stderr  # the URL is a secret
    return result, log.read_text().split()


def test_success_ping_only_after_a_restorable_and_cleaned_up_run(env):
    result, pings = _pings(env, "0")
    assert (result.returncode, pings) == (0, [PING])


@pytest.mark.parametrize("code", ["1", "2"])
def test_a_run_that_is_not_restorable_pings_failure_only(env, code):
    result, pings = _pings(env, code)
    assert (result.returncode, pings) == (1, [f"{PING}/fail"])


def test_failed_cleanup_pings_failure_only(env):
    env.no_op_rm()
    result, pings = _pings(env, "0")
    assert (result.returncode, pings) == (3, [f"{PING}/fail"])


def test_a_refused_run_sends_no_success_ping(env):
    env.wrapper.chmod(0o775)  # untrusted: stops before anything runs
    result, pings = _pings(env, "0")
    assert (result.returncode, pings) == (1, [])  # seen as a MISSED ping


def test_an_unreachable_ping_service_does_not_fail_a_good_backup(env):
    result, _ = _pings(env, "0", curl_exit="7")
    assert result.returncode == 0
    assert "ping failed" in result.stderr


# ───────────────────────────── trust guard ─────────────────────────────
def test_group_writable_compose_file_is_refused(env):
    (env.release / "deploy" / "compose.prod.yml").chmod(0o664)
    _refused(env, env.run(FAKE_EXIT="0"), "compose.prod.yml")


def test_other_writable_directory_in_the_release_is_refused(env):
    (env.release / "deploy" / "selfhosted").chmod(0o757)
    _refused(env, env.run(FAKE_EXIT="0"), "selfhosted")


def test_symbolic_link_inside_the_release_is_refused(env, tmp_path):
    outside = _file(tmp_path / "outside.yml", "services: {}\n")
    (env.release / "deploy" / "selfhosted" / "extra.yml").symlink_to(outside)
    _refused(env, env.run(FAKE_EXIT="0"), "extra.yml")


def test_link_directory_writable_by_others_is_refused(env):
    # Whoever can write /opt/packly can repoint `current`.
    env.packly.chmod(0o777)
    _refused(env, env.run(FAKE_EXIT="0"), str(env.packly))


def test_script_in_an_untrusted_directory_is_refused(env, tmp_path):
    # As if run from a checkout another account can write (not sticky).
    shared = _dir(tmp_path / "shared-checkout", 0o777)
    copy = shared / "backup-run.sh"
    shutil.copyfile(WRAPPER, copy)
    copy.chmod(0o755)
    _refused(env, env.run(FAKE_EXIT="0", script=copy), "shared-checkout")


def test_group_writable_script_is_refused(env):
    env.wrapper.chmod(0o775)
    _refused(env, env.run(FAKE_EXIT="0"), "backup-run.sh")


@pytest.mark.parametrize("mode", [0o640, 0o604, 0o620])
def test_production_env_file_must_be_private(env, mode):
    env.prod_env.chmod(mode)
    _refused(env, env.run(FAKE_EXIT="0"), "prod.env")


def test_backup_env_file_named_in_the_env_file_must_be_private(env):
    env.backup_env.chmod(0o644)
    _refused(env, env.run(FAKE_EXIT="0"), "backup.env")


def test_backup_env_file_from_the_environment_must_be_private(env, tmp_path):
    loose = _file(tmp_path / "loose-backup.env", "RESTIC_REPOSITORY=/x\n", 0o644)
    _refused(
        env,
        env.run(FAKE_EXIT="0", PACKLY_BACKUP_ENV_FILE=str(loose)),
        "loose-backup.env",
    )


def test_missing_release_is_refused(env, tmp_path):
    result = env.run(
        FAKE_EXIT="0", PACKLY_RELEASE_DIR=str(tmp_path / "opt" / "packly" / "nope")
    )
    assert result.returncode == 1
    assert "is not a directory" in result.stderr
    assert env.docker_calls() == []
