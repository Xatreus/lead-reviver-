import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Literal

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import delete, func, insert, or_, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app import providers as ai
from app.access import Guard, admin, audit, policy
from app.csv_io import export_rows, parse_csv
from app.database import engine_for_url, get_database_url, get_session, initialize_database
from app.drafting import create_draft, draft_dict, embedding_key, get_lead
from app.models import AuditEvent, Credential, Draft, KnowledgeChunk, KnowledgeDocument, Lead
from app.rag import index_document, search_knowledge
from app.rules import INACTIVE, parse_datetime, revival_score
from app.schemas import DraftRequest, KnowledgeCreate, LeadCreate, LeadStatus, LeadUpdate

load_dotenv()
DATABASE_URL = get_database_url()
STATIC = Path(__file__).parent / "static"
DEV_DOCS = os.getenv("APP_ENV", "local") == "local" and not os.getenv("WORKSPACE_KEYS")


@asynccontextmanager
async def lifespan(app):
    app.state.policy = policy(DATABASE_URL)
    ai.backups()
    initialize_database(DATABASE_URL)
    yield
    engine_for_url(DATABASE_URL).dispose()


app = FastAPI(
    title="Lead Reviver",
    version="1.0.0",
    lifespan=lifespan,
    openapi_url="/openapi.json" if DEV_DOCS else None,
)
app.add_middleware(Guard)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


def get_db_session():
    yield from get_session(DATABASE_URL)


DB = Annotated[Session, Depends(get_db_session)]


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    field = ".".join(
        str(v)
        for v in exc.errors()[0]["loc"][:2]
        if str(v)
        in {
            "body",
            "path",
            "query",
            "channel",
            "goal",
            "tone",
            "title",
            "content",
            "provider",
            "lead_id",
            *LeadCreate.model_fields,
        }
    )
    return JSONResponse(
        {"detail": "Invalid or missing " + (field or "input") + ". Check the format and limits."},
        422,
    )


@app.exception_handler(ai.Unavailable)
async def unavailable(request, exc):
    return JSONResponse({"detail": str(exc)}, 502)


@app.get("/", include_in_schema=False)
def home(request: Request):
    # Show the unlock form without first spending an authentication attempt.
    _, keys, _ = request.app.state.policy
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    if keys:
        html = html.replace("<body>", "<body data-key-required>", 1)
    return HTMLResponse(html)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/ready")
def ready(db: DB):
    try:
        db.execute(text("SELECT workspace FROM leads LIMIT 1"))
    except SQLAlchemyError:
        raise HTTPException(503, "Database unavailable.") from None
    return {"status": "ready"}


@app.get("/api/providers")
def providers(request: Request, db: DB):
    user = request.state.user
    items = []
    for name, spec in ai.CATALOG.items():
        source, credentials = ai.lookup(db, user, name)
        items.append(
            {
                "id": name,
                "label": spec.label,
                "model": ai.model(name),
                "source": source,
                "ready": bool(credentials),
            }
        )
    return {
        "providers": items,
        "fallback_order": ai.backups(),
        "storage": bool(os.getenv("CREDENTIAL_KEY")),
        "workspace": user.workspace,
        "role": user.role,
        "authenticated": user.actor != "local",
    }


@app.post("/api/providers/{name}/test")
def test_provider(
    name: ai.ProviderId, request: Request, db: DB, payload: ai.Credentials | None = None
):
    user = admin(request)
    credentials = payload or ai.lookup(db, user, name)[1]
    if not credentials:
        raise HTTPException(422, "Enter or configure a key first.")
    audit(db, user, "provider.test." + name)
    db.commit()
    ai.generate(
        name,
        credentials,
        {"name": "Alex", "channel": "email", "goal": "Ask about a demo", "references": []},
    )
    return {"ok": True, "provider": name}


@app.put("/api/providers/{name}", status_code=204)
def save_provider(name: ai.ProviderId, request: Request, db: DB, payload: ai.Credentials):
    user = admin(request)
    db.merge(
        Credential(
            workspace=user.workspace, provider=name, ciphertext=ai.encrypt(user, name, payload)
        )
    )
    audit(db, user, "provider.save." + name)
    db.commit()


@app.delete("/api/providers/{name}", status_code=204)
def remove_provider(name: ai.ProviderId, request: Request, db: DB):
    user = admin(request)
    db.execute(delete(Credential).filter_by(workspace=user.workspace, provider=name))
    audit(db, user, "provider.remove." + name)
    db.commit()


@app.get("/api/audit")
def events(request: Request, db: DB, limit: int = Query(100, ge=1, le=500)):
    return db.scalars(
        select(AuditEvent)
        .filter_by(workspace=admin(request).workspace)
        .order_by(AuditEvent.id.desc())
        .limit(limit)
    ).all()


def now_iso():
    return datetime.now(UTC).isoformat()


def flags(values, now):
    active = not values["opted_out"] and values["status"] not in INACTIVE
    last = parse_datetime(values["last_contact_at"])
    due = parse_datetime(values["next_follow_up_at"])
    return {
        "active": active,
        "due": bool(active and due and due <= now),
        "stale": active and (not last or last <= now - timedelta(days=14)),
    }


def lead_dict(lead):
    data = {
        field: getattr(lead, field)
        for field in ("id", *LeadCreate.model_fields, "created_at", "updated_at")
    }
    now = datetime.now(UTC)
    return {**data, "priority": revival_score(data, now), **flags(data, now)}


def summaries(workspace):
    return select(
        Lead.id,
        Lead.status,
        Lead.deal_value,
        Lead.last_contact_at,
        Lead.next_follow_up_at,
        Lead.opted_out,
    ).where(Lead.workspace == workspace)


@app.get("/api/metrics")
def metrics(request: Request, db: DB):
    workspace = request.state.user.workspace
    now = datetime.now(UTC)
    groups = {}
    totals = {
        "total_leads": 0,
        "stale_or_never_contacted": 0,
        "due": 0,
        "active": 0,
        "pipeline": 0.0,
    }
    for row in db.execute(summaries(workspace).execution_options(yield_per=500)).mappings():
        group = groups.setdefault(row.status, {"status": row.status, "count": 0, "value": 0.0})
        group["count"] += 1
        group["value"] += row.deal_value
        totals["total_leads"] += 1
        state = flags(row, now)
        totals["stale_or_never_contacted"] += state["stale"]
        totals["due"] += state["due"]
        totals["active"] += state["active"]
        if state["active"]:
            totals["pipeline"] += row.deal_value
    totals["drafts"] = db.scalar(
        select(func.count(Draft.id)).join(Lead).where(Lead.workspace == workspace)
    )
    return {**totals, "by_status": list(groups.values())}


@app.get("/api/leads")
def list_leads(
    request: Request,
    response: Response,
    db: DB,
    q: str = Query("", max_length=160, pattern=r"^[^\x00]*$"),
    status: LeadStatus | None = None,
    view: Literal["all", "due", "stale", "active", "blocked"] = "all",
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    workspace = request.state.user.workspace
    stmt = summaries(workspace)
    if q.strip():
        stmt = stmt.where(
            or_(
                *(
                    col.icontains(q.strip(), autoescape=True)
                    for col in (Lead.name, Lead.company, Lead.email)
                )
            )
        )
    if status:
        stmt = stmt.where(Lead.status == status)
    now = datetime.now(UTC)
    ranked = []
    for row in db.execute(stmt.execution_options(yield_per=500)).mappings():
        state = flags(row, now)
        state["blocked"] = row.opted_out or row.status == "do_not_contact"
        if view == "all" or state[view]:
            ranked.append((revival_score(row, now)["score"], row.id))
    ranked.sort(reverse=True)
    response.headers["X-Total-Count"] = str(len(ranked))
    ids = [key for _, key in ranked[offset : offset + limit]]
    leads = {
        lead.id: lead_dict(lead)
        for lead in db.scalars(select(Lead).where(Lead.workspace == workspace, Lead.id.in_(ids)))
    }
    return [leads[key] for key in ids if key in leads]


@app.post("/api/leads", status_code=201)
def create_lead(payload: LeadCreate, request: Request, db: DB):
    stamp = now_iso()
    user = request.state.user
    lead = Lead(
        **payload.model_dump(), workspace=user.workspace, created_at=stamp, updated_at=stamp
    )
    db.add(lead)
    db.flush()
    audit(db, user, "lead.create", lead.id)
    db.commit()
    return lead_dict(lead)


# Register static CSV paths before parameterized lead paths.
@app.post("/api/leads/import")
def import_csv(file: UploadFile, request: Request, db: DB):
    user = admin(request)
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(400, "Choose a .csv file.")
    rows = parse_csv(file.file.read(2_000_001))
    stamp = now_iso()
    db.execute(
        insert(Lead),
        [dict(row, workspace=user.workspace, created_at=stamp, updated_at=stamp) for row in rows],
    )
    audit(db, user, "lead.import")
    db.commit()
    return {"imported": len(rows)}


@app.get("/api/leads/export.csv")
def export_csv(request: Request, db: DB):
    user = admin(request)
    audit(db, user, "lead.export")
    db.commit()
    stmt = (
        select(Lead)
        .filter_by(workspace=user.workspace)
        .order_by(Lead.id)
        .execution_options(yield_per=200)
    )
    return StreamingResponse(
        export_rows(db.scalars(stmt)),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="lead-reviver-leads.csv"'},
    )


@app.get("/api/leads/{lead_id}")
def read_lead(lead_id: int, request: Request, db: DB):
    return lead_dict(get_lead(db, request.state.user, lead_id))


@app.patch("/api/leads/{lead_id}")
def update_lead(lead_id: int, payload: LeadUpdate, request: Request, db: DB):
    user = request.state.user
    lead = get_lead(db, user, lead_id, lock=True)
    if request.headers.get("if-match", lead.updated_at).strip('"') != lead.updated_at:
        raise HTTPException(409, "The lead changed. Refresh and review before saving.")
    changes = payload.model_dump(exclude_unset=True)
    if user.role != "admin" and (
        (lead.opted_out and changes.get("opted_out") is False)
        or (lead.status == "do_not_contact" and changes.get("status", lead.status) != lead.status)
    ):
        raise HTTPException(403, "Only an administrator may restore contact permission.")
    for key, value in changes.items():
        setattr(lead, key, value)
    if changes:
        lead.updated_at = now_iso()
        audit(db, user, "lead.update", lead.id)
        db.commit()
    return lead_dict(lead)


@app.delete("/api/leads/{lead_id}", status_code=204)
def delete_lead(lead_id: int, request: Request, db: DB):
    user = admin(request)
    db.delete(get_lead(db, user, lead_id))
    audit(db, user, "lead.delete", lead_id)
    db.commit()


@app.post("/api/leads/{lead_id}/draft")
def draft_revival(lead_id: int, payload: DraftRequest, request: Request, db: DB):
    return create_draft(db, request.state.user, lead_id, payload)


@app.get("/api/leads/{lead_id}/drafts")
def drafts(
    lead_id: int,
    request: Request,
    db: DB,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
):
    get_lead(db, request.state.user, lead_id)
    return [
        draft_dict(row)
        for row in db.scalars(
            select(Draft)
            .filter_by(lead_id=lead_id)
            .order_by(Draft.id.desc())
            .offset(offset)
            .limit(limit)
        )
    ]


@app.delete("/api/leads/{lead_id}/drafts/{draft_id}", status_code=204)
def discard_draft(lead_id: int, draft_id: int, request: Request, db: DB):
    user = admin(request)
    get_lead(db, user, lead_id)
    deleted = db.execute(delete(Draft).filter_by(id=draft_id, lead_id=lead_id))
    if not deleted.rowcount:
        raise HTTPException(404, "Draft not found.")
    audit(db, user, "draft.delete", draft_id)
    db.commit()


def document_dict(doc, count):
    return {
        "id": doc.id,
        "title": doc.title,
        "source": doc.source,
        "created_at": doc.created_at,
        "chunk_count": count,
        "embedding_model": doc.embedding_model,
    }


@app.post("/api/knowledge", status_code=201)
def create_knowledge(payload: KnowledgeCreate, request: Request, db: DB):
    user = admin(request)
    try:
        doc = index_document(
            db,
            **payload.model_dump(exclude={"semantic"}),
            workspace=user.workspace,
            api_key=embedding_key(db, user, payload.semantic),
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    audit(db, user, "knowledge.create", doc.id)
    db.commit()
    return document_dict(doc, len(doc.chunks))


@app.get("/api/knowledge")
def list_knowledge(
    request: Request, db: DB, offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=200)
):
    stmt = (
        select(KnowledgeDocument, func.count(KnowledgeChunk.id))
        .outerjoin(KnowledgeChunk)
        .where(KnowledgeDocument.workspace == request.state.user.workspace)
        .group_by(KnowledgeDocument.id)
        .order_by(KnowledgeDocument.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return [document_dict(doc, count) for doc, count in db.execute(stmt)]


@app.get("/api/knowledge/search")
def search_knowledge_endpoint(
    request: Request,
    db: DB,
    q: str = Query(min_length=2, max_length=1000, pattern=r"^[^\x00]*$"),
    limit: int = Query(3, ge=1, le=10),
    semantic: bool = False,
):
    user = request.state.user
    if semantic and user.role == "viewer":
        raise HTTPException(403, "Semantic search requires editor access.")
    return search_knowledge(
        db, q, api_key=embedding_key(db, user, semantic), limit=limit, workspace=user.workspace
    )


@app.delete("/api/knowledge/{document_id}", status_code=204)
def delete_knowledge_document(document_id: int, request: Request, db: DB):
    user = admin(request)
    deleted = db.execute(
        delete(KnowledgeDocument).filter_by(id=document_id, workspace=user.workspace)
    )
    if not deleted.rowcount:
        raise HTTPException(404, "Document not found.")
    audit(db, user, "knowledge.delete", document_id)
    db.commit()
