"""T21: the committed ``openapi.json`` matches the application's schema.

After a deliberate route or schema change, regenerate the file with
``PACKLY_WRITE_OPENAPI=1 uv run pytest tests/test_openapi.py`` (the test
environment and its safety guard apply), review the diff, and commit it.
"""

import json
import os
from pathlib import Path

from packly.main import app

COMMITTED = Path(__file__).resolve().parents[1] / "openapi.json"


def current() -> str:
    return (
        json.dumps(app.openapi(), indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    )


def test_committed_schema_has_no_drift():
    if os.environ.get("PACKLY_WRITE_OPENAPI") == "1":
        COMMITTED.write_text(current(), encoding="utf-8", newline="\n")
    assert COMMITTED.exists(), "missing openapi.json (see module docstring)"
    assert COMMITTED.read_text(encoding="utf-8") == current(), (
        "openapi.json is out of date (see module docstring)"
    )


def test_auth_contract_is_documented():
    schema = app.openapi()
    paths = schema["paths"]
    assert "/v1/auth/logout-all" in paths
    assert schema["components"]["securitySchemes"]["RefreshCookie"] == {
        "type": "apiKey",
        "in": "cookie",
        "name": "__Host-packly_rt",
        "description": schema["components"]["securitySchemes"]["RefreshCookie"][
            "description"
        ],
    }
    for path in (
        "/v1/auth/email/otp/request",
        "/v1/auth/email/otp/verify",
        "/v1/auth/register",
        "/v1/auth/refresh",
        "/v1/auth/logout",
        "/v1/auth/logout-all",
    ):
        op = paths[path]["post"]
        assert any(p["name"] == "X-Packly-CSRF" for p in op["parameters"]), path
        assert "403" in op["responses"], path
    for path in ("/v1/auth/refresh", "/v1/auth/logout"):
        assert paths[path]["post"]["security"] == [{"RefreshCookie": []}]
    token = schema["components"]["schemas"]["AccessTokenResponse"]["properties"]
    assert set(token) == {"access_token", "token_type", "expires_in"}
    assert "RefreshRequest" not in schema["components"]["schemas"]
    me = schema["components"]["schemas"]["MeResponse"]["properties"]
    assert set(me) == {"user", "memberships", "staff"}
