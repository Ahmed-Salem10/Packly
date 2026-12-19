"""Phase 7.1C-2: backup retention (FD-C2). Dry run unless ``--apply``.

    python -m packly.cli.backup_prune --keep-last N --min-restorable N [--apply]

Both numbers are REQUIRED, with no defaults: the retention schedule is a
founder decision (FD-C2; recommended 7 daily / 4 weekly / 6 monthly with at
least 3 restorable kept). This tool implements the "newest N runs" rule
and the restorable floor; tiered daily/weekly/monthly selection is not
implemented.

Keeps the newest ``--keep-last`` runs of any status and, in every case, the
newest ``--min-restorable`` restorable runs (ST-6): runs with findings can
never push the last good backups out. A forgotten run loses its attestation
and every data snapshot tagged with its run id. Snapshots that are not a
valid candidate (unreadable attestation, missing data, manifest mismatch)
and data snapshots with no attestation at all are REPORTED, never removed:
they need a person to look at them.

Run it with the repository's DELETE credential, which the backup itself
never holds (the backup's credential is append-only). ``--apply`` runs
``restic forget`` for the plan, then ``restic prune``.

Output: one JSON line with snapshot ids, run ids and statuses only.
Exit 0 on success, 1 on any failure.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from typing import Any

from packly.cli.backup_restic import (
    DATA_TAG,
    Processes,
    ProcessFailed,
    Restic,
    candidates,
    retention_plan,
)


def _run_tag(snapshot: dict[str, Any]) -> str | None:
    for tag in snapshot.get("tags") or ():
        if isinstance(tag, str) and tag.startswith("run:"):
            return tag[4:]
    return None


async def plan_and_prune(
    restic: Restic, *, keep_last: int, min_restorable: int, apply: bool
) -> dict[str, Any]:
    if keep_last < 1 or min_restorable < 1:
        raise ValueError("keep_last and min_restorable must be at least 1")
    found, refused = await candidates(restic)
    forget = retention_plan(found, keep_last=keep_last, min_restorable=min_restorable)
    data = await restic.snapshots(DATA_TAG)
    forget_runs = {c.run_id for c in forget}
    attested_runs = {c.run_id for c in found}
    data_ids = [s["id"] for s in data if _run_tag(s) in forget_runs]
    unattested = [s["id"] for s in data if _run_tag(s) not in attested_runs]
    ids = [c.attestation_snapshot for c in forget] + data_ids
    report = {
        "event": "backup_prune",
        "applied": apply,
        "kept_runs": sorted(attested_runs - forget_runs),
        "forget": [
            {
                "run_id": c.run_id,
                "status": c.status,
                "attestation": c.attestation_snapshot,
            }
            for c in forget
        ],
        "forget_data_snapshots": data_ids,
        "refused": refused,  # content-free reasons, left in place
        "unattested_data_snapshots": unattested,  # left in place
    }
    if apply and ids:
        await restic.forget(ids)
        await restic.processes.run(
            "restic prune", restic._argv("prune"), env=restic.env
        )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="packly.cli.backup_prune")
    parser.add_argument("--keep-last", type=int, required=True)
    parser.add_argument("--min-restorable", type=int, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    try:
        report = asyncio.run(
            plan_and_prune(
                Restic(Processes()),
                keep_last=args.keep_last,
                min_restorable=args.min_restorable,
                apply=args.apply,
            )
        )
    except (ValueError, ProcessFailed) as error:
        print(json.dumps({"event": "backup_prune_failed", "reason": str(error)}))
        return 1
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
