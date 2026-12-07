"""Step 2.8 (H3, D4): no API documentation or schema endpoint in production.

The schema itself is still generated from ``app.openapi()`` (tests/test_openapi.py
writes packly/openapi.json, which the frontend checks with ``npm run api:check``),
so turning the endpoints off does not affect the contract.
"""

import httpx
import pytest

from packly import main
from packly.main import create_app
from tests import test_config
from tests.test_config import DEV_ORIGIN, make

_clean_env = test_config._clean_env
_database_ca = test_config._database_ca
_session_ca = test_config._session_ca

DOC_PATHS = ["/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"]


@pytest.fixture(autouse=True)
def _keep_logging(monkeypatch):
    """create_app() calls setup_logging(), which reconfigures structlog for the
    whole process (cached loggers); these route tests must not change it for
    the tests that capture logs."""
    monkeypatch.setattr(main, "setup_logging", lambda level="INFO": None)


async def _status(app, path: str) -> int:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="https://test"
    ) as client:
        return (await client.get(path)).status_code


@pytest.mark.parametrize("path", DOC_PATHS)
async def test_production_serves_no_documentation(path):
    app = create_app(make())
    assert await _status(app, path) == 404


@pytest.mark.parametrize("path", DOC_PATHS)
async def test_development_keeps_the_documentation(path):
    app = create_app(make(app_env="development", auth_allowed_origins=DEV_ORIGIN))
    assert await _status(app, path) == 200


def test_production_registers_no_documentation_routes():
    paths = {getattr(route, "path", None) for route in create_app(make()).routes}
    assert paths.isdisjoint(DOC_PATHS)


def test_production_app_still_builds_the_same_schema():
    production = create_app(make()).openapi()
    development = create_app(
        make(app_env="development", auth_allowed_origins=DEV_ORIGIN)
    ).openapi()
    assert production == development
    assert "/v1/me" in production["paths"]
