"""Phase 7.1C-2: child processes (pg_dump, pg_restore, restic) and attestations.

Every child process is registered in a ``Processes`` set, so the watchdog
can stop all of them: SIGTERM, a grace period, then SIGKILL.

restic is configured only through its own environment variables
(``RESTIC_REPOSITORY``, ``RESTIC_PASSWORD_FILE`` and the storage
credentials), supplied by the operator at run time: no secret is ever put on
a command line or into a log. Its output is parsed, never printed.

Attestations (blueprint ST-1..ST-7). A backup run writes its data snapshot
first, then a separate, small ATTESTATION snapshot that says what the data
snapshot is worth:

* ``restorable``: complete and clean;
* ``findings``: complete, but with integrity findings (a missing object, an
  invalid index, an unexpected grant or setting); never selected by default;
* ``failed``: the run did not complete; never selectable.

A data snapshot with no attestation is never selectable either (a run that
died between the two, WD-6). The attestation names its data snapshot and the
SHA-256 of that snapshot's manifest; a mismatch is refused (ST-7).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import signal
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ATTESTATION_TAG = "packly-attestation"
DATA_TAG = "packly-backup"
STATUSES = ("restorable", "findings", "failed")


class ProcessFailed(RuntimeError):
    def __init__(self, what: str, code: int | None) -> None:
        super().__init__(f"{what} exited with {code}")
        self.what = what
        self.code = code


@dataclass
class Processes:
    """Running children; the watchdog stops every one of them."""

    running: set[asyncio.subprocess.Process] = field(default_factory=set)
    grace_s: float = 10.0

    async def start(
        self,
        argv: Sequence[str],
        *,
        env: Mapping[str, str] | None = None,
        cwd: Path | None = None,
        stdin: bytes | None = None,
        stdout_file: Path | None = None,
        stderr_file: Path | None = None,
    ) -> asyncio.subprocess.Process:
        out = open(stdout_file, "wb") if stdout_file else asyncio.subprocess.PIPE  # noqa: SIM115, ASYNC230 (a local log file, opened once per child)
        err = open(stderr_file, "wb") if stderr_file else asyncio.subprocess.PIPE  # noqa: SIM115, ASYNC230 (a local log file, opened once per child)
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv,
                env=dict(env) if env is not None else None,
                cwd=cwd,
                stdin=asyncio.subprocess.PIPE
                if stdin is not None
                else asyncio.subprocess.DEVNULL,
                stdout=out,
                stderr=err,
                # Its own process group: a signal to the coordinator's group
                # (a terminal Ctrl-C) never reaches the child first.
                start_new_session=sys.platform != "win32",
            )
        finally:
            for handle in (out, err):
                if not isinstance(handle, int):
                    handle.close()
        self.running.add(proc)
        if stdin is not None and proc.stdin is not None:
            proc.stdin.write(stdin)
            await proc.stdin.drain()
            proc.stdin.close()
        return proc

    async def wait(self, proc: asyncio.subprocess.Process) -> tuple[int, bytes, bytes]:
        try:
            out, err = await proc.communicate()
        finally:
            if proc.returncode is not None:
                self.running.discard(proc)
        return (
            proc.returncode if proc.returncode is not None else -1,
            out or b"",
            err or b"",
        )

    async def run(
        self, what: str, argv: Sequence[str], *, check: bool = True, **kwargs: Any
    ) -> tuple[int, bytes, bytes]:
        proc = await self.start(argv, **kwargs)
        code, out, err = await self.wait(proc)
        if check and code != 0:
            raise ProcessFailed(what, code)
        return code, out, err

    async def stop_all(self) -> None:
        """SIGTERM, grace period, SIGKILL, for every running child."""
        await asyncio.gather(
            *(stop_process(p, self.grace_s) for p in list(self.running))
        )
        self.running.clear()


async def stop_process(proc: asyncio.subprocess.Process, grace_s: float) -> None:
    if proc.returncode is not None:
        return
    try:
        proc.send_signal(
            signal.SIGTERM
        ) if sys.platform != "win32" else proc.terminate()
    except ProcessLookupError:
        return
    try:
        await asyncio.wait_for(proc.wait(), grace_s)
    except TimeoutError:
        try:
            proc.kill()
        except ProcessLookupError:
            return
        await proc.wait()


# ───────────────────────── restic ─────────────────────────
@dataclass
class Restic:
    processes: Processes
    binary: str = "restic"
    host: str = "packly"
    env: Mapping[str, str] = field(default_factory=lambda: dict(os.environ))

    def _argv(self, *args: str) -> list[str]:
        return [self.binary, "--no-cache", "--quiet", *args]

    async def backup_dir(self, path: Path, run_id: str) -> str:
        """Back up ``path``; returns the new snapshot id."""
        _, out, _ = await self.processes.run(
            "restic backup",
            self._argv(
                "backup",
                "--json",
                "--host",
                self.host,
                "--tag",
                DATA_TAG,
                "--tag",
                f"run:{run_id}",
                str(path),
            ),
            env=self.env,
        )
        return _summary_snapshot(out)

    async def backup_attestation(self, attestation: Mapping[str, Any]) -> str:
        status = attestation["status"]
        assert status in STATUSES
        _, out, _ = await self.processes.run(
            "restic backup (attestation)",
            self._argv(
                "backup",
                "--json",
                "--host",
                self.host,
                "--stdin",
                "--stdin-filename",
                "attestation.json",
                "--tag",
                ATTESTATION_TAG,
                "--tag",
                f"status:{status}",
                "--tag",
                f"run:{attestation['run_id']}",
            ),
            env=self.env,
            stdin=json.dumps(attestation, sort_keys=True).encode(),
        )
        return _summary_snapshot(out)

    async def snapshots(self, tag: str) -> list[dict[str, Any]]:
        _, out, _ = await self.processes.run(
            "restic snapshots",
            self._argv("snapshots", "--json", "--tag", tag),
            env=self.env,
        )
        return json.loads(out or b"[]")

    async def dump(self, snapshot: str, path: str) -> bytes:
        _, out, _ = await self.processes.run(
            "restic dump", self._argv("dump", snapshot, path), env=self.env
        )
        return out

    async def restore_folder(self, snapshot: str, folder: str, target: Path) -> None:
        """Restore the CONTENTS of ``folder`` (as backed up) into ``target``."""
        await self.processes.run(
            "restic restore",
            self._argv("restore", f"{snapshot}:{folder}", "--target", str(target)),
            env=self.env,
        )

    async def forget(self, snapshot_ids: Sequence[str]) -> None:
        if snapshot_ids:
            await self.processes.run(
                "restic forget", self._argv("forget", *snapshot_ids), env=self.env
            )


def _summary_snapshot(out: bytes) -> str:
    for line in out.decode("utf-8", "replace").splitlines():
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if message.get("message_type") == "summary" and message.get("snapshot_id"):
            return str(message["snapshot_id"])
    raise ProcessFailed("restic backup (no snapshot id)", 0)


# ───────────────────────── selection (ST-1..ST-7) ─────────────────────────
@dataclass(frozen=True)
class Candidate:
    attestation_snapshot: str
    data_snapshot: str
    run_id: str
    status: str
    manifest_sha256: str
    staging_path: str
    findings: tuple[str, ...]
    time: str


class NothingSelectable(RuntimeError):
    pass


def findings_key(findings: Sequence[str]) -> tuple[str, ...]:
    return tuple(sorted(set(findings)))


def choose(
    candidates: Sequence[Candidate],
    *,
    run_id: str | None = None,
    approved_findings: Sequence[str] | None = None,
) -> Candidate:
    """The newest selectable candidate.

    ``restorable`` only, unless ``approved_findings`` is given: then a
    ``findings`` attestation is accepted only when its finding set equals the
    approved set EXACTLY (ST-2). ``failed`` is never selectable. Candidates
    must already be checked against their manifest (``verified``).
    """
    approved = (
        findings_key(approved_findings) if approved_findings is not None else None
    )
    pool = [c for c in candidates if run_id is None or c.run_id == run_id]
    for candidate in sorted(pool, key=lambda c: c.time, reverse=True):
        if candidate.status == "restorable":
            return candidate
        if (
            candidate.status == "findings"
            and approved is not None
            and findings_key(candidate.findings) == approved
        ):
            return candidate
    raise NothingSelectable(
        "no selectable backup (restorable, or findings exactly approved)"
    )


async def candidates(restic: Restic) -> tuple[list[Candidate], list[str]]:
    """Every attestation whose data snapshot exists and whose manifest matches.

    Returns the candidates and a list of refusals (content-free reasons).
    """
    data = {s["id"]: s for s in await restic.snapshots(DATA_TAG)}
    data.update({s["short_id"]: s for s in data.copy().values() if "short_id" in s})
    found: list[Candidate] = []
    refused: list[str] = []
    for snap in await restic.snapshots(ATTESTATION_TAG):
        try:
            attestation = json.loads(await restic.dump(snap["id"], "/attestation.json"))
        except (ProcessFailed, ValueError):
            refused.append(f"{snap['id'][:8]}: unreadable attestation")
            continue
        status = attestation.get("status")
        if status not in STATUSES:
            refused.append(f"{snap['id'][:8]}: unknown status")
            continue
        data_id = attestation.get("data_snapshot")
        if status != "failed":
            if data_id not in data:
                refused.append(f"{snap['id'][:8]}: data snapshot missing")
                continue
            manifest = await restic.dump(
                data_id, f"{attestation['staging_path'].rstrip('/')}/manifest.json"
            )
            if hashlib.sha256(manifest).hexdigest() != attestation.get(
                "manifest_sha256"
            ):
                refused.append(f"{snap['id'][:8]}: manifest hash mismatch")
                continue
        found.append(
            Candidate(
                attestation_snapshot=snap["id"],
                data_snapshot=data_id or "",
                run_id=str(attestation.get("run_id")),
                status=status,
                manifest_sha256=str(attestation.get("manifest_sha256")),
                staging_path=str(attestation.get("staging_path")),
                findings=tuple(attestation.get("findings") or ()),
                time=str(snap.get("time", "")),
            )
        )
    return found, refused


# ───────────────────────── retention (FD-C2) ─────────────────────────
def retention_plan(
    attestations: Sequence[Candidate], *, keep_last: int, min_restorable: int
) -> list[Candidate]:
    """The attestations to FORGET (with their data snapshots).

    Keeps the newest ``keep_last`` runs of any status, and in every case the
    newest ``min_restorable`` restorable runs (ST-6): a run of findings can
    never push the last good backups out.
    """
    ordered = sorted(attestations, key=lambda c: c.time, reverse=True)
    keep = {c.attestation_snapshot for c in ordered[:keep_last]}
    keep |= {
        c.attestation_snapshot
        for c in [c for c in ordered if c.status == "restorable"][:min_restorable]
    }
    return [c for c in ordered if c.attestation_snapshot not in keep]
