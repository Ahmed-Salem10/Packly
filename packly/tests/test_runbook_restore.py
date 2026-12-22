"""The restore drill in docs/operations/production-selfhosted.md, as written.

Opt-in (``docker`` marker). The runbook's own shell blocks (``pc``, section
0.2; ``with_pgpass``, section 7; the drill, section 7.1) run unchanged and in
order, as root, inside one throwaway container of the production image with no
network. The only edit is the value the operator fills in: ``run=<run id>``.
Only ``docker`` is replaced. The stand-in records each call, reads the
mounted ``pgpass`` the way libpq does, and refuses a login without a match.
It can also fail, or signal the whole session, at any chosen call.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import pytest

from tests.docker_helpers import docker

pytestmark = pytest.mark.docker

IMAGE = os.environ.get("PACKLY_IMAGE", "packly:ci")
RUNBOOK = (
    Path(__file__).resolve().parents[2]
    / "docs"
    / "operations"
    / "production-selfhosted.md"
)
STEPS = ["restore", "snapshots", "dump", "verify"]

DRIVER = r'''
import glob, hashlib, json, os, pathlib, shutil, subprocess, sys

FAKE = r"""#!/usr/bin/env python3
import json, os, re, signal, sys
from urllib.parse import urlsplit
args = sys.argv[1:]
log = "/calls.jsonl"
number = sum(1 for _ in open(log)) + 1 if os.path.exists(log) else 1
opts = {}
mounts = [b for a, b in zip(args, args[1:]) if a == "-v"]
env = dict(b.split("=", 1) for a, b in zip(args, args[1:]) if a == "-e")
text = " ".join(args)
step = next(name for name, mark in (("restore", "packly.cli.restore"), ("verify", "packly.cli.verify_restore"),
            ("snapshots", " snapshots "), ("dump", "restic dump")) if mark in text)
call = {"step": step, "args": args}
source = next((m.split(":")[0] for m in mounts if m.endswith(":/run/pgpass:ro")), None)
if source:
    st, up = os.stat(source), os.stat(os.path.dirname(source))
    call["pgpass"] = {"uid": st.st_uid, "mode": oct(st.st_mode & 0o777), "dir_uid": up.st_uid, "dir_mode": oct(up.st_mode & 0o777),
                      "lines": [l.rsplit(":", 1)[0] for l in open(source).read().splitlines()]}
secrets = dict(l.rstrip("\n").split("=", 1) for l in open("/opt/packly/env/prod.env"))
url = env.get("PACKLY_RESTORE_ADMIN_URL") or env.get("PACKLY_VERIFY_DATABASE_URL")
if url:
    parts = urlsplit(url)
    want = {"postgres": secrets["PACKLY_PG_SUPERUSER_PASSWORD"], "packly": secrets["PACKLY_PG_APP_PASSWORD"]}[parts.username]
    databases = [parts.path[1:]]
    if step == "restore":
        databases.append(args[args.index("--database") + 1] + "__restoring_x")
    lines = [l.split(":", 4) for l in open(source).read().splitlines()] if source and env.get("PGPASSFILE") == "/run/pgpass" else []
    def password(db):
        for h, p, d, u, value in lines:
            if h in ("*", parts.hostname) and p in ("*", str(parts.port)) and d in ("*", db) and u in ("*", parts.username):
                return value
    call["login"] = all(password(db) == want for db in databases)
with open(log, "a") as out:
    out.write(json.dumps(call) + "\n")
if number == int(os.environ.get("FAIL_AT", "0")):
    how = os.environ["FAIL_HOW"]
    if how != "exit":
        sig = getattr(signal, how)
        signal.signal(sig, signal.SIG_IGN)
        os.killpg(os.getpgrp(), sig)
    sys.exit(1)
if call.get("login") is False:
    sys.exit("password authentication failed")
if step == "snapshots":
    print(json.dumps([{"id": "a1b2c3", "paths": ["/backup/run-20261222T000000Z"]}]))
"""
SECRETS = pathlib.Path("/opt/packly/backup-secrets"); ENV = pathlib.Path("/opt/packly/env")
SU, APP = "5" * 64, "a" * 64


def identity(path):  # not the access time: reading changes it
    st = path.stat()
    return (st.st_ino, st.st_mode, st.st_uid, st.st_gid, st.st_size, st.st_mtime_ns)


def scenario(script, fail_at, how):
    for path in ("/opt/packly", *glob.glob("/run/packly-cred.*")):
        shutil.rmtree(path, ignore_errors=True)
    pathlib.Path("/calls.jsonl").unlink(missing_ok=True)
    ENV.mkdir(parents=True); ENV.chmod(0o700); SECRETS.mkdir(); SECRETS.chmod(0o700); os.chown(SECRETS, 10001, 10001)
    (ENV / "prod.env").write_text(f"PACKLY_PG_SUPERUSER_PASSWORD={SU}\nPACKLY_PG_APP_PASSWORD={APP}\n"); (ENV / "prod.env").chmod(0o600)
    standing = SECRETS / "pgpass"; standing.write_text(f"postgres:5432:packly:packly:{APP}\n"); os.chown(standing, 10001, 10001); standing.chmod(0o400)
    before = (standing.read_bytes(), identity(standing))
    done = subprocess.run(["bash", "/sequence.sh"], env={"PATH": "/fake:" + os.environ["PATH"], "FAIL_AT": str(fail_at), "FAIL_HOW": how},
                          capture_output=True, text=True, start_new_session=True, timeout=60)
    leaks = []
    for top in ("/opt", "/run", "/tmp", "/root", "/var/tmp"):
        for path in pathlib.Path(top).rglob("*"):
            if path.is_file() and path not in (ENV / "prod.env", standing) and (SU in (t := path.read_text(errors="replace")) or APP in t):
                leaks.append(str(path))
    calls = [json.loads(l) for l in open("/calls.jsonl")]
    shown = done.stdout + done.stderr + json.dumps([c["args"] for c in calls])
    return {"fail_at": fail_at, "how": how, "calls": calls, "leftover": glob.glob("/run/packly-cred.*"), "leaks": leaks,
            "standing_unchanged": before == (standing.read_bytes(), identity(standing)),
            "secret_shown": SU in shown or APP in shown, "out": done.stdout[-400:], "err": done.stderr[-400:]}


pathlib.Path("/fake").mkdir(); pathlib.Path("/fake/docker").write_text(FAKE); os.chmod("/fake/docker", 0o755)
request = json.loads(sys.stdin.read())
results = []
for script, fail_at, how in request:
    pathlib.Path("/sequence.sh").write_text(script)
    results.append(scenario(script, fail_at, how))
print(json.dumps(results))
'''


def _block(text: str, after: str) -> str:
    start = text.index("```bash\n", text.index(after)) + len("```bash\n")
    return text[start : text.index("```\n", start)]


def _documented_sequence() -> str:
    text = RUNBOOK.read_text(encoding="utf-8")
    drill = _block(text, "### 7.1 ")
    assert drill.startswith("run=<run id>\n") and drill.count("<run id>") == 1
    # Nothing else is left for the operator to fill in.
    assert not re.search(r"<[a-z][a-z ]*>", drill.removeprefix("run=<run id>\n"))
    return (
        _block(text, "A shell helper used below")
        + _block(text, "## 7. Restore")
        + drill.replace("run=<run id>", "run=0123456789abcdef", 1)
    )


def _run(cases: list[tuple[str, int, str]]) -> list[dict[str, Any]]:
    result = docker(
        "run", "--rm", "-i", "--network", "none", "--user", "0",
        "--entrypoint", "python", IMAGE, "-c", DRIVER,
        stdin=json.dumps(cases),
    )  # fmt: skip
    assert result.code == 0, result.err[-2000:]
    return json.loads(result.out.strip().splitlines()[-1])


def test_the_documented_drill_runs_in_the_written_order():
    [done] = _run([(_documented_sequence(), 0, "exit")])
    assert [c["step"] for c in done["calls"]] == STEPS, done["err"]
    restore, _, dump, verify = done["calls"]
    # Each command has exactly the login it needs, while it runs.
    assert restore["login"] is True and verify["login"] is True
    database = restore["args"][restore["args"].index("--database") + 1]
    assert re.fullmatch(r"packly_drill_\d{12}", database)
    assert restore["pgpass"]["lines"] == ["postgres:5432:*:postgres"]
    assert verify["pgpass"]["lines"] == [f"postgres:5432:{database}:packly"]
    for call in (restore, verify):
        pgpass = call["pgpass"]
        assert (pgpass["uid"], pgpass["mode"]) == (10001, "0o400")
        assert (pgpass["dir_uid"], pgpass["dir_mode"]) == (0, "0o700")
    # The other commands get no temporary credential.
    assert all("pgpass" not in c for c in (done["calls"][1], dump))
    assert "restic dump a1b2c3 /backup/run-20261222T000000Z/manifest.json" in " ".join(
        dump["args"]
    )
    assert "10001 400" in done["out"]
    assert (done["leftover"], done["leaks"]) == ([], [])
    assert done["standing_unchanged"] and not done["secret_shown"]


def test_no_failure_or_interruption_leaves_a_credential_behind():
    script = _documented_sequence()
    cases = [
        (script, step, how)
        for step in range(1, len(STEPS) + 1)
        for how in ("exit", "SIGINT", "SIGHUP", "SIGTERM")
    ]
    for result in _run(cases):
        label = (STEPS[result["fail_at"] - 1], result["how"])
        assert len(result["calls"]) >= result["fail_at"], label  # it was reached
        assert result["leftover"] == [], label
        assert result["leaks"] == [], label
        assert result["standing_unchanged"], label
        assert not result["secret_shown"], label


def test_the_check_notices_a_missing_cleanup_and_a_wrong_database():
    """Negative controls: the same harness on two broken runbooks."""
    script = _documented_sequence()
    trap = "  trap 'rm -rf -- \"$dir\"' EXIT\n"
    entry = "PACKLY_PG_APP_PASSWORD packly_drill_$ts packly"
    assert script.count(trap) == script.count(entry) == 1
    no_cleanup, wrong_database = _run(
        [
            (script.replace(trap, ""), 0, "exit"),
            (script.replace(entry, "PACKLY_PG_APP_PASSWORD packly packly"), 0, "exit"),
        ]
    )
    assert no_cleanup["leftover"] and no_cleanup["leaks"]
    assert wrong_database["calls"][-1]["step"] == "verify"
    assert wrong_database["calls"][-1]["login"] is False
