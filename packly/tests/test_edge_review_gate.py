"""The review deployment: invited reviewers only (deploy/caddy/access/).

Opt-in (``docker`` marker, ``PACKLY_RUN_DOCKER_TESTS=1``), with the images of
test_edge_caddy.py. The upstream is that module's echo server, so a request
that passes the gate comes back with the headers the API would have received.
"""

import base64
import json
import re
import time

import pytest

from tests.docker_helpers import docker, must, published_port, remove_container, unique
from tests.test_edge_caddy import (
    API_IMAGE,
    ECHO,
    HARDENING,
    SITE,
    WEB_IMAGE,
    WEB_TMPFS,
    request,
)

pytestmark = pytest.mark.docker

COOKIE = "c0" * 32
NAME = "__Host-packly_review"
PASSWORD = "a-reviewer-password"
OPEN = {"Cookie": f"{NAME}={COOKIE}"}


def basic(user: str, password: str) -> dict[str, str]:
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


def run_web(name: str, network: str, upstream: str, *extra: str) -> None:
    must(
        *("run", "-d", "--name", name, "--network", network),
        *HARDENING,
        *WEB_TMPFS,
        *("-e", f"PACKLY_SITE_ADDRESS={SITE}", "-e", "PACKLY_TLS_ISSUER=internal"),
        *("-e", f"PACKLY_API_UPSTREAM={upstream}", "-p", "127.0.0.1:0:8443"),
        *extra,
        WEB_IMAGE,
    )


@pytest.fixture(scope="module")
def gate():
    network, web, echo = unique("gate-net"), unique("gate-web"), unique("gate-echo")
    volume = unique("gate-accounts")
    must("network", "create", network)
    try:
        hashed = must(
            *("run", "--rm", "--entrypoint", "caddy", WEB_IMAGE, "hash-password"),
            *("--plaintext", PASSWORD, "--bcrypt-cost", "4"),
        ).strip()
        must("volume", "create", volume)
        must(
            *("run", "--rm", "--user", "0", "-v", f"{volume}:/v", "--entrypoint"),
            *("sh", WEB_IMAGE, "-c", 'printf "%s\\n" "$1" > /v/accounts', "sh"),
            f"manager {hashed}",
        )
        must(
            *("run", "-d", "--name", echo, "--network", network, *HARDENING),
            *("--entrypoint", "python", API_IMAGE, "-c", ECHO),
        )
        run_web(
            web,
            network,
            f"{echo}:9000",
            *("-v", f"{volume}:/run/packly-review:ro"),
            *("-e", "PACKLY_EDGE_ACCESS=review"),
            *("-e", f"PACKLY_REVIEW_COOKIE={COOKIE}"),
        )
        port = published_port(web, 8443)
        deadline = time.monotonic() + 30
        while True:
            try:
                if request(port, "GET", "/healthz", headers=OPEN)[0] == 200:
                    break
            except OSError:
                pass
            assert time.monotonic() < deadline, docker("logs", web).err
            time.sleep(0.5)
        yield port
    finally:
        for container in (web, echo):
            remove_container(container)
        docker("volume", "rm", "-f", volume)
        docker("network", "rm", network, timeout=60)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/"),
        ("GET", "/index.html"),
        ("GET", "/favicon.svg"),
        ("GET", "/assets/x.js"),
        ("GET", "/healthz"),
        ("GET", "/readyz"),
        ("GET", "/v1/me"),
        ("POST", "/v1/auth/refresh"),
        ("DELETE", "/v1/me"),
        # Near the one open path, but not it.
        ("GET", "/v1/webhooks/resend"),
        ("POST", "/v1/webhooks/resend/x"),
        ("POST", "/v1/webhooks/resend/../../auth/refresh"),
        ("POST", "/v1/webhooks/resend%2f..%2f..%2fauth/refresh"),
        ("POST", "/v1/webhooks"),
    ],
)
@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Cookie": f"{NAME}="},
        {"Cookie": f"{NAME}={COOKIE[:-1]}"},
        {"Cookie": f"{NAME}={COOKIE}0"},
        {"Cookie": f"x{NAME}={COOKIE}"},
        {"Cookie": f"other={COOKIE}"},
        {"Authorization": "Bearer x"},
        basic("manager", "wrong"),
        basic("nobody", PASSWORD),
        basic("manager", ""),
    ],
    ids=lambda h: next(iter(h), "nothing"),
)
def test_a_stranger_gets_nothing_and_never_the_cookie(gate, method, path, headers):
    status, answer, body = request(gate, method, path, headers=headers)
    assert status == 401
    assert "set-cookie" not in answer
    assert ("www-authenticate" in answer) == (method == "GET")
    assert COOKIE.encode() not in body and b"<html" not in body


def test_a_reviewer_gets_the_cookie_and_returns_to_the_same_page(gate):
    path = "/invitations/abc?from=mail"
    status, answer, _ = request(gate, "GET", path, headers=basic("manager", PASSWORD))
    assert (status, answer["location"]) == (303, f"https://{SITE}{path}")
    assert answer["cache-control"] == "no-store"
    cookie, *flags = answer["set-cookie"].split("; ")
    assert cookie == f"{NAME}={COOKIE}"
    assert set(flags) >= {"Path=/", "Secure", "HttpOnly", "SameSite=Lax"}
    # A path that looks like another site stays on this one.
    status, answer, _ = request(
        gate, "GET", "//evil.example/x", headers=basic("manager", PASSWORD)
    )
    assert (status, answer["location"]) == (303, f"https://{SITE}//evil.example/x")


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE", "OPTIONS"])
def test_only_opening_a_page_signs_in_even_with_the_right_password(gate, method):
    status, answer, body = request(
        gate, method, "/v1/auth/refresh", headers=basic("manager", PASSWORD)
    )
    assert (status, body) == (401, b"")
    assert not {"set-cookie", "location", "www-authenticate"} & set(answer)


def test_with_the_cookie_the_site_works_as_usual(gate):
    status, answer, body = request(gate, "GET", "/", headers=OPEN)
    assert status == 200 and b"<html" in body
    assert "content-security-policy" in answer
    assert answer["x-robots-tag"] == "noindex, nofollow"
    assert request(gate, "GET", "/readyz", headers=OPEN)[0] == 404
    several = {"Cookie": f"a=1; {NAME}={COOKIE}; b=2"}
    assert request(gate, "GET", "/v1/me", headers=several)[0] == 200


def test_the_api_gets_its_own_token_but_never_the_reviewers_password(gate):
    def received(headers):
        return json.loads(request(gate, "GET", "/v1/me", headers=OPEN | headers)[2])[
            "headers"
        ]

    assert received({"Authorization": "Bearer t"})["authorization"] == "Bearer t"
    assert "authorization" not in received(basic("manager", PASSWORD))


def test_the_email_webhook_reaches_the_api_without_a_cookie(gate):
    # The echo upstream implements only GET: 501 is its answer, not Caddy's.
    assert request(gate, "POST", "/v1/webhooks/resend", body=b"{}")[0] == 501


@pytest.mark.parametrize(
    "extra",
    [
        ["-e", "PACKLY_EDGE_ACCESS=review", "-e", f"PACKLY_REVIEW_COOKIE={COOKIE}"],
        ["-e", "PACKLY_EDGE_ACCESS=reveiw"],
    ],
    ids=["no accounts file", "misspelled mode"],
)
def test_caddy_does_not_start_with_an_incomplete_gate(extra):
    name = unique("gate-bad")
    try:
        run_web(name, "bridge", "127.0.0.1:1", *extra)
        code = docker("wait", name, timeout=30).out.strip()
        assert code not in ("", "0"), docker("logs", name).err
    finally:
        remove_container(name)


def test_the_image_has_exactly_the_two_modes():
    listed = must("run", "--rm", "--entrypoint", "ls", WEB_IMAGE, "/etc/caddy/access")
    assert re.findall(r"\S+", listed) == ["open.caddy", "review.caddy"]
