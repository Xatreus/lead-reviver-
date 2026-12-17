import math
import re
from datetime import UTC, datetime
from heapq import nlargest

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import KnowledgeChunk, KnowledgeDocument
from app.providers import Unavailable, post

EMBEDDING_MODEL = "gemini-embedding-2"
EMBEDDING_DIMENSIONS = 768


def split_text(text: str, chunk_size: int = 900, overlap: int = 120) -> list[str]:
    if not 0 <= overlap < chunk_size:
        raise ValueError("Invalid chunk overlap.")
    text = " ".join(text.split())
    chunks = []
    while text:
        chunks.append(text[:chunk_size])
        if len(text) <= chunk_size:
            break
        text = text[chunk_size - overlap :]
    return chunks


def embed_batch(texts, api_key, query=False):
    model = "models/" + EMBEDDING_MODEL
    url = f"https://generativelanguage.googleapis.com/v1beta/{model}:batchEmbedContents"
    requests = []
    for text in texts:
        prompt = f"task: search result | query: {text}" if query else f"title: none | text: {text}"
        requests.append(
            {
                "model": model,
                "content": {"parts": [{"text": prompt}]},
                "outputDimensionality": EMBEDDING_DIMENSIONS,
            }
        )
    response = post(
        url, {"x-goog-api-key": api_key}, {"requests": requests}, seconds=25, max_bytes=2_200_000
    )
    try:
        vectors = [row["values"] for row in response["embeddings"]]
        if len(vectors) != len(texts):
            raise ValueError
        for vector in vectors:
            if (
                len(vector) != EMBEDDING_DIMENSIONS
                or not all(math.isfinite(x) and abs(x) <= 1e6 for x in vector)
                or not any(vector)
            ):
                raise ValueError
        return vectors
    except (KeyError, TypeError, ValueError, OverflowError):
        raise Unavailable("Invalid embedding response.") from None


def embed_text(text, api_key, task_type):
    return embed_batch([text], api_key, task_type == "RETRIEVAL_QUERY")[0]


def cosine_similarity(left, right):
    numerator = sum(a * b for a, b in zip(left, right, strict=True))
    norm = math.sqrt(sum(v * v for v in left) * sum(v * v for v in right))
    return float(numerator / norm) if norm else 0.0


def index_document(
    session: Session, *, title, content, source, api_key=None, created_at=None, workspace="default"
):
    chunks = split_text(content)
    if not chunks:
        raise ValueError("Document content must not be empty.")
    vectors = [None] * len(chunks)
    if api_key:
        if len(chunks) > 100:
            raise ValueError(
                "Split this document into smaller parts for semantic indexing (100 chunks per document)."
            )
        vectors = (
            [embed_text(chunks[0], api_key, "RETRIEVAL_DOCUMENT")]
            if len(chunks) == 1
            else embed_batch(chunks, api_key)
        )
    document = KnowledgeDocument(
        title=title,
        source=source,
        workspace=workspace,
        embedding_model=EMBEDDING_MODEL if api_key else None,
        created_at=created_at or datetime.now(UTC).isoformat(),
    )
    document.chunks = [
        KnowledgeChunk(chunk_index=i, content=chunk, embedding=vectors[i])
        for i, chunk in enumerate(chunks)
    ]
    session.add(document)
    session.flush()
    return document


STOP = set(
    "the this that and are was for you our with can will have has how what when does would could from follow still interested interest conversation ask they restart about next step their them your she his her who".split()
)


def terms(text):
    return set(re.findall(r"\w{3,}", text.casefold())) - STOP


def search_knowledge(session: Session, query: str, *, api_key=None, limit=3, workspace="default"):
    if not query.strip():
        return []
    doc, chunk = KnowledgeDocument, KnowledgeChunk
    base = (
        select(chunk.id, chunk.document_id, chunk.content, doc.title, doc.source)
        .join(doc)
        .where(doc.workspace == workspace)
    )
    tokens = terms(query)
    found = {}

    def add(row, score, method):
        if score > 0 and score > found.get(row.id, {}).get("score", 0):
            found[row.id] = {
                "document_id": row.document_id,
                "chunk_id": row.id,
                "title": row.title,
                "source": row.source,
                "content": row.content,
                "score": round(float(score), 4),
                "method": method,
            }

    def keyword_candidates():
        for row in session.execute(base.execution_options(yield_per=200)):
            common = tokens & terms(row.title + " " + row.content)
            if common:
                yield len(common) / len(tokens), -row.id, row

    if tokens:
        for score, _, row in nlargest(limit, keyword_candidates()):
            add(row, score, "keyword")
    if api_key:
        semantic = base.where(doc.embedding_model == EMBEDDING_MODEL, chunk.embedding.is_not(None))
        if session.execute(semantic.limit(1)).first():
            vector = embed_text(query[:4000], api_key, "RETRIEVAL_QUERY")
            if session.get_bind().dialect.name == "postgresql":
                distance = chunk.embedding.cosine_distance(vector)
                for row in session.execute(
                    semantic.add_columns(distance.label("distance")).order_by(distance).limit(limit)
                ):
                    add(row, 1 - row.distance, "cosine")
            else:
                rows = session.execute(
                    semantic.add_columns(chunk.embedding).execution_options(yield_per=50)
                )
                candidates = (
                    (cosine_similarity(row.embedding, vector), -row.id, row) for row in rows
                )
                for score, _, row in nlargest(limit, candidates):
                    add(row, score, "cosine")
    return sorted(found.values(), key=lambda r: (-r["score"], r["chunk_id"]))[:limit]
