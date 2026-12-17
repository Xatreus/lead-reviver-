import pytest
from fastapi.testclient import TestClient

from app import main, providers
from app.database import engine_for_url

LOCAL = {"base_url": "http://localhost", "client": ("127.0.0.1", 4381)}


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    for key in (
        "CREDENTIAL_KEY",
        "WORKSPACE_KEYS",
        "ALLOWED_HOSTS",
        "APP_ENV",
        "AI_FALLBACK_ORDER",
        "CLOUDFLARE_ACCOUNT_ID",
    ):
        monkeypatch.delenv(key, raising=False)
    for name in providers.CATALOG:
        monkeypatch.delenv(name.upper() + "_API_KEY", raising=False)
    monkeypatch.setattr(main, "DATABASE_URL", "sqlite:///" + str(tmp_path / "workspace.db"))

    async def no_network(*args, **kwargs):
        pytest.fail("Unexpected model request.")

    monkeypatch.setattr(providers.httpx.AsyncClient, "send", no_network)
    monkeypatch.setattr(main.app, "middleware_stack", None)
    engine_for_url.cache_clear()
    yield
    engine_for_url(main.DATABASE_URL).dispose()
    engine_for_url.cache_clear()


@pytest.fixture
def client():
    with TestClient(main.app, **LOCAL) as c:
        yield c
