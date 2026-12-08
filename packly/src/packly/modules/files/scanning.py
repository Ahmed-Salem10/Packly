"""Malware scanning of uploads (Phase 4, Step 4.3; technical design 8, TD-11).

``Scanner.scan(chunks)`` returns one of:

- ``Clean(engine)``: no signature matched; ``engine`` names the scanner and
  its version, stored with the file;
- ``Infected(signature)``: the upload is refused (422 ``file_rejected_malware``);
- ``Unavailable(reason)``: the scanner could not answer, timed out or
  reported an error; the upload is refused (503 ``scanner_unavailable``).

Fail closed: nothing but ``Clean`` lets an upload reach its final key.

``NullScanner`` (development and tests) scans nothing and marks nothing
scanned; production refuses it at startup (``SCANNER_BACKEND`` must be
``clamd``, the same pattern as the TLS checks). ``ClamdScanner`` speaks the
clamd ``INSTREAM`` protocol over TCP itself, so there is no new Python
dependency. The runtime timeout (``SCANNER_TIMEOUT_SECONDS``, default 30 s)
is a technical default, not a measurement; Step 4.B revisits it.

**Not production-ready until the Step 4.B benchmark passes (PD-17).**
"""

import asyncio
import struct
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol

import structlog

from packly.core import metrics

log = structlog.get_logger("files.scanning")

SCANS = metrics.counter("packly_file_scans_total", "File scans by result.", ("result",))
SCAN_SECONDS = metrics.histogram(
    "packly_file_scan_seconds",
    "Time to scan one upload.",
    buckets=(0.1, 0.25, 0.5, 1, 2, 3, 5, 10, 30, 60),
)
SCANNER_UP = metrics.gauge(
    "packly_scanner_up", "1 when the last scanner call got an answer, else 0."
)

# clamd's own chunk framing; also bounds the memory of one write.
CHUNK = 64 * 1024


@dataclass(frozen=True)
class Clean:
    engine: str


@dataclass(frozen=True)
class Infected:
    signature: str


@dataclass(frozen=True)
class Unavailable:
    reason: str


ScanResult = Clean | Infected | Unavailable


class Scanner(Protocol):
    #: False only for NullScanner: files it passes are not marked scanned.
    marks_scanned: bool

    async def scan(self, chunks: AsyncIterator[bytes]) -> ScanResult: ...


class NullScanner:
    """No scanning (development and tests only; refused in production)."""

    marks_scanned = False

    async def scan(self, chunks: AsyncIterator[bytes]) -> ScanResult:
        async for _ in chunks:
            pass
        return Clean(engine="none")


class ClamdScanner:
    marks_scanned = True

    def __init__(self, host: str, port: int, timeout: float) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout

    async def _command(self, payload: bytes) -> bytes:
        reader, writer = await asyncio.open_connection(self.host, self.port)
        try:
            writer.write(payload)
            await writer.drain()
            return await reader.readuntil(b"\0")
        finally:
            writer.close()
            await writer.wait_closed()

    async def version(self) -> str:
        async with asyncio.timeout(self.timeout):
            reply = await self._command(b"zVERSION\0")
        return reply.rstrip(b"\0").decode("utf-8", "replace").strip()

    async def _instream(self, chunks: AsyncIterator[bytes]) -> bytes:
        reader, writer = await asyncio.open_connection(self.host, self.port)
        try:
            writer.write(b"zINSTREAM\0")
            async for chunk in chunks:
                for start in range(0, len(chunk), CHUNK):
                    part = chunk[start : start + CHUNK]
                    writer.write(struct.pack("!L", len(part)) + part)
                    await writer.drain()
            writer.write(struct.pack("!L", 0))
            await writer.drain()
            return await reader.readuntil(b"\0")
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except (ConnectionError, OSError):
                pass

    async def scan(self, chunks: AsyncIterator[bytes]) -> ScanResult:
        started = time.monotonic()
        try:
            async with asyncio.timeout(self.timeout):
                reply = await self._instream(chunks)
                answer = reply.rstrip(b"\0").decode("utf-8", "replace").strip()
                result = parse_reply(answer)
                if isinstance(result, Clean):
                    result = Clean(engine=await self._engine())
        except TimeoutError:
            result = Unavailable("timeout")
        except (OSError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            result = Unavailable("unreachable")
        SCANNER_UP.set(0 if isinstance(result, Unavailable) else 1)
        SCAN_SECONDS.observe(time.monotonic() - started)
        SCANS.inc(result=type(result).__name__.lower())
        if isinstance(result, Unavailable):
            log.warning("scanner_unavailable", reason=result.reason)
        return result

    async def _engine(self) -> str:
        """``ClamAV <version>/<signatures>/<date>`` trimmed to the column."""
        return (await self.version())[:80] or "clamav"


def parse_reply(answer: str) -> ScanResult:
    """``stream: OK`` | ``stream: <signature> FOUND`` | anything else."""
    if answer == "stream: OK":
        return Clean(engine="clamav")
    if answer.startswith("stream: ") and answer.endswith(" FOUND"):
        return Infected(signature=answer[len("stream: ") : -len(" FOUND")][:200])
    # "INSTREAM size limit exceeded. ERROR", "... ERROR", or garbage.
    return Unavailable("error")


_scanner: Scanner | None = None


def get_scanner() -> Scanner:
    global _scanner
    if _scanner is None:
        from packly.core.config import get_settings

        settings = get_settings()
        if settings.scanner_backend == "clamd":
            assert settings.clamd_host, "validated at startup"
            _scanner = ClamdScanner(
                settings.clamd_host,
                settings.clamd_port,
                settings.scanner_timeout_seconds,
            )
        else:
            _scanner = NullScanner()
    return _scanner


def set_scanner(scanner: Scanner | None) -> None:  # tests
    global _scanner
    _scanner = scanner


def scanner_required() -> bool:
    """True when every stored file must carry a scan (a real scanner is set)."""
    return get_scanner().marks_scanned
