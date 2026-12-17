from datetime import UTC, datetime, timedelta

import pytest


def create(client, **data):
    response = client.post(
        "/api/leads", json={"name": "Taylor Reed", "company": "Example Co", **data}
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_lead_crud_and_opt_out_blocks_draft(client):
    lead = create(client, status="proposal", deal_value=2500, opted_out=True)
    assert lead["priority"]["score"] == 0 and "Opted" in lead["priority"]["reasons"][0]
    path = f"/api/leads/{lead['id']}"
    assert client.post(path + "/draft", json={}).status_code == 409
    assert client.patch(path, json={"opted_out": False}).json()["opted_out"] is False
    assert (
        client.patch(
            path, json={"name": "Bad"}, headers={"If-Match": lead["updated_at"]}
        ).status_code
        == 409
    )
    assert len(client.get("/api/leads?q=Taylor").json()) == 1
    assert client.delete(path).status_code == 204
    assert client.get(path).status_code == 404


@pytest.mark.parametrize(
    "payload",
    [
        {"name": ""},
        {"name": " "},
        {"notes": None},
        {"opted_out": None},
        {"deal_value": -1},
        {"email": "invalid"},
        {"next_follow_up_at": "yesterday"},
        {"workspace": "private"},
        {"status": "maybe"},
        {"company": "a\x00b"},
        {"deal_value": "NaN"},
    ],
)
def test_invalid_lead_payload_is_rejected(client, payload):
    create(client)
    for response in [
        client.patch("/api/leads/1", json=payload),
        client.post("/api/leads", json={"name": "Alex", **payload}),
    ]:
        assert response.status_code == 422
    assert client.get("/api/metrics").json()["total_leads"] == 1


def test_queue_order_filters_and_metrics(client):
    now = datetime.now(UTC)
    recent = now.isoformat()
    old = (now - timedelta(days=35)).isoformat()
    create(client, name="50% off", last_contact_at=recent)
    create(
        client,
        name="High",
        status="proposal",
        last_contact_at=old,
        next_follow_up_at=old,
        deal_value=15000,
    )
    create(client, name="New")
    create(client, name="No", opted_out=True, next_follow_up_at=old)
    create(client, name="Lost", status="lost", last_contact_at=old)
    metrics = client.get("/api/metrics").json()
    assert metrics["stale_or_never_contacted"] == 2
    assert metrics["active"] == 3 and metrics["due"] == 1
    first = client.get("/api/leads?limit=1")
    assert first.headers["x-total-count"] == "5"
    assert first.json()[0]["name"] == "High"
    assert len(client.get("/api/leads?view=stale").json()) == 2
    assert len(client.get("/api/leads?status=proposal").json()) == 1
    assert len(client.get("/api/leads?q=%25").json()) == 1
    assert client.get("/api/leads?offset=1&limit=1").json()[0]["name"] == "New"


def test_csv_atomic_and_safe_export(client):
    def upload(data):
        return client.post("/api/leads/import", files={"file": ("leads.csv", data, "text/csv")})

    assert upload(b"name,opted_out\nJoe,true\nAli,unknown").status_code == 422
    assert upload(b"name,name\nA,B").status_code == 400
    assert upload(b"name\n\xff").status_code == 400
    assert upload(b"name\n" + b"x" * 2000000).status_code == 413
    assert client.get("/api/leads").json() == []
    assert upload(
        b"\xef\xbb\xbfName,Notes,Opted_Out,status\n=cmd, +bad,yes,new\nB,ok,,Do Not Contact"
    ).json() == {"imported": 2}
    csv = client.get("/api/leads/export.csv")
    assert csv.status_code == 200 and "text/csv" in csv.headers["content-type"]
    assert "'=cmd" in csv.text and "'+bad" in csv.text
    assert len(client.get("/api/leads?view=blocked").json()) == 2
    for i in (1, 2):
        assert client.post(f"/api/leads/{i}/draft", json={"provider": "groq"}).status_code == 409


def test_local_knowledge_to_review_and_deletion(client):
    create(client, notes="Asked about onboarding.")
    payload = {"title": "Pilot", "source": "guide", "content": "Onboarding takes two days."}
    assert client.post("/api/knowledge", json={**payload, "semantic": True}).status_code == 503
    assert client.post("/api/knowledge", json=payload).status_code == 201
    assert client.get("/api/knowledge/search?q=onboarding").json()[0]["source"] == "guide"
    assert client.get("/api/knowledge/search?q=unrelated").json() == []
    for channel in ["sms", "email", "linkedin"]:
        draft = client.post(
            "/api/leads/1/draft", json={"channel": channel, "goal": "schedule a call"}
        ).json()
        assert bool(draft["subject"]) == (channel == "email")
        assert "two days" in draft["body"] and "call" in draft["body"]
        assert not draft["sent"] and draft["provider"] == "local"
        assert draft["knowledge_sources"][0]["title"] == "Pilot"
    assert client.delete("/api/knowledge/1").status_code == 204
    assert client.get("/api/knowledge/search?q=onboarding").json() == []
    assert client.get("/api/leads/1/drafts").json()[0] == draft
    assert client.delete("/api/leads/1/drafts/1").status_code == 204
    assert client.delete("/api/leads/1").status_code == 204
    assert client.get("/api/metrics").json()["drafts"] == 0
    assert "Taylor" not in client.get("/api/audit").text


def test_headers_and_redaction(client, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "never-return-this-secret")
    for path in ["/", "/health", "/ready", "/api/providers", "/api/leads/99"]:
        r = client.get(path)
        assert "never-return-this-secret" not in r.text
        assert (
            r.headers["cache-control"] == "no-store"
            and "frame-ancestors" in r.headers["content-security-policy"]
        )
        assert r.headers["x-request-id"]
    assert client.get("/api/leads", headers={"Host": "evil.test"}).status_code == 400
    assert (
        client.post(
            "/api/leads", headers={"Origin": "https://evil.test"}, json={"name": "x"}
        ).status_code
        == 403
    )
    assert client.post("/api/leads", content=b"x" * 650001).status_code == 413
    assert client.get("/ready").status_code == 200
    assert (
        client.post("/api/leads", json={"name": "a", "status": "private-context"}).text.find(
            "private-context"
        )
        == -1
    )
