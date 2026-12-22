"""deploy/selfhosted/backup-proxy/proxy.py: the backup job's egress allowlist.

The real proxy code on 127.0.0.1, with a local upstream standing in for the
repository. Name resolution is replaced only where a test needs a public
address to answer locally; no external connection is made.
"""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Self

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "deploy"
    / "selfhosted"
    / "backup-proxy"
    / "proxy.py"
)
REPO = "repo.example.com"


@pytest.fixture
def proxy() -> ModuleType:
    spec = importlib.util.spec_from_file_location("packly_backup_proxy", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Rig:
    """The proxy and an echo upstream; counts what reaches the upstream."""

    def __init__(self, module: ModuleType, allow: str | None = None) -> None:
        self.module, self.allow, self.reached = module, allow, 0

    async def __aenter__(self) -> Self:
        self.upstream = await asyncio.start_server(self._echo, "127.0.0.1", 0)
        self.up_port = self.upstream.sockets[0].getsockname()[1]
        allowed = self.module.parse_allowlist(self.allow or f"{REPO}:{self.up_port}")
        self.server = await asyncio.start_server(
            self.module.Proxy(allowed).handle,
            "127.0.0.1",
            0,
            limit=self.module.MAX_HEADER,
        )
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *_: object) -> None:
        self.server.close()
        self.upstream.close()

    async def _echo(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        self.reached += 1
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
        writer.close()

    async def ask(self, request: bytes, payload: bytes = b"") -> tuple[bytes, bytes]:
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        writer.write(request)
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 10)
        body = b""
        if payload:
            writer.write(payload)
            writer.write_eof()
            body = await asyncio.wait_for(reader.read(-1), 10)
        writer.close()
        return head.split(b"\r\n", 1)[0], body


def _connect(target: str) -> bytes:
    return f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode()


@pytest.fixture
def local_repository(proxy, monkeypatch):
    """The repository's name resolves to a "public" address served locally."""

    async def resolve(host: str, port: int) -> list[str]:
        return ["127.0.0.1"]

    monkeypatch.setattr(proxy, "resolve", resolve)
    monkeypatch.setattr(proxy, "is_public", lambda address: True)


async def test_allowed_target_is_tunnelled_unchanged(proxy, local_repository, capsys):
    async with Rig(proxy) as rig:
        payload = bytes(range(256)) * 4096
        status, body = await rig.ask(
            _connect(f"REPO.example.com:{rig.up_port}"), payload
        )
        assert status == b"HTTP/1.1 200 Connection established"
        assert body == payload
        assert rig.reached == 1
    assert '"decision": "allowed"' in capsys.readouterr().out


@pytest.mark.parametrize(
    "target",
    [
        "example.com:{port}",
        "evil.repo.example.com:{port}",
        "repo.example.com.evil.net:{port}",
        "repo.example.com:22",
        "127.0.0.1:{port}",
        "169.254.169.254:80",
        "postgres:5432",
        "[::1]:{port}",
        "repo.example.com",
        "user@repo.example.com:{port}",
        "*:443",
    ],
)
async def test_any_other_target_is_refused(proxy, local_repository, target):
    async with Rig(proxy) as rig:
        status, _ = await rig.ask(_connect(target.format(port=rig.up_port)))
        assert status == b"HTTP/1.1 403 Forbidden"
        assert rig.reached == 0


@pytest.mark.parametrize("method", ["GET", "POST", "connect", "OPTIONS"])
async def test_only_connect_is_served(proxy, local_repository, method):
    async with Rig(proxy) as rig:
        url = f"http://{REPO}:{rig.up_port}/"
        status, _ = await rig.ask(f"{method} {url} HTTP/1.1\r\n\r\n".encode())
        assert status == b"HTTP/1.1 405 Method Not Allowed"
        assert rig.reached == 0


async def test_an_allowed_name_that_resolves_to_a_private_address_is_refused(
    proxy, monkeypatch, capsys
):
    """DNS cannot turn the allowed name into a way to the host or a service.
    The real address check runs here."""

    async def resolve(host: str, port: int) -> list[str]:
        return ["127.0.0.1", "172.17.0.1", "169.254.169.254", "::ffff:10.0.0.5"]

    monkeypatch.setattr(proxy, "resolve", resolve)
    async with Rig(proxy) as rig:
        status, _ = await rig.ask(_connect(f"{REPO}:{rig.up_port}"))
        assert status == b"HTTP/1.1 502 Bad Gateway"
        assert rig.reached == 0
    assert capsys.readouterr().out.count("refused_not_public") == 4


async def test_a_dead_address_does_not_block_the_next_one(proxy, monkeypatch):
    async def resolve(host: str, port: int) -> list[str]:
        return ["192.0.2.1", "127.0.0.1"]

    real = asyncio.open_connection

    async def open_connection(host: str, port: int, **kwargs):
        if host == "192.0.2.1":
            await asyncio.sleep(3600)  # packets silently dropped
        return await real(host, port, **kwargs)

    monkeypatch.setattr(proxy, "resolve", resolve)
    monkeypatch.setattr(proxy, "is_public", lambda address: True)
    monkeypatch.setattr(proxy, "ADDRESS_TIMEOUT_S", 0.2)
    async with Rig(proxy) as rig:
        monkeypatch.setattr(asyncio, "open_connection", open_connection)
        status, body = await rig.ask(_connect(f"{REPO}:{rig.up_port}"), b"ping")
        assert (status, body) == (b"HTTP/1.1 200 Connection established", b"ping")


async def test_oversized_header_is_refused(proxy, local_repository):
    async with Rig(proxy) as rig:
        filler = b"X: " + b"a" * (2 * proxy.MAX_HEADER)
        status, _ = await rig.ask(
            _connect(f"{REPO}:{rig.up_port}")[:-2] + filler + b"\r\n\r\n"
        )
        assert status.startswith(b"HTTP/1.1 431")
        assert rig.reached == 0


@pytest.mark.parametrize(
    ("address", "public"),
    [
        ("8.8.8.8", True),
        ("2606:4700::1111", True),
        ("10.0.0.1", False),
        ("172.17.0.1", False),
        ("192.168.1.1", False),
        ("100.64.0.1", False),
        ("127.0.0.1", False),
        ("169.254.169.254", False),
        ("0.0.0.0", False),
        ("224.0.0.1", False),
        ("::1", False),
        ("fd00::1", False),
        ("::ffff:127.0.0.1", False),
    ],
)
def test_public_address_check(proxy, address, public):
    assert proxy.is_public(address) is public


@pytest.mark.parametrize(
    "text",
    [
        "",
        "repo.example.com",
        "*:443",
        "*.example.com:443",
        "a.b:0",
        "a.b:70000",
        "a.b:443,",
    ],
)
def test_an_unusable_allowlist_stops_the_proxy(proxy, monkeypatch, capsys, text):
    monkeypatch.setenv("PACKLY_BACKUP_EGRESS_ALLOW", text)
    assert proxy.main() == 2
    assert "egress_proxy_refused" in capsys.readouterr().out


def test_allowlist_accepts_several_exact_targets(proxy):
    assert proxy.parse_allowlist("a.example:443, B.example:8443") == {
        ("a.example", 443),
        ("b.example", 8443),
    }
