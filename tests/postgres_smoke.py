"""Run inside the app container or with DATABASE_URL set to a migrated test DB."""

from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.orm import Session

from app import rag
from app.database import engine_for_url, get_database_url, initialize_database


def check():
    url = get_database_url()
    initialize_database(url)
    engine = engine_for_url(url)
    assert engine.dialect.name == "postgresql"
    rag.embed_text = lambda *_: [1.0] + [0.0] * 767
    workspace = uuid4().hex
    with Session(engine) as db:
        assert (
            db.scalar(
                text(
                    "SELECT count(*) FROM pg_indexes WHERE indexname='ix_knowledge_chunks_embedding_hnsw'"
                )
            )
            == 1
        )
        assert not db.scalar(text("SELECT rolsuper FROM pg_roles WHERE rolname=current_user"))
        rag.index_document(
            db,
            title="Reference",
            source="approved",
            content="Fictional product guide.",
            api_key="test",
            workspace=workspace,
        )
        hits = rag.search_knowledge(db, "unrelated", api_key="test", workspace=workspace)
        assert hits[0]["method"] == "cosine" and hits[0]["score"] == 1
        assert not rag.search_knowledge(db, "unrelated", api_key="test", workspace=uuid4().hex)
        db.rollback()
    print("Verified pgvector ranking, workspace isolation, index and non-superuser runtime.")


if __name__ == "__main__":
    check()
