"""Phase 7.1B: static checks of the production deployment files.

The compose file, the Caddyfile and the web image's Dockerfile are reviewed
artifacts: these tests pin the security properties so a later edit cannot
weaken them silently. Runtime behaviour is proven by test_edge_caddy.py
(docker, opt-in).
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml  # type: ignore[import-untyped]

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "deploy" / "compose.prod.yml"
CADDYFILE = ROOT / "deploy" / "caddy" / "Caddyfile"
WEB_DOCKERFILE = ROOT / "frontend" / "Dockerfile"
ENV_EXAMPLE = ROOT / "deploy" / ".env.prod.example"
DIGEST = re.compile(r"@sha256:[0-9a-f]{64}$")


def _code(path: Path) -> str:
    """The file without comment lines or trailing comments (configuration only)."""
    lines = []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = re.sub(r"(^|\s)#.*$", "", line)
        if stripped.strip():
            lines.append(stripped)
    return "\n".join(lines) + "\n"


@pytest.fixture(scope="module")
def compose() -> dict:
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))


def _services(compose: dict) -> dict[str, dict]:
    return compose["services"]


# ───────────────────────── compose ─────────────────────────
def test_only_web_publishes_ports_and_only_80_and_443(compose):
    for name, service in _services(compose).items():
        if name == "web":
            assert service["ports"] == ["80:8080", "443:8443"]
        else:
            assert "ports" not in service, name
            assert "expose" not in service, name


def test_every_service_is_hardened(compose):
    for name, service in _services(compose).items():
        assert service["cap_drop"] == ["ALL"], name
        assert "no-new-privileges:true" in service["security_opt"], name
        assert "privileged" not in service, name
        assert service.get("network_mode") != "host", name
        if name == "clamav":
            # Documented exception (see the comment in compose.prod.yml).
            assert set(service["cap_add"]) <= {
                "CHOWN",
                "SETGID",
                "SETUID",
                "DAC_OVERRIDE",
            }
            continue
        assert service["read_only"] is True, name
        assert "cap_add" not in service, name
        uid = str(service["user"]).split(":")[0]
        assert uid.isdigit() and int(uid) >= 10000, name


def test_images_are_digests_or_required_digest_variables(compose):
    for name, service in _services(compose).items():
        image = service["image"]
        if image.startswith("${"):
            assert re.fullmatch(
                r"\$\{PACKLY_(WEB|API|CLAMAV)_IMAGE(:\?[^}]*)?\}", image
            ), name
        else:
            assert DIGEST.search(image), (name, image)


def test_the_api_trusts_only_the_web_containers_fixed_address(compose):
    services = _services(compose)
    web_ip = services["web"]["networks"]["edge"]["ipv4_address"]
    env = services["api"]["environment"]
    assert env["FORWARDED_ALLOW_IPS"] == web_ip
    assert "*" not in env["FORWARDED_ALLOW_IPS"]
    assert services["web"]["environment"]["PACKLY_API_UPSTREAM"] == "api:8000"


def test_no_secret_values_are_written_in_the_compose_file():
    text = COMPOSE.read_text(encoding="utf-8")
    for name in (
        "DATABASE_URL",
        "REDIS_URL",
        "JWT_SECRET_KEY",
        "OTP_SECRET_KEY",
        "RESEND_API_KEY",
        "RESEND_WEBHOOK_SECRET",
    ):
        assert re.search(rf"{name}: \$\{{{name}:\?", text), name
    assert "whsec_" not in text and "re_" + "live" not in text


def test_factory_suggestions_are_never_enabled_by_deployment_files():
    for path in (COMPOSE, ENV_EXAMPLE, CADDYFILE):
        assert "FACTORY_SUGGESTIONS" not in _code(path), path


def test_production_environment_is_complete_and_safe(compose):
    env = _services(compose)["api"]["environment"]
    assert env["APP_ENV"] == "production"
    assert env["EMAIL_PROVIDER"] == "resend"
    assert env["AUTH_COOKIE_SECURE"] == "true"
    assert env["SCANNER_BACKEND"] == "clamd"
    assert env["AUTH_ALLOWED_ORIGINS"].startswith("https://")
    worker = _services(compose)["worker"]
    assert worker["command"] == ["python", "-m", "packly.worker"]
    # API and worker share one email configuration (Phase 7.2).
    for key in (
        "EMAIL_PROVIDER",
        "RESEND_API_KEY",
        "EMAIL_FROM",
        "RESEND_WEBHOOK_SECRET",
    ):
        assert worker["environment"][key] == env[key], key


def test_env_example_holds_names_only():
    for line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        name, _, value = line.partition("=")
        assert re.fullmatch(r"[A-Z][A-Z0-9_]*", name), line
        assert value in ("", "300"), line  # only the HSTS ramp has a default


# ───────────────────────── Caddyfile ─────────────────────────
@pytest.fixture(scope="module")
def caddyfile() -> str:
    return _code(CADDYFILE)


def test_caddy_global_hardening(caddyfile):
    for option in (
        "admin off",
        "persist_config off",
        "skip_install_trust",
        "protocols h1 h2",
        "strict_sni_host on",
        "auto_https disable_redirects",
        "http_port {$PACKLY_HTTP_PORT:8080}",
        "https_port {$PACKLY_HTTPS_PORT:8443}",
    ):
        assert option in caddyfile, option


def test_internal_endpoints_are_blocked_before_the_api_route(caddyfile):
    blocked = re.search(r"@blocked path (.+)", caddyfile)
    assert blocked is not None
    paths = blocked.group(1).split()
    for endpoint in ("/readyz", "/metrics", "/docs", "/redoc", "/openapi.json"):
        assert endpoint in paths and f"{endpoint}/*" in paths, endpoint
    assert caddyfile.index("handle @blocked") < caddyfile.index("handle @api")
    assert re.search(r"@api path /v1 /v1/\* /healthz\n", caddyfile)


def test_the_proxy_never_trusts_client_forwarding_headers(caddyfile):
    assert "trusted_proxies" not in caddyfile
    assert "header_up Host" not in caddyfile  # Host reaches the API unchanged


def test_static_security_headers(caddyfile):
    csp = re.search(r'Content-Security-Policy "([^"]+)"', caddyfile)
    assert csp is not None
    policy = csp.group(1)
    for directive in (
        "default-src 'self'",
        "script-src 'self'",
        "object-src 'none'",
        "frame-ancestors 'none'",
        "base-uri 'self'",
    ):
        assert directive in policy, directive
    assert "unsafe-inline" not in policy and "unsafe-eval" not in policy
    assert "preload" not in caddyfile


INDEX_HTML = ROOT / "frontend" / "index.html"
NONCE = "{http.request.uuid}"


def test_style_nonce_is_per_response_and_matches_the_page(caddyfile):
    """The policy's style nonce and the page's nonce are the same per-request
    value: Caddy's request UUID, in the header and templated into index.html."""
    policy = re.search(r'Content-Security-Policy "([^"]+)"', caddyfile)
    assert policy is not None
    style = re.search(r"style-src ([^;]+)", policy.group(1))
    assert style is not None
    assert style.group(1).split() == ["'self'", f"'nonce-{NONCE}'"]
    page = INDEX_HTML.read_text(encoding="utf-8")
    meta = re.search(r'<meta name="packly-style-nonce" content="([^>]*)" />', page)
    assert meta is not None
    assert meta.group(1) == "{{placeholder `http.request.uuid`}}"


def test_templates_run_only_on_the_app_shell_and_only_for_html(caddyfile):
    """Only the SPA handle evaluates templates, and only HTML: assets, the
    favicon and API responses are never templated."""
    code = re.sub(r"(?m)^\s*#.*$", "", caddyfile)
    assert code.count("templates") == 1
    app = re.search(r"handle @app \{(.*?)\n\t\t\}", code, re.DOTALL)
    assert app is not None
    assert re.search(r"templates \{\s*mime text/html\s*\}", app.group(1))


def test_the_csp_test_hook_is_never_set_by_deployment_files():
    """PACKLY_CSP_EXTRA only exists for the production-build browser run."""
    for path in (COMPOSE, ENV_EXAMPLE):
        assert "PACKLY_CSP_EXTRA" not in path.read_text(encoding="utf-8"), path.name


# ───────────────────────── web image ─────────────────────────
def test_web_image_is_pinned_non_root_and_capability_free():
    text = WEB_DOCKERFILE.read_text(encoding="utf-8")
    froms = re.findall(r"^FROM (\S+)", text, re.MULTILINE)
    assert froms and all(DIGEST.search(image) for image in froms), froms
    assert "USER 10002:10002" in text
    # The patched binary replaces the base image's (which carries
    # cap_net_bind_service); the build fails if the binary has any capability.
    assert (
        "COPY --from=caddy-build --chown=root:root --chmod=0755 /caddy /usr/bin/caddy"
        in text
    )
    assert 'test -z "$(getcap /usr/bin/caddy)"' in text
    assert "npm ci --ignore-scripts" in text
    assert "EXPOSE 8080 8443" in text
    assert not re.search(
        r"^(ENV|ARG) .*(KEY|SECRET|TOKEN|PASSWORD)", text, re.MULTILINE
    )


# ─────────────── patched Go builds (Caddy, restic; Phase 7.1D-1) ───────────────
CADDY_GO_MOD = ROOT / "deploy" / "caddy" / "build" / "go.mod"
RESTIC_GO_MOD = ROOT / "packly" / "build" / "restic" / "go.mod"
API_DOCKERFILE = ROOT / "packly" / "Dockerfile"
GO_IMAGE = (
    "golang:1.27.5-bookworm@sha256:"
    "d4287285014a0f2664e06158c254c19ac707abbdc2120e66cf6a5b6b6d29ed8f"
)


def _requires(go_mod: Path) -> dict[str, str]:
    found = re.findall(
        r"^\s*(?:require\s+)?(\S+)\s+(v\S+)(?:\s*//.*)?$",
        go_mod.read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    return dict(found)


def _semver(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.lstrip("v").split("-")[0].split("."))


@pytest.mark.parametrize(
    ("go_mod", "minimums"),
    [
        (
            CADDY_GO_MOD,
            {
                "github.com/caddyserver/caddy/v2": "v2.11.9",
                "golang.org/x/net": "v0.64.0",  # GO-2026-7051, 6860, 6866
                "github.com/klauspost/compress": "v1.20.2",  # GO-2026-6865
            },
        ),
        (
            RESTIC_GO_MOD,
            {
                "golang.org/x/net": "v0.64.0",  # GO-2026-7051
                "github.com/pkg/sftp": "v1.13.13",  # GO-2026-7077
            },
        ),
    ],
)
def test_patched_go_builds_pin_the_fixed_modules(go_mod, minimums):
    requires = _requires(go_mod)
    for module, minimum in minimums.items():
        assert module in requires, (go_mod.name, module)
        assert _semver(requires[module]) >= _semver(minimum), (module, requires[module])
    go_sum = (go_mod.parent / "go.sum").read_text(encoding="utf-8")
    for module, version in requires.items():
        assert f"{module} {version}/go.mod h1:" in go_sum, (module, version)


def test_caddy_is_built_from_the_pinned_release_with_a_patched_toolchain():
    text = WEB_DOCKERFILE.read_text(encoding="utf-8")
    assert f"FROM {GO_IMAGE} AS caddy-build" in text
    assert "GOTOOLCHAIN=local" in text and "GOFLAGS=-mod=readonly" in text
    assert "GOSUMDB=sum.golang.org" in text and "go mod verify" in text
    assert "go build -trimpath -tags nobadger,nomysql,nopgx" in text
    assert "v2.11.9 h1:bhZtcRKQOq0fuLvEgCdPYvUxXyGn9kzjG4lh2332DTE=" in text


def test_restic_is_built_from_the_verified_release_source():
    text = API_DOCKERFILE.read_text(encoding="utf-8")
    assert f"FROM {GO_IMAGE} AS restic-build" in text
    assert "GOTOOLCHAIN=local" in text and "GOFLAGS=-mod=readonly" in text
    assert "h1:/we4oKsRB6mK5+0dfyjTFEWIYBIXvV1bvuR4dVPXN5w=" in text
    assert "-tags selfupdate,disable_grpc_modules" in text
    assert "COPY --from=restic-build /restic /usr/local/bin/restic" in text
    # The prebuilt release binary (Go 1.27.4, x/net 0.62.0) is no longer used.
    assert "releases/download" not in text


def test_clamav_image_is_the_pinned_official_image_with_security_updates():
    text = (ROOT / "deploy" / "clamav" / "Dockerfile").read_text(encoding="utf-8")
    froms = re.findall(r"^FROM (\S+)", text, re.MULTILINE)
    assert len(froms) == 1 and froms[0].startswith("clamav/clamav:1.4@"), froms
    assert DIGEST.search(froms[0]), froms
    assert "apk upgrade --no-cache" in text
    # Only the update layer: the upstream entrypoint and user handling stay.
    assert not re.search(r"^(ENTRYPOINT|CMD|USER|COPY|ADD) ", text, re.MULTILINE)


def test_every_release_image_is_built_and_scanned_in_the_dry_run():
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    scan = re.search(r"scan_images\.sh \"\$RUNNER_TEMP/release-scan\" (.+)", workflow)
    assert scan is not None
    names = {pair.split("=")[0] for pair in scan.group(1).split()}
    assert names == {"api", "web", "backup", "clamav", "postgres", "redis"}
    assert "docker build --tag packly-clamav:ci deploy/clamav" in workflow
    # The self-hosted datastores are production images too (deploy/selfhosted).
    assert "docker build --tag packly-postgres:ci deploy/demo/postgres" in workflow
    assert "docker build --tag packly-redis:ci deploy/demo/redis" in workflow


# ───────────────────────── worker health (compose.prod.yml) ─────────────────────────
def _seconds(value: str) -> int:
    match = re.fullmatch(r"(\d+)s", str(value))
    assert match, value
    return int(match.group(1))


def test_worker_healthcheck_targets_its_own_health_server(compose):
    from packly.worker import parse

    defaults = parse([])
    worker = _services(compose)["worker"]
    test = " ".join(worker["healthcheck"]["test"])
    # The worker's internal server (packly/src/packly/worker.py), not the
    # API's :8000 that the shared image's HEALTHCHECK targets.
    assert f"http://{defaults.health_host}:{defaults.health_port}/healthz" in test, test
    assert defaults.health_port == 9101 and defaults.health_host == "127.0.0.1"
    assert ":8000" not in test
    assert worker["command"] == ["python", "-m", "packly.worker"]  # defaults apply


def test_worker_stop_grace_period_covers_the_drain(compose):
    from packly.worker import parse

    grace = _seconds(_services(compose)["worker"]["stop_grace_period"])
    assert grace >= 45
    assert grace >= parse([]).drain_seconds + 10


# ───────────────────────── self-hosted datastores (deploy/selfhosted) ─────────────────────────
SELFHOSTED = ROOT / "deploy" / "selfhosted"
OVERLAY = SELFHOSTED / "compose.datastores.yml"
INIT_SCRIPT = SELFHOSTED / "initdb" / "10-packly.sh"
PG_HBA = SELFHOSTED / "pg_hba.conf"
ROLES_TOML = ROOT / "deploy" / "backup" / "roles.toml"
DATASTORES = ("postgres", "redis")


@pytest.fixture(scope="module")
def overlay() -> dict:
    return yaml.safe_load(OVERLAY.read_text(encoding="utf-8"))


def _command(service: dict) -> str:
    command = service["command"]
    return " ".join(command) if isinstance(command, list) else str(command)


def test_overlay_publishes_nothing_and_datastores_are_internal_only(overlay):
    services = overlay["services"]
    for name, service in services.items():
        assert "ports" not in service, name
        assert "expose" not in service, name
        assert service.get("network_mode") != "host", name
    assert overlay["networks"]["data"]["internal"] is True
    assert overlay["networks"]["backup_db"]["internal"] is True
    assert services["redis"]["networks"] == ["data"]
    assert sorted(services["postgres"]["networks"]) == ["backup_db", "data"]
    # Only the API and the worker reach both datastores; the backup job
    # reaches PostgreSQL alone, over backup_db.
    on_data = {n for n, s in services.items() if "data" in (s.get("networks") or [])}
    assert on_data == {"postgres", "redis", "api", "worker"}
    on_backup_db = {
        n for n, s in services.items() if "backup_db" in (s.get("networks") or [])
    }
    assert on_backup_db == {"postgres", "backup"}
    assert services["backup"]["profiles"] == ["backup"]


def test_overlay_services_are_hardened(overlay):
    for name in (*DATASTORES, "backup"):
        service = overlay["services"][name]
        assert service["read_only"] is True, name
        assert service["cap_drop"] == ["ALL"], name
        assert "no-new-privileges:true" in service["security_opt"], name
        assert "cap_add" not in service and "privileged" not in service, name
        uid = str(service["user"]).split(":")[0]
        assert uid.isdigit() and int(uid) != 0, name
    assert overlay["services"]["backup"]["user"] == "10001:10001"


def test_overlay_images_are_required_immutable_references_never_pulled(overlay):
    services = overlay["services"]
    for name in (*DATASTORES, "backup"):
        assert re.fullmatch(
            rf"\$\{{PACKLY_{name.upper()}_IMAGE:\?[^}}]+\}}", services[name]["image"]
        ), name
    for name, service in services.items():
        assert service["pull_policy"] == "never", name


def test_postgres_is_tls_only_scram_and_checksummed(overlay):
    pg = overlay["services"]["postgres"]
    command = _command(pg)
    for setting in (
        "ssl=on",
        "ssl_min_protocol_version=TLSv1.2",
        "hba_file=/etc/packly/pg_hba.conf",
        "password_encryption=scram-sha-256",
    ):
        assert setting in command, setting
    assert "--data-checksums" in pg["environment"]["POSTGRES_INITDB_ARGS"]
    assert pg["shm_size"] == "256m"
    assert _seconds(pg["stop_grace_period"]) >= 30
    assert "./selfhosted/initdb:/docker-entrypoint-initdb.d:ro" in pg["volumes"]
    assert "./selfhosted/pg_hba.conf:/etc/packly/pg_hba.conf:ro" in pg["volumes"]


def test_pg_hba_allows_network_logins_only_over_tls_with_scram():
    rules = [line.split() for line in _code(PG_HBA).splitlines()]
    assert rules, "pg_hba.conf has no rules"
    for rule in rules:
        if rule[0] == "local":
            continue  # the container-local socket (tmpfs)
        assert rule[0] == "hostssl", rule
        assert rule[-1] == "scram-sha-256", rule


def test_redis_is_tls_only_capped_noeviction_and_password_off_the_command_line(overlay):
    redis = overlay["services"]["redis"]
    command = _command(redis)
    for option in (
        "--port 0",
        "--tls-port 6379",
        "--maxmemory 256mb",
        "--maxmemory-policy noeviction",
        "--appendonly yes",
    ):
        assert option in command, option
    # requirepass is written to a tmpfs config file, never put in argv.
    assert "--requirepass" not in command
    assert "> /tmp/redis-auth.conf" in command
    assert "exec redis-server /tmp/redis-auth.conf" in command
    assert any(entry.startswith("/tmp:") for entry in redis["tmpfs"])


def test_overlay_writes_no_secret_values(overlay):
    text = OVERLAY.read_text(encoding="utf-8")
    for name in (
        "PACKLY_PG_SUPERUSER_PASSWORD",
        "PACKLY_PG_APP_PASSWORD",
        "PACKLY_REDIS_PASSWORD",
    ):
        assert re.search(rf"\$\{{{name}:\?", text), name
    backup_url = overlay["services"]["backup"]["environment"][
        "PACKLY_BACKUP_DATABASE_URL"
    ]
    userinfo = backup_url.split("//", 1)[1].split("@", 1)[0]
    assert ":" not in userinfo  # the password comes from PGPASSFILE
    assert "sslmode=verify-full" in backup_url
    assert "sslrootcert=/run/packly/db-ca.pem" in backup_url


def test_app_services_verify_redis_and_wait_for_healthy_datastores(overlay):
    for name in ("api", "worker"):
        service = overlay["services"][name]
        assert service["environment"]["REDIS_SSL_CA_CERTS"] == "/run/packly/db-ca.pem"
        for store in DATASTORES:
            assert service["depends_on"][store] == {"condition": "service_healthy"}


def test_backup_job_reaches_only_the_database_and_its_own_egress(overlay, compose):
    """Least privilege: the backup job joins backup_db (PostgreSQL only) and
    its own egress network (the off-server repository); never data (Redis,
    the API, the worker) or backend (the API, ClamAV)."""
    services = {**compose["services"], **overlay["services"]}
    assert sorted(overlay["services"]["backup"]["networks"]) == [
        "backup_db",
        "backup_egress",
    ]
    members = [
        name
        for name, svc in services.items()
        if "backup_egress" in (svc.get("networks") or [])
    ]
    assert members == ["backup"]
    assert not (overlay["networks"]["backup_egress"] or {}).get("internal", False)


def test_backup_job_reads_files_read_only_and_finds_the_role_files(overlay):
    backup = overlay["services"]["backup"]
    volumes = backup["volumes"]
    assert "files:/data/files:ro" in volumes
    assert "./backup/roles.toml:/app/deploy/backup/roles.toml:ro" in volumes
    assert (
        "./backup/bootstrap_roles.sql:/app/deploy/backup/bootstrap_roles.sql:ro"
        in volumes
    )
    env = backup["environment"]
    assert env["PACKLY_BACKUP_ROLES"] == "/app/deploy/backup/roles.toml"
    assert env["STORAGE_ROOT"] == "/data/files"
    assert env["TMPDIR"].startswith("/backup/")
    # restore.py looks for bootstrap_roles.sql exactly there.
    restore = (ROOT / "packly" / "src" / "packly" / "cli" / "restore.py").read_text(
        encoding="utf-8"
    )
    assert 'Path("/app/deploy/backup/bootstrap_roles.sql")' in restore


def test_init_creates_the_roles_toml_owner_and_leaves_public_alone():
    from packly.cli.backup_roles import load_roles

    script = _code(INIT_SCRIPT)
    created = re.findall(r"CREATE ROLE (\w+) LOGIN ([A-Z ]+) PASSWORD", script)
    assert len(created) == 1, created
    role, attributes = created[0]
    for attribute in ("NOSUPERUSER", "NOCREATEDB", "NOCREATEROLE", "NOREPLICATION"):
        assert attribute in attributes, attribute
    assert f'ALTER DATABASE :"db" OWNER TO {role};' in script
    # The schema stays owned by pg_database_owner: changing it breaks every
    # restore (proven by tests/test_backup_production_roles.py).
    assert "ALTER SCHEMA" not in script.upper()
    # The production login role is the one roles.toml maps to "owner", and
    # the restore target makes it a member of the NOLOGIN owner.
    roles = load_roles(ROLES_TOML)
    assert roles.map(role) == "owner"
    assert roles.login == (role,)
    # Passwords never reach a command line.
    assert "\\getenv app_pw PACKLY_DB_APP_PASSWORD" in script
    assert "-v app_pw" not in script


SELFHOSTED_SCRIPTS = (
    "deploy/selfhosted/initdb/10-packly.sh",
    "deploy/selfhosted/ops/backup-run.sh",
    "deploy/selfhosted/ops/host-check.sh",
)


@pytest.mark.parametrize("script", SELFHOSTED_SCRIPTS)
def test_selfhosted_scripts_are_executable_in_git(script):
    """Recorded as 100755 like deploy/demo's scripts: the PostgreSQL image
    executes an executable init script and only SOURCES one that is not, and
    a VPS checkout gets the mode from git (core.filemode is off on Windows)."""
    text = (ROOT / script).read_text(encoding="utf-8")
    assert text.startswith("#!"), script
    assert "\r" not in text, script
    git = shutil.which("git")
    if git is None or not (ROOT / ".git").exists():
        pytest.skip("not a git checkout")
    staged = subprocess.run(
        [git, "-C", str(ROOT), "ls-files", "--stage", "--", script],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    if not staged:
        pytest.skip(f"{script} is not tracked yet")
    assert staged[0] == "100755", (
        f"{script} is {staged[0]}; git add --chmod=+x {script}"
    )
