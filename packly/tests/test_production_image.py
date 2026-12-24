"""Step 2.8 (H1/H9): the production image, as UID/GID 10001, on Linux.

Opt-in (``docker`` marker, PACKLY_RUN_DOCKER_TESTS=1). Uses the image named by
PACKLY_IMAGE (default ``packly:ci``; CI builds it in the same job).

Windows host files say nothing about Linux permissions, so every file here is
created INSIDE Linux: either by a root setup step in the container that then
drops to 10001, or in a Docker volume populated as root and mounted
read-only. Each test calls the real ``packly.core.tls.check_ca_file`` /
Settings code installed in the image.
"""

import base64
import json
import os

import pytest

from tests.docker_helpers import docker, must, remove_volume, unique
from tests.tls_helpers import make_authority

pytestmark = pytest.mark.docker

# Fake, and built here so that secret scanners do not report it.
WEBHOOK_SECRET = "whsec_" + base64.b64encode(b"0" * 24).decode()
IMAGE = os.environ.get("PACKLY_IMAGE", "packly:ci")
HARDENING = [
    "--network",
    "none",
    "--cap-drop",
    "ALL",
    "--security-opt",
    "no-new-privileges",
]


@pytest.fixture(scope="module")
def ca_pem() -> str:
    return make_authority("Packly image test CA").pem.decode()


def run_python(
    code: str, *args: str, user: str = "10001:10001", extra: list[str] | None = None
):
    result = docker(
        "run",
        "--rm",
        "-i",
        *HARDENING,
        "--user",
        user,
        *(extra or []),
        "--entrypoint",
        "python",
        IMAGE,
        "-",
        *args,
        stdin=code,
    )
    assert result.code == 0, f"container exited {result.code}"
    return json.loads(result.out.strip().splitlines()[-1])


PERMISSIONS = r"""
import json, os
pem = os.environ["CA_PEM"]
cases = {
    # name: (dir uid, file uid, file gid, mode, layout)
    "root 0444": (0, 0, 0, 0o444, "file"),
    "root 0644": (0, 0, 0, 0o644, "file"),
    "group 10001 0640": (0, 0, 10001, 0o640, "file"),
    "group 10001 0660": (0, 0, 10001, 0o660, "file"),
    "root 0664": (0, 0, 0, 0o664, "file"),
    "root 0646": (0, 0, 0, 0o646, "file"),
    "owned by 10001 0444": (0, 10001, 10001, 0o444, "file"),
    "directory owned by 10001": (10001, 0, 0, 0o444, "file"),
    "kubernetes symlink layout": (0, 0, 0, 0o444, "k8s"),
    "symlink into a 10001 directory": (0, 0, 0, 0o444, "escape"),
}
paths = {}
for i, (name, (duid, fuid, fgid, mode, layout)) in enumerate(cases.items()):
    d = f"/tmp/ca/{i}"
    os.makedirs(d)
    if layout == "k8s":
        data = f"{d}/..2026_12_07"
        os.makedirs(data)
        open(f"{data}/ca.pem", "w").write(pem)
        os.chmod(f"{data}/ca.pem", mode)
        os.chmod(data, 0o755)
        os.symlink("..2026_12_07", f"{d}/..data")
        os.symlink("..data/ca.pem", f"{d}/ca.pem")
        paths[name] = f"{d}/ca.pem"
    elif layout == "escape":
        writable = f"/tmp/ca/writable{i}"
        os.makedirs(writable)
        os.chown(writable, 10001, 10001)
        open(f"{writable}/ca.pem", "w").write(pem)
        os.chmod(f"{writable}/ca.pem", mode)
        os.symlink(f"{writable}/ca.pem", f"{d}/ca.pem")
        paths[name] = f"{d}/ca.pem"
    else:
        open(f"{d}/ca.pem", "w").write(pem)
        os.chown(f"{d}/ca.pem", fuid, fgid)
        os.chmod(f"{d}/ca.pem", mode)
        paths[name] = f"{d}/ca.pem"
    os.chown(d, duid, 0)
    os.chmod(d, 0o755)
os.chmod("/tmp/ca", 0o755)
paths["relative path"] = "ca.pem"
paths["missing file"] = "/tmp/ca/missing.pem"
paths["directory"] = "/tmp/ca"
os.setgroups([]); os.setgid(10001); os.setuid(10001)
from packly.core.tls import CAFileProblem, check_ca_file
out = {"uid": os.getuid(), "euid": os.geteuid()}
for name, path in paths.items():
    try:
        check_ca_file(path)
        out[name] = "accepted"
    except CAFileProblem as problem:
        out[name] = problem.reason
print(json.dumps(out))
"""


def test_ca_permission_checks_as_uid_10001(ca_pem):
    result = run_python(
        PERMISSIONS,
        user="0:0",
        extra=[
            "--tmpfs",
            "/tmp:exec,mode=1777",
            "-e",
            f"CA_PEM={ca_pem}",
            "--cap-add",
            "CHOWN",
            "--cap-add",
            "SETUID",
            "--cap-add",
            "SETGID",
            "--cap-add",
            "FOWNER",
            "--cap-add",
            "DAC_OVERRIDE",
        ],
    )
    assert (result.pop("uid"), result.pop("euid")) == (10001, 10001)
    assert result == {
        "root 0444": "accepted",
        "root 0644": "accepted",
        "group 10001 0640": "accepted",
        "group 10001 0660": "must not be group- or world-writable",
        "root 0664": "must not be group- or world-writable",
        "root 0646": "must not be group- or world-writable",
        "owned by 10001 0444": "must not be owned by the application user",
        "directory owned by 10001": "must be in a directory the application cannot write to",
        "kubernetes symlink layout": "accepted",
        "symlink into a 10001 directory": "must be in a directory the application cannot write to",
        "relative path": "must be an absolute path",
        "missing file": "must name an existing, readable file",
        "directory": "must name a regular file",
    }


@pytest.fixture
def ca_volume(ca_pem):
    """A Docker volume holding a root-owned 0444 CA file (populated as root)."""
    name = unique("ca")
    must("volume", "create", name)
    try:
        populate = (
            "import os\n"
            "open('/ca/ca.pem','w').write(os.environ['CA_PEM'])\n"
            "os.chmod('/ca/ca.pem', 0o444); os.chmod('/ca', 0o755)\n"
            "print('{}')\n"
        )
        run_python(
            populate, user="0:0", extra=["-v", f"{name}:/ca", "-e", f"CA_PEM={ca_pem}"]
        )
        yield name
    finally:
        remove_volume(name)


MOUNT_PROBE = r"""
import errno, json, os
out = {"uid": os.geteuid(), "access_w": os.access("/ca/ca.pem", os.W_OK, effective_ids=True)}
try:
    open("/ca/ca.pem", "a").close()
    out["append"] = "ok"
except OSError as e:
    out["append"] = errno.errorcode[e.errno]
out["readable"] = len(open("/ca/ca.pem").read()) > 0
print(json.dumps(out))
"""


def test_read_only_mount_is_not_writable_even_by_root(ca_volume):
    # Root WITH CAP_DAC_OVERRIDE (the default root capability set) ignores file
    # modes: on a read-write mount it can rewrite a 0444 CA. Only the read-only
    # mount stops it (EROFS), and os.access reports exactly that.
    root = ["--cap-add", "DAC_OVERRIDE"]
    rw = run_python(MOUNT_PROBE, user="0:0", extra=[*root, "-v", f"{ca_volume}:/ca"])
    ro = run_python(MOUNT_PROBE, user="0:0", extra=[*root, "-v", f"{ca_volume}:/ca:ro"])
    assert rw["access_w"] is True and rw["append"] == "ok"
    assert ro["access_w"] is False and ro["append"] == "EROFS"


def test_app_reads_but_cannot_modify_the_mounted_ca(ca_volume):
    probe = run_python(MOUNT_PROBE, extra=["-v", f"{ca_volume}:/ca:ro"])
    # For 10001 the permission check (EACCES) comes before the read-only check.
    assert probe["uid"] == 10001 and probe["readable"] is True
    assert probe["access_w"] is False and probe["append"] in {"EACCES", "EROFS"}


PRODUCTION_SETTINGS = r"""
import json, os
from packly.core.config import ConfigError, Settings
try:
    s = Settings(_env_file=None)
    from packly.core.tls import database_connect_args
    ctx = database_connect_args(s)["ssl"]
    print(json.dumps({"ok": True, "cas": len(ctx.get_ca_certs()), "hostname": ctx.check_hostname}))
except ConfigError as e:
    print(json.dumps({"ok": False, "error": str(e)}))
"""

SECRET = "Zq8mW3nR7vK2pX9rLwZ4nB8hJ3fD6gY1yC5sAeUo0iRj"


def production_env(
    ca: str = "/ca/ca.pem",
    redis: str = "rediss://:Zq8mW3nR7vK2pX9rLwZ4@cache.internal:6380/0",
) -> list[str]:
    return [
        "-e",
        "APP_ENV=production",
        "-e",
        f"DATABASE_URL=postgresql+asyncpg://packly:{SECRET}@db.internal:5432/packly",
        "-e",
        f"REDIS_URL={redis}",
        "-e",
        f"JWT_SECRET_KEY={SECRET}",
        "-e",
        f"OTP_SECRET_KEY={SECRET[::-1]}",
        "-e",
        "FORWARDED_ALLOW_IPS=10.0.0.1",
        "-e",
        "EMAIL_PROVIDER=resend",
        "-e",
        "RESEND_API_KEY=re_fake_key_for_image_test",
        "-e",
        "EMAIL_FROM=Packly <no-reply@example.invalid>",
        "-e",
        f"RESEND_WEBHOOK_SECRET={WEBHOOK_SECRET}",
        "-e",
        "AUTH_ALLOWED_ORIGINS=https://app.example.invalid",
        "-e",
        "AUTH_COOKIE_SECURE=true",
        "-e",
        f"DATABASE_SSL_ROOT_CERT={ca}",
        "-e",
        "SCANNER_BACKEND=clamd",
        "-e",
        "CLAMD_HOST=clamd.internal",
    ]


def test_production_settings_accept_the_read_only_mounted_ca(ca_volume):
    result = run_python(
        PRODUCTION_SETTINGS, extra=["-v", f"{ca_volume}:/ca:ro", *production_env()]
    )
    assert result == {"ok": True, "cas": 1, "hostname": True}


def test_production_settings_refuse_a_writable_mount_for_root(ca_volume):
    """A root process on a read-write mount could rewrite the CA: refused."""
    result = run_python(
        PRODUCTION_SETTINGS,
        user="0:0",
        extra=[
            "--cap-add",
            "DAC_OVERRIDE",
            "-v",
            f"{ca_volume}:/ca",
            *production_env(),
        ],
    )
    assert result["ok"] is False
    assert result["error"].startswith("DATABASE_SSL_ROOT_CERT must not be")
    assert SECRET not in result["error"]


SYSTEM_STORE = r"""
import json, ssl
from packly.core.tls import verified_client_context
ctx = verified_client_context(None)
paths = ssl.get_default_verify_paths()
print(json.dumps({"x509_ca": ctx.cert_store_stats()["x509_ca"], "cafile": paths.cafile,
                  "openssl_cafile": paths.openssl_cafile}))
"""


def test_the_image_has_a_system_ca_bundle_for_redis():
    """Without REDIS_SSL_CA_CERTS, Redis is verified against the image's
    system store (Debian ca-certificates, via OpenSSL's default paths)."""
    result = run_python(SYSTEM_STORE)
    assert result["x509_ca"] > 50, result
    assert result["openssl_cafile"]
