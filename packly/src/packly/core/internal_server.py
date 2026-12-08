"""A minimal internal HTTP listener for health and metrics (Step 3.3).

Serves only ``GET`` for a fixed set of paths on a separate port that is
never published to the internet (design 10.3, 10.5). No request body, query
string or header influences the response; each request has a 5 second read
deadline and an 8 KiB header limit, so a misbehaving client cannot hold it.
"""

import asyncio
import contextlib
from collections.abc import Awaitable, Callable

import structlog

log = structlog.get_logger("internal_server")

Handler = Callable[[], Awaitable[tuple[int, str, str]]]  # status, type, body
_REASONS = {
    200: "OK",
    404: "Not Found",
    405: "Method Not Allowed",
    503: "Service Unavailable",
}
_MAX_HEADER = 8192


class InternalServer:
    def __init__(self, routes: dict[str, Handler], host: str, port: int) -> None:
        self.routes, self.host, self.port = routes, host, port
        self._server: asyncio.Server | None = None

    @property
    def bound_port(self) -> int:
        assert self._server is not None
        return self._server.sockets[0].getsockname()[1]

    async def start(self) -> None:
        self._server = await asyncio.start_server(
            self._handle, self.host, self.port, limit=_MAX_HEADER
        )
        log.info("internal_server_started", host=self.host, port=self.bound_port)

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            with contextlib.suppress(Exception):
                await self._server.wait_closed()
            self._server = None

    async def _handle(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            async with asyncio.timeout(5):
                head = await reader.readuntil(b"\r\n\r\n")
            request_line = head.split(b"\r\n", 1)[0].decode("latin-1")
            parts = request_line.split(" ")
            method, target = (parts[0], parts[1]) if len(parts) == 3 else ("", "")
            path = target.split("?", 1)[0]
            if method != "GET":
                status, ctype, body = 405, "text/plain", "method not allowed\n"
            elif path not in self.routes:
                status, ctype, body = 404, "text/plain", "not found\n"
            else:
                status, ctype, body = await self.routes[path]()
        except (
            TimeoutError,
            asyncio.IncompleteReadError,
            asyncio.LimitOverrunError,
            ValueError,
        ):
            writer.close()
            return
        except Exception as error:  # noqa: BLE001
            log.warning("internal_server_error", error=type(error).__name__)
            status, ctype, body = 503, "text/plain", "unavailable\n"
        data = body.encode()
        writer.write(
            f"HTTP/1.1 {status} {_REASONS.get(status, 'Error')}\r\n"
            f"Content-Type: {ctype}; charset=utf-8\r\n"
            f"Content-Length: {len(data)}\r\nCache-Control: no-store\r\n"
            "Connection: close\r\n\r\n".encode()
            + data
        )
        with contextlib.suppress(Exception):
            await writer.drain()
        writer.close()


async def metrics_handler() -> tuple[int, str, str]:
    from packly.core.metrics import REGISTRY

    return 200, "text/plain; version=0.0.4", REGISTRY.render()
