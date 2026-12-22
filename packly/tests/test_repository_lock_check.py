"""deploy/selfhosted/ops/repository-lock-check.sh against a stand-in ``curl``
that keeps a bucket in a directory. No network. What matters most: the check
never damages the repository it is checking, whatever goes wrong."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "deploy/selfhosted/ops/repository-lock-check.sh"
)
SECRET = "s3cr3t" * 8

FAKE_CURL = r"""import os, pathlib, signal, sys, urllib.parse
args = sys.argv[1:]; sys.stdin.read()
if args[0] != "-q" and (pathlib.Path(os.environ["HOME"]) / ".curlrc").exists():
    pathlib.Path(os.environ["CALLS"] + ".curlrc-was-read").touch()
opt = lambda name: args[args.index(name) + 1] if name in args else None
method, out, url = opt("-X"), opt("-o"), args[-1]
root, mode = pathlib.Path(os.environ["BUCKET"]), os.environ.get("MODE", "")
calls = pathlib.Path(os.environ["CALLS"])
earlier = calls.read_text().splitlines() if calls.exists() else []
with calls.open("a") as log: log.write(f"{method} {url}\n")
def answer(status, body=b""):
    if not (mode == "nowrite" and method == "GET" and "list-type" not in url): pathlib.Path(out).write_bytes(body)
    print(status, end=""); sys.exit(0)
def error(status, code): answer(status, f"<Error><Code>{code}</Code></Error>".encode())
def stop(name="SIGTERM"):  # like a terminal: the whole session's group, and nothing else
    sig = getattr(signal, name)
    signal.signal(sig, signal.SIG_IGN)
    os.killpg(os.getpgrp(), sig)
path = urllib.parse.urlsplit(url)
key = path.path.split("/", 2)[2] if path.path.count("/") > 1 else ""
if "list-type" in path.query:
    prefix = urllib.parse.parse_qs(path.query)["prefix"][0]
    names = sorted(str(p.relative_to(root)).replace(os.sep, "/") for p in root.rglob("*") if p.is_file())
    answer(200, "".join(f"<Key>{n}</Key>" for n in names if n.startswith(prefix)).split("</Key>")[0].encode() + b"</Key>")
assert key, "a request without an object name"
target, probe = root / key, key.startswith("locks/")
puts = sum(line == f"PUT {url}" for line in earlier)  # the first PUT is the overwrite
if method == "GET":
    if not target.exists(): error(404, "NoSuchKey")
    body = target.read_bytes(); answer(200, body[:-1] if mode == "truncate" else body)
if mode.startswith("answer ") and not probe:
    _, status, code = mode.split(" "); error(int(status), code)
if mode == "offline" and not probe: sys.exit(7)
if target.exists() and ((mode == "locked" and not probe) or (mode == "locked everywhere" and method == "DELETE") or (mode == "locked everywhere" and not probe)):
    error(409, "ObjectLockedByBucketPolicy")
if method == "PUT":
    if mode.startswith("restore fails ") and key.startswith("data/") and 1 <= puts <= int(mode.split()[-1]):
        if puts % 2: error(500, "InternalError")
        sys.exit(28)
    if mode == "interrupt twice" and puts == 1 and key.startswith("data/"):
        stop("SIGHUP"); sys.exit(56)  # the repair's first upload is cut off
    try: body = pathlib.Path(opt("-T")).read_bytes()
    except OSError: sys.exit(26)
    target.parent.mkdir(parents=True, exist_ok=True); target.write_bytes(body)
    if mode == "interrupt probe" and probe: stop()
    answer(200)
if target.exists(): target.unlink()
if mode in ("interrupt", "interrupt twice") and key.startswith("data/"): stop()
if mode == "reply lost" and not probe: sys.exit(56)
answer(204)
"""

pytestmark = pytest.mark.skipif(
    sys.platform == "win32", reason="the stand-in needs a POSIX python3 on PATH"
)


class Bucket:
    def __init__(self, tmp: Path) -> None:
        self.tmp, self.root = tmp, tmp / "bucket"
        self.script = SCRIPT
        self.root.mkdir()
        (tmp / "bin").mkdir()
        curl = tmp / "bin" / "curl"
        curl.write_text(f"#!{sys.executable}\n{FAKE_CURL}")
        curl.chmod(0o755)
        self.env_file = tmp / "backup.env"
        self.env_file.write_bytes(  # Windows line endings, as Notepad writes them
            b"RESTIC_REPOSITORY=s3:https://s3.example/the-bucket\r\n"
            b"AWS_ACCESS_KEY_ID=key\r\nAWS_SECRET_ACCESS_KEY="
            + SECRET.encode()
            + b"\r\n"
        )
        (self.root / "config").write_bytes(b"config")
        for part in ("keys", "data", "index", "snapshots"):
            body = os.urandom(3000)
            name = hashlib.sha256(body).hexdigest()
            folder = self.root / part / (name[:2] if part == "data" else "")
            folder.mkdir(parents=True)
            (folder / name).write_bytes(body)
        self.before = self.state()
        self.earlier = set(Path("/var/tmp").glob("packly-lock-check.*"))

    def state(self) -> dict[str, bytes]:
        return {
            str(p.relative_to(self.root)): p.read_bytes()
            for p in self.root.rglob("*")
            if p.is_file()
        }

    def check(
        self, mode: str = "", *, any_probe: bool = False, **env: str
    ) -> subprocess.CompletedProcess[str]:
        bash = shutil.which("bash")
        if bash is None:
            pytest.skip("bash is required")
        result = subprocess.run(
            [bash, str(self.script), str(self.env_file)],
            start_new_session=True,
            env={
                "PATH": f"{self.tmp / 'bin'}{os.pathsep}{os.environ['PATH']}",
                "HOME": str(self.tmp),
                "PACKLY_LOCK_CHECK_DELAY": "0",
                "BUCKET": str(self.root),
                "CALLS": str(self.tmp / "calls"),
                "MODE": mode,
                **env,
            },
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert SECRET not in result.stdout + result.stderr
        assert any_probe or not self.probes()  # whatever happened
        return result

    def probes(self) -> list[str]:
        return [name for name in self.state() if name.startswith("locks")]

    def calls(self) -> list[str]:
        calls = self.tmp / "calls"
        return calls.read_text().splitlines() if calls.exists() else []

    def writes(self) -> list[str]:
        return [line for line in self.calls() if not line.startswith("GET")]

    def kept(self) -> list[Path]:
        """Working directories left behind by this test's runs."""
        return sorted(set(Path("/var/tmp").glob("packly-lock-check.*")) - self.earlier)


@pytest.fixture
def bucket(tmp_path: Path) -> Iterator[Bucket]:
    made = Bucket(tmp_path)
    yield made
    for left in made.kept():
        shutil.rmtree(left)


def test_lock_rules_in_place_pass(bucket):
    result = bucket.check("locked")
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.count("refused (409 ObjectLockedByBucketPolicy)") == 10
    assert "append-only holds" in result.stdout
    assert bucket.state() == bucket.before


def test_without_rules_it_reports_and_leaves_everything_as_it_was(bucket):
    result = bucket.check()
    assert result.returncode == 1
    assert result.stdout.count("overwrite NOT refused") == 5
    assert result.stdout.count("the object was put back") == 5
    assert bucket.state() == bucket.before


@pytest.mark.parametrize("mode", ["truncate", "nowrite"])
def test_nothing_is_tried_without_a_proven_copy(bucket, mode):
    """A short read, or an answer that never reached the disk."""
    if mode == "truncate":  # `config` has no checksum in its name: both reads agree
        (bucket.root / "config").unlink()
        bucket.before = bucket.state()
    result = bucket.check(mode)
    assert result.returncode == 1
    assert "nothing was tried" in result.stdout
    assert bucket.state() == bucket.before
    assert all("/the-bucket/locks/" in line for line in bucket.writes())


@pytest.mark.parametrize("mode", ["interrupt", "interrupt twice"])
def test_an_interruption_after_the_delete_puts_the_object_back(bucket, mode):
    """Also when a second signal arrives during the repair itself."""
    result = bucket.check(mode)
    assert result.returncode != 0
    assert "interrupted: the object was put back" in result.stdout
    assert bucket.state() == bucket.before


def test_another_bucket_than_the_one_meant_gets_no_request(bucket):
    result = bucket.check(PACKLY_LOCK_CHECK_BUCKET="some-other-bucket")
    assert result.returncode == 2
    assert not (bucket.tmp / "calls").exists()


def test_every_request_stays_inside_the_bucket(bucket):
    """Reads too: the account's bucket list is never asked for."""
    bucket.check()
    urls = [line.split(" ", 1)[1] for line in bucket.calls()]
    assert urls
    for url in urls:
        assert url.startswith(
            (
                "https://s3.example/the-bucket/",
                "https://s3.example/the-bucket?list-type=2&",
            )
        ), url
        assert not url.endswith("/")


# ───────────────────── answers that prove nothing ─────────────────────
@pytest.mark.parametrize(
    "answer",
    [
        "429 SlowDown",
        "403 SignatureDoesNotMatch",
        "403 InvalidAccessKeyId",
        "403 RequestTimeTooSkewed",
        "400 BadRequest",
        "409 OperationAborted",
        "500 InternalError",
        "503 ServiceUnavailable",
    ],
)
def test_only_an_explicit_refusal_counts_as_protection(bucket, answer):
    result = bucket.check(f"answer {answer}")
    assert result.returncode == 1
    assert "refused" not in result.stdout.replace("NOT refused", "")
    assert result.stdout.count(f"overwrite inconclusive ({answer})") == 5
    assert result.stdout.count(f"delete inconclusive ({answer})") == 5
    assert "append-only holds" not in result.stdout
    assert bucket.state() == bucket.before


def test_access_denied_counts_as_refused(bucket):
    result = bucket.check("answer 403 AccessDenied")
    assert result.returncode == 0, result.stdout
    assert result.stdout.count("refused (403 AccessDenied)") == 10


def test_a_failed_connection_is_inconclusive(bucket):
    result = bucket.check("offline")
    assert result.returncode == 1
    assert result.stdout.count("overwrite inconclusive (000 )") == 5
    assert result.stdout.count("delete inconclusive (000 )") == 5
    assert bucket.state() == bucket.before


def test_a_delete_whose_reply_was_lost_is_repaired(bucket):
    result = bucket.check("reply lost")
    assert result.returncode == 1
    assert result.stdout.count("delete answered 000") == 5
    assert result.stdout.count("the object was put back") == 5
    assert bucket.state() == bucket.before


# ─────────────────────────── failed repairs ───────────────────────────
def test_a_failed_repair_is_retried(bucket):
    result = bucket.check("restore fails 4")  # the fifth attempt succeeds
    assert result.stdout.count("the object was put back") == 5
    assert bucket.state() == bucket.before
    assert bucket.kept() == []


def test_a_repair_that_never_succeeds_stops_and_keeps_the_only_copy(bucket):
    result = bucket.check("restore fails 99")
    assert result.returncode == 1
    [(name, body)] = [(n, b) for n, b in bucket.before.items() if n.startswith("data")]
    assert name not in bucket.state()
    assert f"could not put {Path(name).as_posix()} back" in result.stdout
    [kept] = bucket.kept()
    assert str(kept / "copy") in result.stdout
    assert (kept / "copy").read_bytes() == body
    assert (kept / "object-name").read_text().strip() == Path(name).as_posix()
    assert sorted(p.name for p in kept.iterdir()) == ["copy", "object-name"]
    assert kept.stat().st_mode & 0o077 == 0
    # It stopped there: index/ and snapshots/ were not touched.
    assert not [w for w in bucket.writes() if "/index/" in w or "/snapshots/" in w]
    shutil.rmtree(kept)


# ─────────────────────── the probe, and curl itself ───────────────────────
def test_an_interruption_after_writing_the_probe_removes_it(bucket):
    result = bucket.check("interrupt probe")  # check() asserts that none is left
    assert result.returncode != 0
    assert any(w.startswith("DELETE") and "/locks/" in w for w in bucket.writes())
    assert bucket.state() == bucket.before


def test_a_rule_that_covers_locks_is_reported(bucket):
    result = bucket.check("locked everywhere", any_probe=True)
    assert result.returncode == 1
    assert "locks/: the probe could not be deleted" in result.stdout
    assert "delete it by hand" in result.stdout


def test_a_personal_curl_configuration_is_ignored(bucket):
    (bucket.tmp / ".curlrc").write_text("insecure\nproxy = http://attacker.invalid\n")
    assert bucket.check("locked").returncode == 0
    assert not (bucket.tmp / "calls.curlrc-was-read").exists()


def test_a_real_curl_ignores_its_configuration_with_that_option(tmp_path):
    curl = shutil.which("curl")
    if curl is None:
        pytest.skip("curl is not installed")
    (tmp_path / ".curlrc").write_text('write-out = "FROM-CURLRC"\n')
    (tmp_path / "file").write_text("body ")

    def run(*options: str) -> str:
        return subprocess.run(
            [curl, *options, (tmp_path / "file").as_uri()],
            env={"HOME": str(tmp_path), "PATH": os.environ["PATH"]},
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    assert run("-s") == "body FROM-CURLRC"  # the file is honoured...
    assert run("-q", "-s") == "body "  # ...unless -q comes first


def test_a_normal_run_leaves_no_local_files(bucket):
    bucket.check("locked")
    assert bucket.kept() == []


# ──────────────────── the tests notice a broken script ────────────────────
Holds = Callable[["Bucket", "subprocess.CompletedProcess[str]"], bool]


def _curlrc_ignored(bucket: Bucket, _: subprocess.CompletedProcess[str]) -> bool:
    return not (bucket.tmp / "calls.curlrc-was-read").exists()


def _nothing_lost(bucket: Bucket, _: subprocess.CompletedProcess[str]) -> bool:
    return bucket.state() == bucket.before


def _copy_kept(bucket: Bucket, _: subprocess.CompletedProcess[str]) -> bool:
    return [(d / "copy").exists() for d in bucket.kept()] == [True]


def _stopped(bucket: Bucket, _: subprocess.CompletedProcess[str]) -> bool:
    return not [w for w in bucket.writes() if "/index/" in w]


def _not_protected(_: Bucket, result: subprocess.CompletedProcess[str]) -> bool:
    return result.returncode == 1 and "append-only holds" not in result.stdout


def _no_probe(bucket: Bucket, _: subprocess.CompletedProcess[str]) -> bool:
    return not bucket.probes()


FAULTS: dict[str, tuple[str, str, str, Holds]] = {
    "any 4xx counts as refused": (
        '"403 AccessDenied"|"409 ObjectLockedByBucketPolicy") echo refused',
        r"4??\ *) echo refused",
        "answer 429 SlowDown",
        _not_protected,
    ),
    "a single repair attempt": (
        "for attempt in 1 2 3 4 5; do",
        "for attempt in 5; do",
        "restore fails 4",
        _nothing_lost,
    ),
    "the only copy is not kept": (
        '  keep=1; pending=""',
        '  pending=""',
        "restore fails 99",
        _copy_kept,
    ),
    "goes on after a failed repair": (
        'else keep_copy "$key"; exit 1; fi',
        'else keep_copy "$key"; fi',
        "restore fails 99",
        _stopped,
    ),
    "reads the personal curl configuration": (
        "curl -q -sS",
        "curl -sS",
        "locked",
        _curlrc_ignored,
    ),
    "leaves the probe after an interruption": (
        'if [ -n "$probe_pending" ] && ! remove_probe; then',
        "if false; then",
        "interrupt probe",
        _no_probe,
    ),
    "a second signal stops the repair": (
        "  trap '' INT TERM HUP",
        "  trap - INT TERM HUP",
        "interrupt twice",
        _nothing_lost,
    ),
}


@pytest.mark.parametrize("fault", FAULTS)
def test_each_safeguard_is_needed_and_its_loss_is_noticed(tmp_path, fault):
    """The property holds with the real script, and fails once exactly that
    safeguard is removed: neither the check nor its test is vacuous."""
    good, bad, mode, holds = FAULTS[fault]
    source = SCRIPT.read_text("utf-8")
    assert source.count(good) == 1
    broken = tmp_path / "broken.sh"
    broken.write_text(source.replace(good, bad))
    outcomes = {}
    for name, script in (("real", SCRIPT), ("broken", broken)):
        (tmp_path / name).mkdir()
        bucket = Bucket(tmp_path / name)
        bucket.script = script
        (bucket.tmp / ".curlrc").write_text("insecure\n")
        result = bucket.check(mode, any_probe=True)
        outcomes[name] = holds(bucket, result)
        for left in bucket.kept():
            shutil.rmtree(left)
    assert outcomes == {"real": True, "broken": False}
