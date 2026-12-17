import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import main
from app.access import policy
from app.database import engine_for_url
from app.models import Credential


def auth(key):
    return {"Authorization": "Bearer " + key * 36}


def test_nonlocal_requires_key():
    with TestClient(main.app, base_url="http://localhost") as client:
        assert client.get("/api/leads").status_code == 403


def test_production_fails_closed(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    pg = "postgresql+psycopg://localhost/production"
    with pytest.raises(RuntimeError):
        policy(pg)
    monkeypatch.setenv("ALLOWED_HOSTS", "leads.example.org")
    monkeypatch.setenv("WORKSPACE_KEYS", "default:admin:weak")
    with pytest.raises(RuntimeError):
        policy(pg)
    monkeypatch.setenv("WORKSPACE_KEYS", "default:admin:" + "t" * 36)
    with pytest.raises(RuntimeError):
        policy("sqlite:///test.db")
    assert policy(pg)[2]


def test_workspace_isolation_roles_and_encrypted_storage(monkeypatch):
    monkeypatch.setenv(
        "WORKSPACE_KEYS",
        ",".join(
            [
                f"{w}:{r}:" + k * 36
                for w, r, k in [
                    ("default", "admin", "a"),
                    ("second", "admin", "b"),
                    ("default", "viewer", "v"),
                    ("default", "editor", "e"),
                ]
            ]
        ),
    )
    monkeypatch.setenv("CREDENTIAL_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("GROQ_API_KEY", "operator-key")
    with TestClient(main.app, base_url="http://localhost") as c:
        assert c.get("/api/leads").status_code == 401
        c.headers.update(auth("a"))
        assert c.post("/api/leads", json={"name": "Private"}).status_code == 201
        c.post("/api/leads/1/draft", json={})
        c.post("/api/knowledge", json={"title": "test", "content": "Secret reference."})
        path = "/api/providers/groq"
        assert c.put(path, json={"api_key": "private-test-key"}).status_code == 204
        assert "private-test-key" not in c.get("/api/providers").text
        with engine_for_url(main.DATABASE_URL).connect() as conn:
            assert "private-test-key" not in conn.scalar(select(Credential.ciphertext))
        c.headers.update(auth("b"))
        for url in ("leads", "knowledge", "knowledge/search?q=secret", "audit"):
            assert c.get("/api/" + url).json() == []
        assert c.get("/api/metrics").json()["total_leads"] == 0
        assert "Private" not in c.get("/api/leads/export.csv").text
        assert c.get("/api/providers").json()["providers"][0]["source"] == "missing"
        for url in ["leads/1", "leads/1/drafts"]:
            assert c.get("/api/" + url).status_code == 404
        for url in ["knowledge/1", "leads/1", "leads/1/drafts/1"]:
            assert c.delete("/api/" + url).status_code == 404
        assert c.post("/api/leads/1/draft", json={}).status_code == 404
        c.headers.update(auth("v"))
        assert c.get("/api/leads/1").status_code == 200
        assert c.post("/api/leads/1/draft", json={}).status_code == 403
        assert c.get("/api/leads/export.csv").status_code == 403
        c.headers.update(auth("e"))
        assert c.patch("/api/leads/1", json={"opted_out": True}).status_code == 200
        assert c.patch("/api/leads/1", json={"opted_out": False}).status_code == 403
        assert c.delete(path).status_code == 403
        assert c.get("/api/audit").status_code == 403
        c.headers.update(auth("a"))
        assert c.get("/api/providers").json()["providers"][0]["source"] == "saved"
        assert c.delete(path).status_code == 204
        assert c.get("/api/providers").json()["providers"][0]["source"] == "environment"


def test_auth_limit(monkeypatch):
    monkeypatch.setenv("WORKSPACE_KEYS", "default:admin:" + "a" * 36)
    with TestClient(main.app, base_url="http://localhost") as c:
        html = c.get("/").text
        assert "data-key-required" in html and "a" * 36 not in html
        for _ in range(20):
            assert c.get("/api/leads").status_code == 401
        assert c.get("/api/leads").status_code == 429
        assert c.get("/api/leads", headers=auth("a")).status_code == 200
