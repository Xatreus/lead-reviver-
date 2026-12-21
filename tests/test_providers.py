import json

import httpx
import pytest
from sqlalchemy import update

from app import main
from app import providers as ai
from app.database import engine_for_url
from app.models import Lead


def intercept(monkeypatch, handler):
    async def send(self, request, **kwargs):
        return handler(request)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)


def ok(body="Would a short call help?"):
    content = json.dumps({"subject": "Hello", "body": body})
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


@pytest.mark.parametrize(
    "provider,host",
    [
        ("groq", "api.groq.com"),
        ("gemini", "generativelanguage.googleapis.com"),
        ("zai", "api.z.ai"),
        ("nvidia", "integrate.api.nvidia.com"),
        ("cloudflare", "api.cloudflare.com"),
        ("openrouter", "openrouter.ai"),
    ],
)
def test_six_provider_contracts(monkeypatch, client, provider, host):
    key = "fake-secret-token"
    monkeypatch.setenv(provider.upper() + "_API_KEY", key)
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "a" * 32)
    calls = []

    def respond(request):
        assert request.url.host == host and request.url.scheme == "https"
        assert request.url.path.endswith("/chat/completions")
        assert request.headers["Authorization"] == "Bearer " + key
        assert key not in str(request.url)
        payload = json.loads(request.content)
        assert payload["model"] == ai.model(provider)
        calls.append(json.loads(payload["messages"][1]["content"]))
        return ok()

    intercept(monkeypatch, respond)
    client.post(
        "/api/leads",
        json={
            "name": "Sam",
            "email": "sam@example.com",
            "phone": "555555",
            "notes": "overseas delivery",
        },
    )
    client.post(
        "/api/knowledge", json={"title": "Shipping", "content": "Overseas delivery takes 3 weeks."}
    )
    check = client.post(f"/api/providers/{provider}/test")
    assert check.status_code == 200, check.text
    assert "Sam" not in str(calls[0])
    result = client.post("/api/leads/1/draft", json={"provider": provider, "channel": "linkedin"})
    assert result.status_code == 200, result.text
    draft = result.json()
    assert draft["provider"] == provider and draft["attempts"] == [provider]
    assert draft["subject"] == "" and not draft["sent"]
    assert len(calls) == 2 and calls[1]["name"] == "Sam"
    assert "3 weeks" in str(calls[1]["references"])
    assert not {"email", "phone", "deal_value"} & calls[1].keys()
    assert key not in result.text


@pytest.mark.parametrize("problem", [429, 401, 503, 302, "timeout", "malformed", "huge", "empty"])
def test_failures_are_private_and_fallback_opt_in(client, monkeypatch, problem):
    for key in ["GROQ_API_KEY", "ZAI_API_KEY"]:
        monkeypatch.setenv(key, "fake-secret-token")
    monkeypatch.setenv("AI_FALLBACK_ORDER", "groq,zai,groq")
    calls = []

    def respond(req):
        calls.append(req.url.host)
        if req.url.host == "api.z.ai":
            return ok()
        if problem == "timeout":
            raise httpx.ReadTimeout("sensitive")
        if problem == "malformed":
            return httpx.Response(200, json={"choices": []})
        if problem == "huge":
            return httpx.Response(200, content=b"x" * 130000)
        if problem == "empty":
            return ok(" ")
        return httpx.Response(
            problem, text="sensitive", headers={"location": "https://example.org"}
        )

    intercept(monkeypatch, respond)
    client.post("/api/leads", json={"name": "Test"})
    url = "/api/leads/1/draft"
    result = client.post(url, json={"provider": "groq"})
    assert result.status_code == 502 and "sensitive" not in result.text
    assert calls == ["api.groq.com"]
    assert client.get("/api/leads/1/drafts").json() == []
    result = client.post(url, json={"provider": "groq", "allow_fallback": True})
    assert result.json()["attempts"] == ["groq", "zai"]
    assert result.json()["provider"] == "zai"
    assert len(client.get("/api/leads/1/drafts").json()) == 1


def test_opt_out_during_generation_discards_draft(client, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-token")
    client.post("/api/leads", json={"name": "Test"})

    def respond(req):
        with engine_for_url(main.DATABASE_URL).begin() as conn:
            conn.execute(update(Lead).values(opted_out=True))
        return ok()

    intercept(monkeypatch, respond)
    assert client.post("/api/leads/1/draft", json={"provider": "groq"}).status_code == 409
    assert client.get("/api/leads/1/drafts").json() == []


def test_semantic_opt_in_and_vector_validation(client, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-token")
    chunks = []

    def respond(req):
        assert req.url.path.endswith("gemini-embedding-2:batchEmbedContents")
        batch = json.loads(req.content)["requests"]
        assert all(item["outputDimensionality"] == 768 for item in batch)
        chunks.extend(batch)
        return httpx.Response(
            200, json={"embeddings": [{"values": [1] + [0] * 767} for _ in batch]}
        )

    intercept(monkeypatch, respond)
    doc = {"title": "Shipping", "content": "Rates start at ten pounds. " * 50, "semantic": True}
    assert client.post("/api/knowledge", json=doc).status_code == 201
    assert len(chunks) == 2
    assert client.get("/api/knowledge/search?q=prices").json() == []
    hits = client.get("/api/knowledge/search?q=prices&semantic=true").json()
    assert len(chunks) == 3 and hits[0]["method"] == "cosine"
    intercept(monkeypatch, lambda _: httpx.Response(200, json={"embeddings": [{"values": [0]}]}))
    assert client.post("/api/knowledge", json=doc).status_code == 502
    assert len(client.get("/api/knowledge").json()) == 1


def test_missing_credentials_and_offline_behavior(client, monkeypatch):
    client.post("/api/leads", json={"name": "Taylor"})
    assert client.post("/api/leads/1/draft", json={"provider": "groq"}).status_code == 503
    monkeypatch.setenv("GEMINI_API_KEY", "test-token")
    assert client.post("/api/leads/1/draft", json={}).json()["provider"] == "local"
    assert client.post("/api/leads/1/draft", json={"semantic": True}).status_code == 422
    result = client.post(
        "/api/providers/cloudflare/test", json={"api_key": "fake-secret", "account_id": "bad"}
    )
    assert result.status_code == 422 and "fake-secret" not in result.text


@pytest.mark.parametrize("message", [{"body": "Hello"}, {"subject": "   ", "body": "Hello"}])
def test_missing_email_subject_is_completed_before_saving(client, monkeypatch, message):
    monkeypatch.setenv("GROQ_API_KEY", "fake-test-key")
    intercept(
        monkeypatch,
        lambda req: httpx.Response(
            200, json={"choices": [{"message": {"content": json.dumps(message)}}]}
        ),
    )
    client.post("/api/leads", json={"name": "Taylor", "company": "Maple Studio"})
    result = client.post("/api/leads/1/draft", json={"channel": "email", "provider": "groq"})
    assert result.status_code == 200
    draft = result.json()
    assert draft["subject"] == "Following up with Maple Studio"
    assert draft["body"] == "Hello"
    assert client.get("/api/leads/1/drafts").json()[0] == draft


def test_draft_memory_is_scoped_opt_in_and_frozen_for_backups(client, monkeypatch):
    for key in ["GROQ_API_KEY", "ZAI_API_KEY"]:
        monkeypatch.setenv(key, "fake-secret-token")
    monkeypatch.setenv("AI_FALLBACK_ORDER", "groq,zai")
    calls = []

    def respond(req):
        calls.append(json.loads(json.loads(req.content)["messages"][1]["content"]))
        if req.url.host == "api.groq.com":
            return httpx.Response(429)
        return ok(f"Draft number {len(calls)}?")

    intercept(monkeypatch, respond)
    for name in ["Sam", "Alex"]:
        client.post("/api/leads", json={"name": name})
    url = "/api/leads/1/draft"
    for _ in range(4):
        assert client.post(url, json={"provider": "zai"}).is_success
    client.post("/api/leads/2/draft", json={"provider": "zai"})
    client.post(url, json={"provider": "zai", "channel": "sms"})
    assert all("unsent_drafts" not in call for call in calls)
    response = client.post(
        url, json={"provider": "groq", "use_draft_history": True, "allow_fallback": True}
    )
    assert response.json()["attempts"] == ["groq", "zai"]
    assert calls[-1] == calls[-2]
    assert [row["body"] for row in calls[-1]["unsent_drafts"]] == [
        "Draft number 2?",
        "Draft number 3?",
        "Draft number 4?",
    ]
    assert client.post(url, json={"use_draft_history": True}).status_code == 422
