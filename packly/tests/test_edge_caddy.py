"""Phase 7.1B: the production edge (Caddy) in front of the real API image.

Edge tests EB-1..EB-12 (blueprint 7.1B). Opt-in (``docker`` marker,
``PACKLY_RUN_DOCKER_TESTS=1``). Uses the images named by ``PACKLY_WEB_IMAGE``
(default ``packly-web:ci``) and ``PACKLY_IMAGE`` (default ``packly:ci``);
CI builds both in the same job.

Topology, on a throwaway Docker network (``packly-t28-edge-*``, removed at
teardown): the web container (``tls internal``, never a public CA), the API
container (development settings; startup never connects to a datastore, and
the routes exercised here need none), and an echo upstream behind a second
web container for the header tests. Only the web containers publish ports,
on 127.0.0.1 with random host ports.

Requests are written on raw TLS sockets so paths reach Caddy exactly as sent
(no client-side normalization of ``..``, ``%2e`` or ``//``).
"""

import json
import os
import re
import socket
import ssl
import time
from dataclasses import dataclass

import pytest

from tests.docker_helpers import docker, must, published_port, remove_container, unique

pytestmark = pytest.mark.docker

WEB_IMAGE = os.environ.get("PACKLY_WEB_IMAGE", "packly-web:ci")
API_IMAGE = os.environ.get("PACKLY_IMAGE", "packly:ci")
SITE = "packly.localhost"
HARDENING = ["--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges"]
WEB_TMPFS = [
    "--tmpfs",
    "/data:uid=10002,gid=10002,mode=0700",
    "--tmpfs",
    "/config:uid=10002,gid=10002,mode=0700",
]

ECHO = (
    "import http.server, json\n"
    "class H(http.server.BaseHTTPRequestHandler):\n"
    "    def do_GET(self):\n"
    "        body = json.dumps({'path': self.path, 'peer': self.client_address[0],"
    " 'headers': {k.lower(): v for k, v in self.headers.items()}}).encode()\n"
    "        self.send_response(200)\n"
    "        self.send_header('Content-Type', 'application/json')\n"
    "        self.send_header('Content-Length', str(len(body)))\n"
    "        self.end_headers()\n"
    "        self.wfile.write(body)\n"
    "    def log_message(self, *a):\n"
    "        pass\n"
    "http.server.HTTPServer(('0.0.0.0', 9000), H).serve_forever()\n"
)


@dataclass
class Edge:
    network: str
    web: str
    api: str
    echo_web: str
    https: int
    http: int
    echo_https: int


def _ip(container: str, network: str) -> str:
    out = must(
        "inspect",
        "-f",
        '{{(index .NetworkSettings.Networks "' + network + '").IPAddress}}',
        container,
    )
    return out.strip()


def _web(name: str, network: str, upstream: str) -> None:
    must(
        "run",
        "-d",
        "--name",
        name,
        "--network",
        network,
        *HARDENING,
        *WEB_TMPFS,
        "-e",
        f"PACKLY_SITE_ADDRESS={SITE}",
        "-e",
        "PACKLY_TLS_ISSUER=internal",
        "-e",
        "PACKLY_EDGE_WWW=on",
        "-e",
        f"PACKLY_API_UPSTREAM={upstream}",
        "-p",
        "127.0.0.1:0:8443",
        "-p",
        "127.0.0.1:0:8080",
        WEB_IMAGE,
    )


def _wait_https(port: int) -> None:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            status, _, _ = request(port, "GET", "/healthz")
            if status == 200:  # the upstream answers through the edge
                return
        except OSError:
            pass
        time.sleep(0.5)
    raise RuntimeError("the edge or its upstream did not become ready")


@pytest.fixture(scope="module")
def edge():
    network = unique("edge-net")
    web, api = unique("edge-web"), unique("edge-api")
    echo, echo_web = unique("edge-echo"), unique("edge-echoweb")
    must("network", "create", network)
    try:
        _web(web, network, f"{api}:8000")
        caddy_ip = _ip(web, network)
        must(
            "run",
            "-d",
            "--name",
            api,
            "--network",
            network,
            *HARDENING,
            # The image's HEALTHCHECK polls /healthz every 30 s; that request
            # would land in the access log EB-1/EB-2 read and race their
            # "nothing new reached the API" counts. Only edge traffic here.
            "--no-healthcheck",
            "--tmpfs",
            "/tmp",
            "-e",
            "APP_ENV=development",
            "-e",
            "DATABASE_URL=postgresql+asyncpg://edge:edge@127.0.0.1:1/edge_dev",
            "-e",
            "REDIS_URL=redis://127.0.0.1:1/0",
            "-e",
            "JWT_SECRET_KEY=edge-test-jwt-not-a-secret-0123456789",
            "-e",
            "OTP_SECRET_KEY=edge-test-otp-not-a-secret-0123456789",
            "-e",
            f"AUTH_ALLOWED_ORIGINS=https://{SITE}",
            "-e",
            "AUTH_COOKIE_SECURE=true",
            "-e",
            f"FORWARDED_ALLOW_IPS={caddy_ip}",
            "-e",
            "STORAGE_ROOT=/tmp/files",
            API_IMAGE,
        )
        must(
            "run",
            "-d",
            "--name",
            echo,
            "--network",
            network,
            *HARDENING,
            "--entrypoint",
            "python",
            API_IMAGE,
            "-c",
            ECHO,
        )
        _web(echo_web, network, f"{echo}:9000")
        result = Edge(
            network,
            web,
            api,
            echo_web,
            published_port(web, 8443),
            published_port(web, 8080),
            published_port(echo_web, 8443),
        )
        _wait_https(result.https)
        _wait_https(result.echo_https)
        yield result
    finally:
        for name in (web, api, echo, echo_web):
            remove_container(name)
        docker("network", "rm", network, timeout=60)


def request(
    port: int,
    method: str,
    path: str,
    *,
    host: str = SITE,
    sni: str | None = SITE,
    headers: dict[str, str] | None = None,
    body: bytes = b"",
    tls: bool = True,
    declared_length: int | None = None,
) -> tuple[int, dict[str, str], bytes]:
    """One HTTP/1.1 request written byte for byte; the path is never touched."""
    raw = socket.create_connection(("127.0.0.1", port), timeout=10)
    sock: socket.socket = raw
    if tls:
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE  # Caddy's internal CA
        context.set_alpn_protocols(["http/1.1"])
        sock = context.wrap_socket(raw, server_hostname=sni)
    try:
        lines = [f"{method} {path} HTTP/1.1", f"Host: {host}", "Connection: close"]
        for name, value in (headers or {}).items():
            lines.append(f"{name}: {value}")
        if declared_length is not None:
            # Announce a large body but send only ``body``: the server may
            # answer (413) before the rest would arrive.
            lines.append(f"Content-Length: {declared_length}")
        elif body or method in ("POST", "PUT"):
            lines.append(f"Content-Length: {len(body)}")
        sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode() + body)
        data = b""
        while chunk := sock.recv(65536):
            data += chunk
    finally:
        sock.close()
    head, _, payload = data.partition(b"\r\n\r\n")
    status_line, *header_lines = head.decode("latin-1").split("\r\n")
    parsed: dict[str, str] = {}
    for line in header_lines:
        name, _, value = line.partition(":")
        parsed[name.strip().lower()] = value.strip()
    if parsed.get("transfer-encoding") == "chunked":
        payload = _dechunk(payload)
    return int(status_line.split()[1]), parsed, payload


def _dechunk(data: bytes) -> bytes:
    out = b""
    while data:
        size_line, _, rest = data.partition(b"\r\n")
        size = int(size_line.split(b";")[0], 16)
        if size == 0:
            break
        out += rest[:size]
        data = rest[size + 2 :]
    return out


def _api_paths(edge: Edge) -> list[str]:
    """Paths the API logged (its JSON access log), to prove what reached it."""
    logs = docker("logs", edge.api).out + docker("logs", edge.api).err
    paths = []
    for line in logs.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if entry.get("event") == "request":
            paths.append(entry.get("path", ""))
    return paths


# ─────────────────────────────── EB-1 ───────────────────────────────
@pytest.mark.parametrize("path", ["/v1", "/v1/", "/v1/no-such-route", "/V1/Users/Me"])
def test_eb1_v1_paths_reach_the_api_and_get_its_json_404(edge, path):
    status, headers, body = request(edge.https, "GET", path)
    assert status == 404
    assert headers["content-type"].startswith("application/json")
    assert json.loads(body)["code"] == "not_found"


def test_eb1_healthz_is_public_and_proxied(edge):
    status, _headers, body = request(edge.https, "GET", "/healthz")
    assert status == 200 and json.loads(body) == {"status": "ok"}


# ─────────────────────────────── EB-2 ───────────────────────────────
BLOCKED_VARIANTS = [
    "/readyz",
    "/readyz/",
    "/READYZ",
    "/ReadyZ/x",
    "//readyz",
    "/./readyz",
    "/v1/../readyz",
    "/v1/%2e%2e/readyz",
    "/v1/%2E%2E/readyz",
    "/healthz/../readyz",
    "/metrics",
    "/metrics/",
    "/docs",
    "/docs/oauth2-redirect",
    "/redoc",
    "/openapi.json",
    "/OPENAPI.JSON",
    "/v1/../openapi.json",
    "/%72eadyz",
]


@pytest.mark.parametrize("path", BLOCKED_VARIANTS)
def test_eb2_internal_endpoints_never_reach_the_api(edge, path):
    before = len(_api_paths(edge))
    status, headers, body = request(edge.https, "GET", path)
    assert status == 404
    assert not headers.get("content-type", "").startswith("application/json")
    assert b"checks" not in body and b"openapi" not in body
    assert len(_api_paths(edge)) == before  # answered by Caddy, not proxied


@pytest.mark.parametrize("path", ["/v1/x/..%2freadyz", "/v1/%2f%2e%2e%2freadyz"])
def test_eb2_encoded_slashes_reach_the_api_only_as_unknown_v1_routes(edge, path):
    status, headers, body = request(edge.https, "GET", path)
    assert status == 404
    if headers.get("content-type", "").startswith("application/json"):
        assert json.loads(body)["code"] == "not_found"  # never readiness data
    assert b"checks" not in body


# ─────────────────────────────── EB-3 ───────────────────────────────
def test_eb3_http_redirects_to_https_without_the_internal_port(edge):
    status, headers, _ = request(edge.http, "GET", "/orders?x=1", tls=False)
    assert status == 308
    assert headers["location"] == f"https://{SITE}/orders?x=1"


def test_eb3_http_never_redirects_to_a_foreign_host(edge):
    status, headers, _ = request(edge.http, "GET", "/", host="evil.example", tls=False)
    assert "location" not in headers or SITE in headers["location"]
    assert status != 308 or headers["location"].startswith(f"https://{SITE}")


# ─────────────────────────────── EB-4 ───────────────────────────────
def test_eb3_www_redirects_to_the_site_and_keeps_the_address(edge):
    www = f"www.{SITE}"
    for port, tls in ((edge.http, False), (edge.https, True)):
        status, headers, _ = request(
            port, "GET", "/login?next=%2Fx", host=www, sni=www, tls=tls
        )
        assert status == 308
        assert headers["location"] == f"https://{SITE}/login?next=%2Fx"
        assert "server" not in headers


def test_eb4_a_missing_asset_is_404_not_the_app_shell(edge):
    status, _headers, body = request(edge.https, "GET", "/assets/missing-0000.js")
    assert status == 404
    assert b"<html" not in body.lower()


def test_eb4_built_assets_are_served_with_long_caching(edge):
    _, _, shell = request(edge.https, "GET", "/")
    marker = b'src="/assets/'
    start = shell.index(marker) + len(b'src="')
    asset = shell[start : shell.index(b'"', start)].decode()
    status, headers, _ = request(edge.https, "GET", asset)
    assert status == 200
    assert "immutable" in headers["cache-control"]
    assert headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("coding", ["br", "gzip"])
def test_eb4_built_assets_are_sent_compressed_but_the_page_is_not(edge, coding):
    accept = {"Accept-Encoding": coding}
    _, page_headers, shell = request(edge.https, "GET", "/", headers=accept)
    assert "content-encoding" not in page_headers
    asset = re.search(rb'src="(/assets/[^"]+\.js)"', shell)
    assert asset is not None
    name = asset.group(1).decode()
    _, plain_headers, plain = request(edge.https, "GET", name)
    assert "content-encoding" not in plain_headers
    status, headers, small = request(edge.https, "GET", name, headers=accept)
    assert status == 200
    assert headers["content-encoding"] == coding
    assert headers["content-type"] == plain_headers["content-type"]
    assert "immutable" in headers["cache-control"]
    assert len(small) < len(plain) / 2


# ─────────────────────────────── EB-5 ───────────────────────────────
@pytest.mark.parametrize("path", ["/", "/organizations/x/orders", "/login"])
def test_eb5_app_routes_serve_the_shell_with_security_headers(edge, path):
    status, headers, body = request(edge.https, "GET", path)
    assert status == 200 and b'<div id="root">' in body
    csp = headers["content-security-policy"]
    assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert "unsafe-inline" not in csp and "unsafe-eval" not in csp
    assert headers["cache-control"] == "no-cache"
    assert headers["strict-transport-security"].startswith("max-age=")
    assert "preload" not in headers["strict-transport-security"]
    assert headers["x-frame-options"] == "DENY"


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE", "PATCH"])
def test_eb5_other_methods_on_app_routes_are_405(edge, method):
    status, headers, _ = request(edge.https, method, "/")
    assert status == 405 and headers["allow"] == "GET, HEAD"


def test_eb5_head_is_allowed(edge):
    status, _, body = request(edge.https, "HEAD", "/")
    assert status == 200 and body == b""


# ─────────────────────────────── EB-6 ───────────────────────────────
def test_eb6_host_must_match_sni(edge):
    status, _, _ = request(edge.https, "GET", "/", host="evil.example")
    assert status == 421


def test_eb6_unknown_sni_gets_no_certificate(edge):
    with pytest.raises(ssl.SSLError):
        request(edge.https, "GET", "/", host="evil.example", sni="evil.example")


# ─────────────────────────────── EB-7 / EB-8 ───────────────────────────────
def test_eb7_spoofed_forwarding_headers_are_replaced(edge):
    status, _, body = request(
        edge.echo_https,
        "GET",
        "/v1/echo",
        headers={
            "X-Forwarded-For": "203.0.113.7",
            "X-Real-IP": "203.0.113.7",
            "X-Forwarded-Host": "evil.example",
            "X-Forwarded-Proto": "http",
        },
    )
    assert status == 200
    seen = json.loads(body)["headers"]
    assert "203.0.113.7" not in seen.get("x-forwarded-for", "")
    assert seen.get("x-forwarded-proto") == "https"
    assert seen.get("x-forwarded-host", SITE) == SITE


def test_eb8_host_origin_and_path_reach_the_api_unchanged(edge):
    status, _, body = request(
        edge.echo_https,
        "GET",
        "/v1/auth/x%20y?q=1",
        headers={"Origin": f"https://{SITE}"},
    )
    assert status == 200
    seen = json.loads(body)
    assert seen["headers"]["host"] == SITE
    assert seen["headers"]["origin"] == f"https://{SITE}"
    assert seen["path"] == "/v1/auth/x%20y?q=1"


# ─────────────────────────────── EB-9 ───────────────────────────────
def test_eb9_no_server_banner_and_no_http3_advertisement(edge):
    for path in ("/", "/healthz", "/v1/none", "/readyz"):
        _, headers, _ = request(edge.https, "GET", path)
        assert "server" not in headers, path
        assert "alt-svc" not in headers, path


def test_eb9_api_responses_keep_their_own_headers(edge):
    _, headers, _ = request(edge.https, "GET", "/v1/none")
    # The static CSP is never added to API responses (downloads set their own).
    assert "content-security-policy" not in headers or "sandbox" in headers.get(
        "content-security-policy", ""
    )


# ─────────────────────────────── EB-10 ───────────────────────────────
def test_eb10_the_web_process_has_no_capabilities_and_is_not_root(edge):
    status = must("exec", edge.web, "cat", "/proc/1/status")
    fields = dict(line.split(":\t", 1) for line in status.splitlines() if ":\t" in line)
    for name in ("CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb"):
        assert int(fields[name].strip(), 16) == 0, name
    assert fields["Uid"].split()[0] == "10002"
    assert fields["NoNewPrivs"].strip() == "1"


def test_eb10_the_root_file_system_is_read_only(edge):
    result = docker("exec", edge.web, "sh", "-c", "touch /etc/caddy/x")
    assert result.code != 0


def test_eb10_the_admin_api_is_off(edge):
    # Nothing listens on 2019 inside the container.
    result = docker(
        "exec", edge.web, "sh", "-c", "wget -q -T 2 -O- http://127.0.0.1:2019/config/"
    )
    assert result.code != 0


def test_eb10_the_image_ships_no_curl_and_no_file_capability(edge):
    assert docker("exec", edge.web, "sh", "-c", "command -v curl").code != 0
    assert docker("exec", edge.web, "sh", "-c", "command -v setcap").code != 0


def test_eb10_caddy_is_the_patched_build(edge):
    """Caddy 2.11.9 rebuilt with Go 1.27.5 and fixed modules (Phase 7.1D-1)."""
    version = docker("exec", edge.web, "caddy", "version")
    assert version.code == 0
    assert version.out.strip().startswith("v2.11.9 h1:bhZtcRKQ")
    info = docker("exec", edge.web, "caddy", "build-info")
    assert info.code == 0
    assert re.search(r"^go\s+go1\.27\.5$", info.out, re.MULTILINE), info.out[:200]
    assert re.search(r"golang\.org/x/net\s+v0\.65\.0", info.out)
    # No release of go-jose/v3 fixes GHSA-mgcc-cww5-fp2q.
    assert "go-jose/go-jose/v3" not in info.out
    assert re.search(r"github\.com/klauspost/compress\s+v1\.20\.2", info.out)


# ─────────────────────────────── EB-11 ───────────────────────────────
def test_eb11_only_the_web_container_publishes_ports(edge):
    web_ports = must("port", edge.web).strip().splitlines()
    assert sorted(p.split(" -> ")[0] for p in web_ports) == ["8080/tcp", "8443/tcp"]
    assert must("port", edge.api).strip() == ""


# ─────────────────────────────── EB-12 ───────────────────────────────
def test_eb12_oversized_bodies_are_refused_at_the_edge(edge):
    before = len(_api_paths(edge))
    status, _, _ = request(
        edge.https,
        "POST",
        "/v1/organizations/x/files",
        headers={"Content-Type": "application/octet-stream"},
        body=b"\0" * 65536,
        declared_length=12 * 1024 * 1024,
    )
    assert status == 413
    assert len(_api_paths(edge)) == before
