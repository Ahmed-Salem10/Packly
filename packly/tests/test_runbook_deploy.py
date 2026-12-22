"""docs/operations/production-selfhosted.md, executed: the first deployment
(sections 2 to 5.3), a release (8.2), its rollback (8.4) and the switch to a
restored database (7.2).

Opt-in (``docker`` marker). The documented shell blocks run unchanged, in
order, in one root shell, inside a throwaway container of the production
image without network. Only the operator's part is supplied: the ``<...>``
values, and the edits of ``prod.env`` the text asks for. ``docker``, ``git``,
``systemctl`` and ``journalctl`` are stand-ins that keep a small state (what
runs, which release is current) and enforce what matters here: compose's
required variables, and a scanner that is not root.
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

ROOT = Path(__file__).resolve().parents[2]
IMAGE = os.environ.get("PACKLY_IMAGE", "packly:ci")
RUNBOOK = (ROOT / "docs/operations/production-selfhosted.md").read_text("utf-8")
FILES = [
    "deploy/.env.prod.example",
    "deploy/compose.prod.yml",
    "deploy/selfhosted/compose.datastores.yml",
    "packly/scripts/scan_images.sh",
]
OLD, NEW = "a" * 40, "b" * 40
IMAGES = {"API", "WEB", "BACKUP", "CLAMAV", "POSTGRES", "REDIS"}

FAKE = r"""#!/usr/bin/env python3
import json, os, re, sys
name, args = os.path.basename(sys.argv[0]), sys.argv[1:]
S = "/state.json"
state = json.load(open(S))
text = " ".join(args)
fail = os.environ.get("FAIL", "")
def link(): return os.path.basename(os.readlink("/opt/packly/current"))
def env(path): return dict(l.rstrip("\n").split("=", 1) for l in open(path) if re.match(r"[A-Z_]+=", l))
def event(what):
    e = {"what": what, "running": sorted(state["running"]), "current": link()}
    if os.path.exists("/opt/packly/env/prod.env"): e["api_image"] = env("/opt/packly/env/prod.env").get("PACKLY_API_IMAGE", "")
    state["events"].append(e)
def done(code=0, out="", err=""):
    json.dump(state, open(S, "w"))
    if out: print(out)
    if err: print(err, file=sys.stderr)
    sys.exit(code)
if name == "git":
    done(out=state["sha"] if "rev-parse" in args else "")
if name == "gate":
    event("scan gate"); done()
if name == "systemctl":
    if args[0] == "show": done(out="invocation")
    if args[:2] == ["start", "packly-backup.service"]:
        event("backup"); done(1 if fail == "backup" else 0)
    event(text); done()
if name == "journalctl":
    status = "findings" if fail == "findings" else "restorable"
    done(out=json.dumps({"event": "backup_finished", "run_id": "0123abcd", "status": status}, sort_keys=True))
# docker
if args[0] == "build": event("build"); done()
if args[0] == "save": open(args[args.index("--output") + 1], "w").write("tar"); done()
if args[:2] == ["image", "inspect"]: done(out="sha256:" + args[-1].split(":")[0].replace("-", ""))
if args[0] == "inspect": done(out="137" if fail == "drain" else "0")
if args[0] == "run" and "--mount" in args:
    source = re.search(r"source=([^,]+),target=/scan", text)[1]
    tar = source + "/" + re.search(r"docker-archive:/scan/(\S+)", text)[1]
    pid = os.fork()
    if pid == 0:  # the scanner images run as a non-root user; the mount hides the parents
        fd = os.open(source, os.O_PATH); os.setgid(65532); os.setuid(65532)
        try: os.close(os.open(os.path.basename(tar), os.O_RDONLY, dir_fd=fd)); os._exit(0)
        except PermissionError: os._exit(1)
    if os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]): done(1, err="permission denied: /scan")
    done(out='{"descriptor": {"name": "grype"}, "matches": []}')
if args[0] == "run": event("files switch" if "/live" in text else "run"); done()
if args[0] != "compose": event(text); done()
files = [b for a, b in zip(args, args[1:]) if a == "-f"]
values = env(args[args.index("--env-file") + 1])
for f in files:
    for wanted in re.findall(r"\$\{([A-Z_]+):\?", open(f).read()):
        if not values.get(wanted): done(1, err=f"required variable {wanted} is missing a value")
rest = args[args.index("--env-file") + 2:]
if rest[0] == "--profile": rest = rest[2:]
verb, names = rest[0], [a for a in rest[1:] if not a.startswith("-")]
ALL = ["web", "api", "worker", "clamav", "postgres", "redis", "backup-proxy"]
if verb == "up":
    state["running"] = sorted({*state["running"], *(names or ALL)}); event("up " + " ".join(names)); done()
if verb == "stop":
    state["running"] = [r for r in state["running"] if r not in names]; event("stop " + " ".join(names)); done()
if verb == "ps":
    if "--status" in rest: done(out="\n".join(r for r in state["running"] if r in ("web", "api", "worker")))
    done(out="id-worker")
if "alembic" in rest: event("migrate"); done(1 if fail == "migrate" else 0)
if "pg_stat_activity" in text: done(out="1" if fail == "connected" else "0")
if "\\gexec" in (sys.stdin.read() if verb == "exec" and "-tA" in rest else ""):
    changed = "_restore_" in text
    # Two of these run at once (diff): read-only, so the state is not saved.
    if changed and fail == "norestore": sys.exit("database does not exist")
    print("\n".join(f"{t}|1|{'x' if changed and t in ('sessions', 'jobs', 'rfqs') else 'y'}" for t in ("files", "jobs", "rfqs", "sessions", "users"))); sys.exit()
if "RENAME" in text: event("rename"); done(1 if fail == "norestore" else 0)
event(verb); done()
"""

DRIVER = r'''
import json, os, pathlib, re, shutil, subprocess, sys
request = json.loads(sys.stdin.read())
P = pathlib.Path
P("/fake").mkdir()
for name in ("docker", "git", "systemctl", "journalctl", "gate"):
    P("/fake", name).write_text(request["fake"]); os.chmod(f"/fake/{name}", 0o755)
P("/operator").write_text(r"""#!/usr/bin/env python3
import re, sys
path, mode = "/opt/packly/env/prod.env", sys.argv[1]
text = open(path).read()
if mode == "person":
    for item in sys.argv[2:]:
        name, value = item.split("=", 1)
        text = re.sub(rf"^{name}=.*$", lambda m: f"{name}={value}", text, flags=re.M)
else:
    for line in open(sys.argv[2]):
        name, value = line.strip().split("=", 1)
        text = re.sub(rf"^PACKLY_{name.upper()}_IMAGE=.*$", lambda m: f"PACKLY_{name.upper()}_IMAGE={value}", text, flags=re.M)
open(path, "w").write(text)
"""); os.chmod("/operator", 0o755)
results = []
for case in request["cases"]:
    shutil.rmtree("/opt/packly", ignore_errors=True); shutil.rmtree("/root/upload", ignore_errors=True)
    P("/root/upload").mkdir(parents=True)
    for release in (request["old"], request["new"]):
        for path, body in request["files"].items():
            if path.startswith("deploy/"):
                target = P("/opt/packly/releases", release, path); target.parent.mkdir(parents=True, exist_ok=True); target.write_text(body)
    for path, body in request["files"].items():
        target = P("/opt/packly/src", path); target.parent.mkdir(parents=True, exist_ok=True); target.write_text(body); target.chmod(0o755)
    P("/opt/packly/current").symlink_to("releases/" + request["old"])
    if case["running"]:
        P("/opt/packly/env").mkdir()
        example = request["files"]["deploy/.env.prod.example"]
        for name, mark in (("prod.env", "old"), ("prod.env.next", "new")):
            P("/opt/packly/env", name).write_text(re.sub(r"^([A-Z_]+)=$", rf"\1={mark}", example, flags=re.M))
    P("/state.json").write_text(json.dumps({"running": case["running"], "events": [], "sha": request["old"]}))
    P("/sequence.sh").write_text(case["script"])
    done = subprocess.run(["bash", "/sequence.sh"], cwd="/root/upload", capture_output=True, text=True, timeout=120,
                          env={"PATH": "/fake:" + os.environ["PATH"], "HOME": "/root", "PYTHON": "/fake/gate", "FAIL": case["fail"]})
    state = json.loads(P("/state.json").read_text())
    modes = {str(p): oct(p.stat().st_mode & 0o777) for p in (P("/opt/packly/scans"), P("/opt/packly/scans", request["old"]), P("/opt/packly/env/prod.env")) if p.exists()}
    results.append({"code": done.returncode, "out": done.stdout, "err": done.stderr, "events": state["events"], "running": state["running"],
                    "current": os.path.basename(os.readlink("/opt/packly/current")), "modes": modes,
                    "env": P("/opt/packly/env/prod.env").read_text(), "final": sorted(p.name for p in P("/opt/packly/releases").iterdir() if p.is_file())})
print(json.dumps(results))
'''


def _section(start: str, end: str) -> str:
    begin = RUNBOOK.index(start)
    return RUNBOOK[begin : RUNBOOK.index(end, begin + 1)]


def _blocks(text: str) -> list[str]:
    return re.findall(r"^```bash\n(.*?)^```$", text, re.MULTILINE | re.DOTALL)


PC = _blocks(_section("A shell helper used below", "## 1. "))[0]
HELPERS = PC + _blocks(_section("## 7. Restore", "### 7.1 "))[0]


def _run(cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    request = {
        "fake": FAKE,
        "old": OLD,
        "new": NEW,
        "files": {path: (ROOT / path).read_text("utf-8") for path in FILES},
        "cases": [{"fail": "", "running": [], **case} for case in cases],
    }
    result = docker(
        "run", "--rm", "-i", "--network", "none", "--user", "0",
        "--entrypoint", "python", IMAGE, "-c", DRIVER,
        stdin=json.dumps(request),
    )  # fmt: skip
    assert result.code == 0, result.err[-3000:]
    return json.loads(result.out.strip().splitlines()[-1])


# ───────────────────────── first deployment ─────────────────────────
def _first_deployment() -> str:
    secrets = _section("## 2. Directories", "## 3. ")
    person_text = secrets[secrets.index("**Create the Resend webhook now**") :]
    person_text = person_text[: person_text.index("Every name must now have a value")]
    # Exactly what the text tells a person to supply here, and nothing more.
    named = set(re.findall(r"`([A-Z][A-Z_]{5,})`", person_text))
    paths = dict(re.findall(r"^([A-Z_]+)=(\S.*)$", person_text, re.MULTILINE))
    edits = {name: "value" for name in named} | {
        k: "x" if "<" in v else v for k, v in paths.items()
    }
    create, generate, check = _blocks(secrets)
    authority, install = _blocks(_section("## 3. Private CA", "## 4. "))
    [build] = _blocks(_section("## 4. Images", "## 5. "))
    app = "".join(_blocks(_section("### 5.1 ", "### 5.4 ")))
    ids = f"/opt/packly/scans/{OLD}/image-ids.txt"
    return "\n".join(
        [
            PC, create, generate,
            "/operator person " + " ".join(f"'{k}={v}'" for k, v in edits.items()),
            "echo EMPTY-BEGIN", check, "echo EMPTY-END",
            "cd /root/upload", authority,
            install.replace("<the directory holding the uploaded files>", "/root/upload"),
            build, f"/operator images {ids}",
            "pc config --quiet && echo CONFIG-OK", app, "echo LAST=$?",
        ]
    )  # fmt: skip


def test_first_deployment_runs_as_written_from_an_empty_server():
    script = _first_deployment()
    [done] = _run([{"script": script}])
    assert "missing a value" not in done["err"], done["err"][-1500:]
    assert "permission denied" not in done["err"], done["err"][-1500:]
    # Before the images are built only their IDs may be missing.
    empty = done["out"].split("EMPTY-BEGIN\n")[1].split("EMPTY-END")[0].split()
    assert set(empty) == {f"PACKLY_{name}_IMAGE" for name in IMAGES}
    assert "scan gate exit=0" in done["out"]
    assert "CONFIG-OK" in done["out"]
    assert done["out"].rstrip().endswith("LAST=0")
    what = [e["what"] for e in done["events"]]
    order = [
        "build",
        "scan gate",
        "up postgres redis",
        "migrate",
        "up clamav api worker",
    ]
    assert [w for w in dict.fromkeys(what) if w in order] == order
    assert done["modes"] == {
        "/opt/packly/scans": "0o700",
        f"/opt/packly/scans/{OLD}": "0o755",
        "/opt/packly/env/prod.env": "0o600",
    }


def test_first_deployment_check_notices_the_two_old_mistakes():
    """Negative controls: the webhook secret supplied later, and umask 077
    left active for the scan."""
    script = _first_deployment()
    late = re.sub(r"'RESEND_WEBHOOK_SECRET=[^']*'", "", script)
    leaked = script.replace("umask 022\n", "umask 077\n").replace(
        "install -d -m 0755 /opt/packly/scans/$sha    # the scanners are not root\n", ""
    )
    assert late != script and leaked != script
    no_secret, no_access = _run([{"script": late}, {"script": leaked}])
    assert "required variable RESEND_WEBHOOK_SECRET" in no_secret["err"]
    assert "CONFIG-OK" not in no_secret["out"]
    assert "permission denied: /scan" in no_access["err"]
    assert "scan gate exit=0" not in no_access["out"]


# ───────────────────────────── releases ─────────────────────────────
WRITERS = {"web", "api", "worker"}
UP = ["api", "backup-proxy", "clamav", "postgres", "redis", "web", "worker"]


def _release() -> str:
    [block] = _blocks(_section("### 8.2 ", "### 8.3 "))
    script = block.replace("<the new commit, full 40 hex>", NEW)
    assert script != block
    return PC + script


def test_release_backs_up_only_when_nothing_can_write_and_opens_nothing():
    [done] = _run([{"script": _release(), "running": UP}])
    assert done["code"] == 0, done["err"][-1500:]
    events = {e["what"]: e for e in done["events"]}
    what = [e["what"] for e in done["events"]]
    assert what.index("stop web") < what.index("stop api worker") < what.index("backup")
    backup, migrate = events["backup"], events["migrate"]
    # The final backup is the old release's, with every writer stopped.
    assert not WRITERS & set(backup["running"])
    assert (backup["current"], backup["api_image"]) == (OLD, "old")
    # From that backup to the migration nothing was started.
    between = what[what.index("backup") + 1 : what.index("migrate")]
    assert not [w for w in between if w.startswith("up")]
    assert (migrate["current"], migrate["api_image"]) == (NEW, "new")
    # It ends closed: the API alone, no edge, no worker.
    assert WRITERS & set(done["running"]) == {"api"}
    assert "MIGRATED, STILL CLOSED: final backup 0123abcd" in done["out"]
    assert done["final"] == [f"{NEW}.final-backup", f"{NEW}.previous"]


@pytest.mark.parametrize("fail", ["drain", "connected", "backup", "findings"])
def test_release_stops_before_the_switch(fail):
    [done] = _run([{"script": _release(), "running": UP, "fail": fail}])
    assert done["code"] != 0
    assert "migrate" not in [e["what"] for e in done["events"]]
    assert done["current"] == OLD
    assert "PACKLY_API_IMAGE=old" in done["env"]
    assert not WRITERS & set(done["running"])  # closed, not half open
    assert f"{NEW}.previous" not in done["final"]


def test_rollback_returns_to_the_recorded_release_without_opening():
    [block] = _blocks(_section("### 8.4 ", "Never, without an explicit decision"))
    undo = block.replace("<the commit to undo, full 40 hex>", NEW)
    assert undo != block
    for fail in ("", "migrate"):
        [done] = _run(
            [{"script": _release() + "\n" + undo, "running": UP, "fail": fail}]
        )
        assert done["code"] == 0, done["err"][-1500:]
        assert done["current"] == OLD
        assert "PACKLY_API_IMAGE=old" in done["env"]
        assert "final backup: 0123abcd" in done["out"]
        assert not WRITERS & set(done["running"])


# ──────────────────── the switch to a restored copy ────────────────────
def _switch(accept: str) -> str:
    live = _section("### 7.2 ", "Never, without an explicit decision")
    compare, switch = _blocks(
        live[live.index("**See what this restore discards.**") :]
    )[:2]
    filled = switch.replace("<the number of differing tables>", accept)
    assert filled != switch
    return HELPERS + "ts=202612220000\n" + compare + filled


def test_switch_lists_what_is_discarded_and_needs_that_exact_number():
    wrong, empty, right, missing = _run(
        [
            {"script": _switch("2"), "running": UP},
            {"script": _switch(""), "running": UP},
            {"script": _switch("3"), "running": UP},
            {"script": _switch("5"), "running": UP, "fail": "norestore"},
        ]
    )
    # A table changed after the backup is named, not passed over.
    assert "jobs\nrfqs\nsessions\n3 table(s) differ" in right["out"]
    for refused in (wrong, empty):
        assert not {"rename", "files switch"} & {e["what"] for e in refused["events"]}
    assert [e["what"] for e in right["events"]][-2:] == ["rename", "files switch"]
    # Without a restored database the files are never touched.
    assert "files switch" not in [e["what"] for e in missing["events"]]
