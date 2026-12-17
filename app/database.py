import os
from functools import lru_cache
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import URL, Engine, make_url
from sqlalchemy.orm import DeclarativeBase, Session
from sqlalchemy.pool import StaticPool


class Base(DeclarativeBase):
    pass


@lru_cache(maxsize=8)
def engine_for_url(database_url: str) -> Engine:
    url = make_url(database_url)
    if url.get_backend_name() == "sqlite":
        memory = url.database in ("", None, ":memory:")
        if not memory:
            Path(url.database).parent.mkdir(parents=True, exist_ok=True)
        engine = create_engine(
            url,
            connect_args={"check_same_thread": False, "timeout": 10},
            hide_parameters=True,
            **({"poolclass": StaticPool} if memory else {}),
        )

        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection, _record):
            connection.execute("PRAGMA foreign_keys=ON")

        return engine
    return create_engine(
        url,
        pool_pre_ping=True,
        hide_parameters=True,
        pool_timeout=10,
        connect_args={"connect_timeout": 8},
    )


def get_database_url() -> str:
    if os.getenv("DB_HOST"):
        return URL.create(
            "postgresql+psycopg",
            username=os.getenv("DB_USER", "lead_reviver"),
            password=os.environ["POSTGRES_PASSWORD"],
            host=os.environ["DB_HOST"],
            database="lead_reviver",
        ).render_as_string(hide_password=False)
    return (
        os.getenv("DATABASE_URL", "").strip()
        or f"sqlite:///{os.getenv('DATABASE_PATH', './data/lead_reviver.db')}"
    )


def get_session(database_url: str):
    with Session(engine_for_url(database_url), expire_on_commit=False) as session:
        yield session


def initialize_database(database_url: str):
    from app import models  # noqa: F401

    engine = engine_for_url(database_url)
    if engine.dialect.name == "postgresql":
        # The application role does not need permission to alter the schema.
        with engine.connect() as conn:
            if conn.scalar(text("SELECT version_num FROM alembic_version")) != "0002_workspace":
                raise RuntimeError("Apply the database migrations before starting the API.")
        return

    config = Config()
    config.set_main_option(
        "script_location", str(Path(__file__).resolve().parents[1] / "migrations")
    )
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        tables = set(inspect(conn).get_table_names())
        if "leads" in tables and "alembic_version" not in tables:
            # Earlier SQLite releases used create_all without a migration marker.
            expected = {"leads", "drafts", "knowledge_documents", "knowledge_chunks"}
            if not expected <= tables or "workspace" in {
                c["name"] for c in inspect(conn).get_columns("leads")
            }:
                raise RuntimeError(
                    "Unrecognized SQLite schema. Back up and inspect before upgrading."
                )
            command.stamp(config, "0001_initial_schema")
        command.upgrade(config, "head")
