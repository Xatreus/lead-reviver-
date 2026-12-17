"""Provision only the dedicated Compose database, never an external instance."""

import os

from alembic import command
from alembic.config import Config
from psycopg import sql

from app.database import engine_for_url, get_database_url


def provision():
    password = os.environ["APP_DB_PASSWORD"]
    if (
        len(password) < 24
        or len(os.environ["POSTGRES_PASSWORD"]) < 24
        or password == os.environ["POSTGRES_PASSWORD"]
    ):
        raise RuntimeError("Generate distinct database passwords of at least 24 characters.")
    command.upgrade(Config("alembic.ini"), "head")
    with engine_for_url(get_database_url()).begin() as conn:
        with conn.connection.driver_connection.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_roles WHERE rolname='reviver_api'")
            if not cur.fetchone():
                cur.execute("CREATE ROLE reviver_api LOGIN")
            cur.execute(sql.SQL("ALTER ROLE reviver_api PASSWORD {}").format(sql.Literal(password)))
            cur.execute("GRANT USAGE ON SCHEMA public TO reviver_api")
            cur.execute(
                "GRANT SELECT, INSERT, UPDATE, DELETE ON leads,drafts,credentials,knowledge_documents,knowledge_chunks TO reviver_api"
            )
            cur.execute("GRANT SELECT, INSERT ON audit_events TO reviver_api")
            cur.execute("GRANT SELECT ON alembic_version TO reviver_api")
            cur.execute("GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO reviver_api")


if __name__ == "__main__":
    provision()
