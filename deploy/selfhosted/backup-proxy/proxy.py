"""The backup job's only way out: a CONNECT proxy with an exact allowlist.

Runs as the `backup-proxy` service (deploy/selfhosted/compose.datastores.yml)
from the already scanned backup image, standard library only. The backup
container has no route to the internet, the host or the other services: its
networks are internal, with no address on the host. This proxy is the one
peer that can reach out, and it opens a tunnel only to
PACKLY_BACKUP_EGRESS_ALLOW, the off-server restic repository.

* CONNECT only. TLS stays end to end between restic and the repository, so
  the proxy never sees credentials or data. Plain HTTP repositories fail.
* The target must equal an allowed host:port exactly; no wildcards.
* The proxy resolves the name itself, connects to that very address, and
  refuses addresses that are not public. A changed or hostile DNS answer
  therefore cannot point the tunnel at a private or internal address.
* It holds no secret and logs only the decision and the host:port.

What it cannot do: tell two tenants of the same allowed host apart. The
storage credential decides that.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import json
import os
import re
import signal
import socket
import sys

PORT = 3128
MAX_HEADER = 8192
MAX_CONNECTIONS = 64
HEADER_TIMEOUT_S = 10.0
CONNECT_TIMEOUT_S = 30.0  # name resolution and every address together
ADDRESS_TIMEOUT_S = 8.0  # one address: a dead one must not use up the rest
IDLE_TIMEOUT_S = 900.0

_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_TARGET = re.compile(rf"({_LABEL}(?:\.{_LABEL})*):([0-9]{{1,5}})")

Target = tuple[str, int]


def parse_target(text: str) -> Target | None:
    match = _TARGET.fullmatch(text.lower())
    if match is None or not 0 < int(match[2]) < 65536:
        return None
    return match[1], int(match[2])


def parse_allowlist(text: str) -> frozenset[Target]:
    targets = [parse_target(part.strip()) for part in text.split(",")]
    if None in targets:
        raise ValueError(
            "PACKLY_BACKUP_EGRESS_ALLOW must be host:port[,host:port...], exact names only"
        )
    return frozenset(target for target in targets if target is not None)


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


async def resolve(host: str, port: int) -> list[str]:
    found = await asyncio.get_running_loop().getaddrinfo(
        host, port, type=socket.SOCK_STREAM
    )
    return list(dict.fromkeys(str(entry[4][0]) for entry in found))


class Proxy:
    def __init__(self, allowed: frozenset[Target]) -> None:
        self.allowed = allowed
        self.active = 0

    def _log(self, decision: str, target: str) -> None:
        print(json.dumps({"event": "egress", "decision": decision, "target": target}))
        sys.stdout.flush()

    async def _open(
        self, target: Target
    ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter] | None:
        """Connect to the first public address of an allowed target."""
        for address in await resolve(*target):
            if not is_public(address):
                self._log("refused_not_public", f"{target[0]}:{target[1]}")
                continue
            with contextlib.suppress(OSError, TimeoutError):
                return await asyncio.wait_for(
                    asyncio.open_connection(address, target[1]), ADDRESS_TIMEOUT_S
                )
        return None

    async def handle(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        self.active += 1
        try:
            if self.active > MAX_CONNECTIONS:
                await _reply(writer, "503 Service Unavailable")
                return
            await self._serve(reader, writer)
        except (OSError, TimeoutError, asyncio.IncompleteReadError):
            pass
        except asyncio.LimitOverrunError:
            with contextlib.suppress(OSError):
                await _reply(writer, "431 Request Header Fields Too Large")
        finally:
            self.active -= 1
            writer.close()

    async def _serve(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), HEADER_TIMEOUT_S)
        parts = head.split(b"\r\n", 1)[0].decode("latin-1").split(" ")
        if len(parts) != 3 or parts[0] != "CONNECT":
            self._log("refused_method", "-")
            await _reply(writer, "405 Method Not Allowed")
            return
        target = parse_target(parts[1])
        if target is None or target not in self.allowed:
            shown = f"{target[0]}:{target[1]}" if target else "(malformed)"
            self._log("refused_target", shown)
            await _reply(writer, "403 Forbidden")
            return
        upstream = None
        with contextlib.suppress(OSError, TimeoutError):
            upstream = await asyncio.wait_for(self._open(target), CONNECT_TIMEOUT_S)
        if upstream is None:
            self._log("unreachable", f"{target[0]}:{target[1]}")
            await _reply(writer, "502 Bad Gateway")
            return
        self._log("allowed", f"{target[0]}:{target[1]}")
        up_reader, up_writer = upstream
        try:
            await _reply(writer, "200 Connection established")
            await asyncio.gather(_pump(reader, up_writer), _pump(up_reader, writer))
        finally:
            up_writer.close()


async def _reply(writer: asyncio.StreamWriter, status: str) -> None:
    writer.write(f"HTTP/1.1 {status}\r\n\r\n".encode())
    await writer.drain()


async def _pump(src: asyncio.StreamReader, dst: asyncio.StreamWriter) -> None:
    try:
        while data := await asyncio.wait_for(src.read(65536), IDLE_TIMEOUT_S):
            dst.write(data)
            await dst.drain()
        if dst.can_write_eof():
            dst.write_eof()
    except (OSError, TimeoutError):
        dst.close()


async def serve(allowed: frozenset[Target]) -> None:
    stop = asyncio.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(name, stop.set)
    server = await asyncio.start_server(
        Proxy(allowed).handle, "0.0.0.0", PORT, limit=MAX_HEADER
    )
    print(json.dumps({"event": "egress_proxy_started", "allowed": len(allowed)}))
    sys.stdout.flush()
    await stop.wait()
    server.close()


def main() -> int:
    try:
        allowed = parse_allowlist(os.environ.get("PACKLY_BACKUP_EGRESS_ALLOW", ""))
    except ValueError as error:
        print(json.dumps({"event": "egress_proxy_refused", "reason": str(error)}))
        return 2
    asyncio.run(serve(allowed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
