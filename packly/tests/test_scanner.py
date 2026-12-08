"""Phase 4, Step 4.3: the scanner interface and the clamd client (T-7, T-16).

The protocol tests run against a small in-process fake ``clamd`` that speaks
``INSTREAM``, so they need no ClamAV: clean, infected, error reply, server
down, and a server that never answers (timeout). The real-engine tests run
against an actual ``clamd`` when ``PACKLY_CLAMD_HOST`` is set (the CI ClamAV
service); with ``PACKLY_REQUIRE_CLAMD=1`` (set in that CI step) a missing
host fails instead of skipping, so the step cannot pass vacuously.
"""

import asyncio
import os
import struct
from collections.abc import AsyncIterator

import pytest

from packly.modules.files.scanning import (
    ClamdScanner,
    Clean,
    Infected,
    NullScanner,
    Unavailable,
    parse_reply,
)

# The EICAR test string (a harmless standard test file every engine detects).
EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"


async def chunks(*parts: bytes) -> AsyncIterator[bytes]:
    for part in parts:
        yield part


class FakeClamd:
    """Collects the INSTREAM payload, then answers ``reply`` (or hangs)."""

    def __init__(self, reply: bytes | None) -> None:
        self.reply = reply
        self.received = b""
        self.server: asyncio.Server | None = None

    async def handle(self, reader, writer) -> None:
        command = await reader.readuntil(b"\0")
        if command == b"zVERSION\0":
            writer.write(b"ClamAV 1.4.1/27500/Tue Dec  8 09:00:00 2026\0")
        else:
            while True:
                size = struct.unpack("!L", await reader.readexactly(4))[0]
                if size == 0:
                    break
                self.received += await reader.readexactly(size)
            if self.reply is None:
                await asyncio.sleep(3600)  # never answers
            writer.write(self.reply)
        await writer.drain()
        writer.close()

    async def __aenter__(self) -> int:
        self.server = await asyncio.start_server(self.handle, "127.0.0.1", 0)
        return self.server.sockets[0].getsockname()[1]

    async def __aexit__(self, *exc) -> None:
        assert self.server is not None
        self.server.close()


async def test_clean_stream_is_clean_and_names_the_engine():
    fake = FakeClamd(b"stream: OK\0")
    async with fake as port:
        result = await ClamdScanner("127.0.0.1", port, 5).scan(
            chunks(b"a" * 100_000, b"b" * 10)
        )
    assert isinstance(result, Clean)
    assert result.engine.startswith("ClamAV 1.4.1")
    assert fake.received == b"a" * 100_000 + b"b" * 10  # every byte framed


async def test_signature_is_infected():
    async with FakeClamd(b"stream: Eicar-Test-Signature FOUND\0") as port:
        result = await ClamdScanner("127.0.0.1", port, 5).scan(chunks(EICAR))
    assert result == Infected(signature="Eicar-Test-Signature")


async def test_error_reply_is_unavailable_never_clean():
    async with FakeClamd(b"INSTREAM size limit exceeded. ERROR\0") as port:
        result = await ClamdScanner("127.0.0.1", port, 5).scan(chunks(b"x"))
    assert isinstance(result, Unavailable)


async def test_server_down_is_unavailable():
    server = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    server.close()
    await server.wait_closed()
    result = await ClamdScanner("127.0.0.1", port, 2).scan(chunks(b"x"))
    # Refused at once on Linux; on Windows the connect may time out first.
    assert isinstance(result, Unavailable)
    assert result.reason in ("unreachable", "timeout")


async def test_timeout_is_unavailable():
    async with FakeClamd(None) as port:
        result = await ClamdScanner("127.0.0.1", port, 0.5).scan(chunks(b"x"))
    assert result == Unavailable("timeout")


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("stream: OK", Clean(engine="clamav")),
        ("stream: Win.Test.EICAR_HDB-1 FOUND", Infected("Win.Test.EICAR_HDB-1")),
        ("stream: OK FOUND?", Unavailable("error")),
        ("", Unavailable("error")),
        ("garbage", Unavailable("error")),
    ],
)
def test_reply_parsing(answer, expected):
    assert parse_reply(answer) == expected


async def test_null_scanner_marks_nothing_scanned():
    scanner = NullScanner()
    assert scanner.marks_scanned is False
    assert isinstance(await scanner.scan(chunks(EICAR)), Clean)


# ───────────────────── against a real clamd (CI service) ─────────────────────
HOST = os.environ.get("PACKLY_CLAMD_HOST")
needs_clamd = pytest.mark.skipif(
    not HOST and os.environ.get("PACKLY_REQUIRE_CLAMD") != "1",
    reason="no clamd (set PACKLY_CLAMD_HOST)",
)


def _real() -> ClamdScanner:
    assert HOST, "PACKLY_REQUIRE_CLAMD=1 but PACKLY_CLAMD_HOST is not set"
    return ClamdScanner(HOST, int(os.environ.get("PACKLY_CLAMD_PORT", "3310")), 60)


@needs_clamd
async def test_real_clamd_detects_eicar():
    result = await _real().scan(chunks(EICAR))
    assert isinstance(result, Infected), result


@needs_clamd
async def test_real_clamd_detects_eicar_inside_a_pdf():
    pdf = b"%PDF-1.4\n1 0 obj\n<< /Length 68 >>\nstream\n" + EICAR + b"\nendstream\n"
    result = await _real().scan(chunks(pdf))
    assert isinstance(result, Infected), result


@needs_clamd
async def test_real_clamd_passes_a_clean_png():
    png = b"\x89PNG\r\n\x1a\n" + b"\0" * 2048
    result = await _real().scan(chunks(png))
    assert isinstance(result, Clean), result
    assert result.engine.startswith("ClamAV")
