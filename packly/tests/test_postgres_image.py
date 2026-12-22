"""The PostgreSQL image (deploy/demo/postgres): the packaged server without XML
and JIT, whose libraries have findings that Debian has no fix for.

Opt-in (``docker`` marker, ``PACKLY_RUN_DOCKER_TESTS=1``); the image is named
by ``PACKLY_POSTGRES_IMAGE`` (default ``packly-postgres:ci``). The server runs
with the hardening of deploy/selfhosted/compose.datastores.yml.
"""

import os
import time

import pytest

from tests.docker_helpers import docker, must, remove_container, unique

pytestmark = pytest.mark.docker

IMAGE = os.environ.get("PACKLY_POSTGRES_IMAGE", "packly-postgres:ci")
AFFECTED = "_Zn[wa]mSt11align_val_t"  # CVE-2026-95619: the aligned operator new


@pytest.fixture(scope="module")
def server():
    name = unique("postgres")
    try:
        must(
            *("run", "-d", "--name", name, "--network", "none", "--user", "999:999"),
            *("--read-only", "--cap-drop", "ALL"),
            *("--security-opt", "no-new-privileges", "--tmpfs", "/tmp"),
            *("--tmpfs", "/var/run/postgresql:uid=999,gid=999,mode=0775"),
            *("--tmpfs", "/var/lib/postgresql/data:uid=999,gid=999,mode=0700"),
            *(
                "-e",
                "POSTGRES_PASSWORD=x",
                "-e",
                "POSTGRES_INITDB_ARGS=--data-checksums",
            ),
            IMAGE,
        )
        deadline = time.monotonic() + 60
        # -h: the temporary server of the first start listens on no address.
        while docker("exec", name, "pg_isready", "-h", "127.0.0.1").code != 0:
            assert time.monotonic() < deadline, docker("logs", name).err
            time.sleep(0.5)
        yield name
    finally:
        remove_container(name)


def psql(server: str, sql: str):
    # No -h: through the default socket, as the health check and the runbook do.
    return docker("exec", server, "psql", "-U", "postgres", "-XtAc", sql)


def test_the_socket_is_where_the_packaged_clients_look(server):
    assert psql(server, "show unix_socket_directories").out == "/var/run/postgresql\n"
    socket = "/var/run/postgresql/.s.PGSQL.5432"
    assert docker("exec", server, "test", "-S", socket).code == 0


def test_the_server_is_the_packaged_version(server):
    client = must("exec", server, "psql", "--version").split(" ", 2)[2]
    assert must("exec", server, "postgres", "--version").split(" ", 2)[2] == client
    assert "Debian" in client


def test_what_packly_uses_works(server):
    for extension in ("vector", "pgcrypto"):
        assert psql(server, f"create extension {extension}").code == 0, extension
    assert psql(server, "select '[1,2]'::vector <-> '[1,3]'").out == "1\n"
    assert psql(server, "select length(gen_random_uuid()::text)").out == "36\n"
    icu = "select 'a' < 'B' collate \"en-x-icu\""
    assert psql(server, icu).out == "t\n"


@pytest.mark.parametrize(
    "sql",
    [
        "select '<a/>'::xml",
        "select xmlparse(document '<a/>')",
        "select xpath('/a', '<a/>')",
        "select query_to_xml('select 1', true, true, '')::text::xml",
    ],
)
def test_no_sql_reaches_an_xml_parser(server, sql):
    result = psql(server, sql)
    assert result.code != 0 and "unsupported XML feature" in result.err


def test_jit_is_not_available_even_when_asked_for(server):
    result = psql(
        server,
        "set jit = on; set jit_above_cost = 0;"
        " select sum(i) from generate_series(1, 1000) i; select pg_jit_available()",
    )
    assert result.code == 0 and result.out.split()[-2:] == ["500500", "f"]


def test_the_removed_libraries_are_gone_and_nothing_calls_the_affected_function(server):
    found = docker(
        *("exec", server, "find", "/", "-xdev", "-name", "libxml2*so*"),
        *("-o", "-xdev", "-name", "libxslt*so*", "-o", "-xdev", "-name", "libLLVM*"),
    )
    assert found.out == ""
    users = docker("exec", server, "grep", "-rlaE", AFFECTED, "/usr/lib", "/usr/bin")
    files = [f.rsplit("/", 1)[1] for f in users.out.split()]
    assert files and all(f.startswith("libstdc++.so.6") for f in files), files
