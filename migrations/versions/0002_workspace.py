"""Preserve existing data in the default workspace."""

import sqlalchemy as sa
from alembic import op

revision = "0002_workspace"
down_revision = "0001_initial_schema"


def upgrade():
    for name in ("leads", "knowledge_documents"):
        op.add_column(
            name, sa.Column("workspace", sa.String(64), nullable=False, server_default="default")
        )
        op.create_index(f"ix_{name}_workspace", name, ["workspace"])
    op.add_column("knowledge_documents", sa.Column("embedding_model", sa.String(160)))
    # Existing v0.2 documents used the default Gemini embedding space.
    op.execute("UPDATE knowledge_documents SET embedding_model = 'gemini-embedding-2'")
    for column, kind, default in (
        ("provider", sa.String(32), "gemini"),
        ("model", sa.String(160), ""),
        ("knowledge_sources", sa.JSON(), "[]"),
        ("attempts", sa.JSON(), "[]"),
    ):
        op.add_column("drafts", sa.Column(column, kind, nullable=False, server_default=default))
    op.create_table(
        "credentials",
        sa.Column("workspace", sa.String(64), primary_key=True),
        sa.Column("provider", sa.String(32), primary_key=True),
        sa.Column("ciphertext", sa.Text(), nullable=False),
    )
    op.create_table(
        "audit_events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("workspace", sa.String(64), nullable=False),
        sa.Column("actor", sa.String(32), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("resource_id", sa.Integer),
        sa.Column("created_at", sa.String(64), nullable=False),
    )
    op.create_index("ix_audit_events_workspace", "audit_events", ["workspace"])


def downgrade():
    conn = op.get_bind()
    for name in ("leads", "knowledge_documents"):
        if conn.scalar(sa.text(f"SELECT count(*) FROM {name} WHERE workspace <> 'default'")):
            raise RuntimeError("Cannot combine workspaces. Restore a pre-upgrade backup instead.")
    op.drop_table("audit_events")
    op.drop_table("credentials")
    for column in ("provider", "model", "knowledge_sources", "attempts"):
        op.drop_column("drafts", column)
    op.drop_column("knowledge_documents", "embedding_model")
    for name in ("leads", "knowledge_documents"):
        op.drop_index(f"ix_{name}_workspace", table_name=name)
        op.drop_column(name, "workspace")
