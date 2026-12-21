from datetime import UTC, datetime
from time import monotonic

from fastapi import HTTPException
from sqlalchemy import select

from app import providers as ai
from app.access import audit
from app.models import Draft, Lead
from app.rag import search_knowledge
from app.rules import INACTIVE


def get_lead(db, user, lead_id, *, lock=False):
    stmt = select(Lead).filter_by(id=lead_id, workspace=user.workspace)
    if lock:
        stmt = stmt.with_for_update()
    lead = db.scalar(stmt.execution_options(populate_existing=True))
    if not lead:
        raise HTTPException(404, "Lead not found.")
    return lead


def permitted(lead, version=None):
    if lead.opted_out or lead.status in INACTIVE:
        raise HTTPException(409, "Contact is blocked or the lead is closed.")
    if version and lead.updated_at != version:
        raise HTTPException(409, "The lead changed. Refresh before drafting.")


def embedding_key(db, user, semantic):
    if not semantic:
        return None
    _, credentials = ai.lookup(db, user, "gemini")
    if not credentials:
        raise HTTPException(503, "Configure Gemini for semantic retrieval or use keyword search.")
    return credentials.unpack("gemini")[0]


def draft_dict(row):
    return {
        **{
            name: getattr(row, name)
            for name in (
                "id",
                "lead_id",
                "channel",
                "subject",
                "body",
                "provider",
                "model",
                "attempts",
                "created_at",
                "knowledge_sources",
            )
        },
        "sent": False,
    }


def create_draft(db, user, lead_id, request):
    lead = get_lead(db, user, lead_id)
    permitted(lead)
    version = lead.updated_at
    primary = request.provider
    if primary == "local" and (request.semantic or request.allow_fallback):
        raise HTTPException(422, "Local drafting does not contact external services.")
    if primary == "local" and request.use_draft_history:
        raise HTTPException(422, "Draft history is available for AI drafting only.")
    route = {}
    if primary != "local":
        for name in [primary, *(ai.backups() if request.allow_fallback else [])]:
            _, credential = ai.lookup(db, user, name)
            if credential:
                route[name] = credential
            elif name == primary:
                raise HTTPException(503, "Configure the selected provider or choose Local.")
    query = " ".join(filter(None, (request.goal, lead.notes, request.extra_context, lead.company)))
    refs = search_knowledge(
        db, query, workspace=user.workspace, api_key=embedding_key(db, user, request.semantic)
    )
    data = {
        "channel": request.channel,
        "goal": request.goal,
        "tone": request.tone,
        "notes": lead.notes,
        "name": lead.name,
        "company": lead.company,
        "stage": lead.status,
        "last_contact": lead.last_contact_at,
        "context": request.extra_context,
        "references": [{"title": r["title"], "passage": r["content"]} for r in refs],
    }

    if request.use_draft_history:
        # The lead has already been authorized. Retain only wording, never the
        # previous knowledge snapshots, destinations, credentials or provider state.
        previous = db.scalars(
            select(Draft)
            .filter_by(lead_id=lead.id, channel=request.channel)
            .order_by(Draft.id.desc())
            .limit(3)
        ).all()
        data["unsent_drafts"] = [
            {"subject": item.subject[:160], "body": item.body[:800]} for item in reversed(previous)
        ]

    attempts = []
    chosen, model = "local", "template-v1"
    if primary == "local":
        message = ai.local_message(lead, request, refs)
    else:
        deadline = monotonic() + 60
        failure = "No provider available."
        for name, credential in route.items():
            remaining = deadline - monotonic()
            if remaining <= 0:
                break
            permitted(get_lead(db, user, lead_id), version)
            audit(db, user, "draft.request." + name, lead_id)
            db.commit()  # release the connection during the upstream call
            attempts.append(name)
            try:
                message = ai.generate(name, credential, data, seconds=min(15, remaining))
                chosen, model = name, ai.model(name)
                break
            except ai.Unavailable as error:
                failure = str(error)
        if chosen == "local":
            raise HTTPException(502, f"No draft saved. Tried {', '.join(attempts)}. {failure}")

    # Do not save a stale result if a contact opted out while the model ran.
    permitted(get_lead(db, user, lead_id, lock=True), version)
    draft = Draft(
        lead_id=lead_id,
        channel=request.channel,
        subject=message.subject,
        body=message.body,
        provider=chosen,
        model=model,
        attempts=attempts,
        knowledge_sources=refs,
        created_at=datetime.now(UTC).isoformat(),
    )
    db.add(draft)
    db.flush()
    audit(db, user, "draft.create", draft.id)
    db.commit()
    return draft_dict(draft)
