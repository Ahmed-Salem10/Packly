"""Throwaway Docker resources for the ``docker`` tests (Step 2.8).

Every container and volume is created here with a ``packly-t28-`` name and a
random suffix, and removed by the caller's fixture. Nothing else is touched.
Docker output is returned, never printed by these helpers.
"""

import subprocess
import uuid
from dataclasses import dataclass


@dataclass(frozen=True)
class Result:
    code: int
    out: str
    err: str


def docker(*args: str, stdin: str | None = None, timeout: float = 180) -> Result:
    done = subprocess.run(
        ["docker", *args],
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=timeout,
        check=False,
    )
    return Result(done.returncode, done.stdout, done.stderr)


def must(*args: str, stdin: str | None = None, timeout: float = 180) -> str:
    result = docker(*args, stdin=stdin, timeout=timeout)
    if result.code != 0:
        raise RuntimeError(f"docker {args[0]} failed with exit {result.code}")
    return result.out


def unique(kind: str) -> str:
    return f"packly-t28-{kind}-{uuid.uuid4().hex[:10]}"


def published_port(container: str, port: int) -> int:
    out = must("port", container, f"{port}/tcp").strip().splitlines()[0]
    return int(out.rsplit(":", 1)[1])


def remove_container(name: str) -> None:
    docker("rm", "-f", "-v", name, timeout=60)


def remove_volume(name: str) -> None:
    docker("volume", "rm", "-f", name, timeout=60)
