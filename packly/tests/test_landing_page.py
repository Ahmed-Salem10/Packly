"""The public landing page (deploy/landing/): static, and nothing else.

The container tests are opt-in (``docker`` marker, PACKLY_RUN_DOCKER_TESTS=1)
and use the web image of test_edge_caddy.py.
"""

import re
import time
from pathlib import Path

import pytest
import yaml  # type: ignore[import-untyped]

from tests.docker_helpers import docker, must, published_port, remove_container, unique
from tests.test_edge_caddy import HARDENING, SITE, WEB_IMAGE, WEB_TMPFS, request

LANDING = Path(__file__).resolve().parents[2] / "deploy" / "landing"
PAGE = (LANDING / "site" / "index.html").read_text(encoding="utf-8")


def test_the_page_has_no_form_script_or_way_into_the_application():
    assert not re.search(r"<(script|form|input|iframe|object)\b", PAGE, re.IGNORECASE)
    assert not re.search(r"\bon[a-z]+=|style=", PAGE)
    links = set(re.findall(r'(?:href|src)="([^"{]+)', PAGE))
    assert {i for i in links if not i.startswith(("/", "#"))} == {
        "https://wa.me/",
        "mailto:",
    }
    assert not {i for i in links if re.match(r"/(login|register|v1|o/)", i)}
    # Photos whose rights are unverified are never shown.
    assert "/images/landing" not in PAGE


def test_the_stack_is_the_web_container_alone_without_secrets():
    compose = yaml.safe_load(
        (LANDING / "compose.landing.yml").read_text(encoding="utf-8")
    )
    assert compose["name"] == "packly-landing"
    assert set(compose["services"]) == {"web"}
    web = compose["services"]["web"]
    assert web["read_only"] is True and web["cap_drop"] == ["ALL"]
    assert web["security_opt"] == ["no-new-privileges:true"]
    assert web["user"] == "10002:10002"
    assert set(web["environment"]) == {
        "PACKLY_SITE_ADDRESS",
        "PACKLY_TLS_ISSUER",
        "PACKLY_CONTACT_EMAIL",
        "PACKLY_CONTACT_WHATSAPP",
    }
    caddy = (LANDING / "Caddyfile").read_text(encoding="utf-8")
    assert "reverse_proxy" not in caddy and "PACKLY_API_UPSTREAM" not in caddy


def start(name: str, **contact: str) -> int:
    must(
        "create",
        "--name",
        name,
        *HARDENING,
        *WEB_TMPFS,
        *("-p", "127.0.0.1:0:8443"),
        *("-e", f"PACKLY_SITE_ADDRESS={SITE}", "-e", "PACKLY_TLS_ISSUER=internal"),
        *(
            arg
            for key, value in contact.items()
            for arg in ("-e", f"PACKLY_CONTACT_{key}={value}")
        ),
        *("-v", f"{LANDING.as_posix()}:/landing:ro"),
        WEB_IMAGE,
        "caddy",
        "run",
        "--config",
        "/landing/Caddyfile",
        "--adapter",
        "caddyfile",
    )
    must("start", name)
    port = published_port(name, 8443)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            if request(port, "GET", "/style.css")[0] == 200:
                return port
        except OSError:
            pass
        time.sleep(0.3)
    raise RuntimeError(docker("logs", name).err)


@pytest.fixture(scope="module")
def landing():
    name = unique("landing")
    try:
        yield start(name, EMAIL="hello@example.com", WHATSAPP="201000000000")
    finally:
        remove_container(name)


@pytest.mark.docker
def test_the_page_is_served_with_a_policy_that_allows_no_script_or_form(landing):
    status, headers, body = request(landing, "GET", "/")
    assert status == 200 and headers["content-type"].startswith("text/html")
    policy = headers["content-security-policy"]
    assert policy.startswith("default-src 'none'") and "script-src" not in policy
    assert "form-action 'none'" in policy and "unsafe" not in policy
    assert "set-cookie" not in headers and "server" not in headers
    text = body.decode()
    assert "https://wa.me/201000000000?text=" in text
    assert "mailto:hello@example.com?subject=" in text
    assert "{{" not in text and "PACKLY_" not in text


@pytest.mark.docker
def test_everything_the_page_refers_to_exists(landing):
    css = (LANDING / "site" / "style.css").read_text(encoding="utf-8")
    paths = set(re.findall(r'(?:href|src)="(/[^"]+)"', PAGE))
    paths |= set(re.findall(r"url\((/[^)]+)\)", css))
    assert len(paths) >= 7
    for path in paths:
        assert request(landing, "GET", path)[0] == 200, path


@pytest.mark.docker
@pytest.mark.parametrize(
    "path",
    [
        "/login", "/register", "/o/x", "/v1", "/v1/me", "/v1/auth/refresh", "/healthz",
        "/readyz", "/metrics", "/docs", "/openapi.json", "/assets/", "/index.html",
        "/srv/index.html", "/Caddyfile", "/compose.landing.yml", "/fonts/", "/site/",
        "/fonts/../../Caddyfile", "/fonts/%2e%2e/index.html", "//v1/me",
        "/images/landing/hero/packly-hero-packaging.webp",
    ],
)  # fmt: skip
def test_nothing_else_is_public(landing, path):
    assert request(landing, "GET", path)[0] == 404


@pytest.mark.docker
@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
@pytest.mark.parametrize("path", ["/", "/v1/auth/register"])
def test_nothing_can_be_sent(landing, method, path):
    assert request(landing, method, path)[0] == 405


@pytest.mark.docker
@pytest.mark.parametrize(
    ("contact", "status"),
    [
        ({"WHATSAPP": "201000000000"}, 200),
        ({"EMAIL": "a@example.com"}, 200),
        ({}, 500),  # a page nobody can answer is not published
        ({"WHATSAPP": "+20 100"}, 500),
        ({"WHATSAPP": '1"><script>'}, 500),
        ({"EMAIL": 'a@example.com" onclick="x'}, 500),
    ],
)
def test_a_missing_or_malformed_contact_is_not_published(contact, status):
    name = unique("landing-contact")
    try:
        assert request(start(name, **contact), "GET", "/")[0] == status
    finally:
        remove_container(name)
