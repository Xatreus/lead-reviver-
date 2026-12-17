from alembic import command
from alembic.config import Config
from sqlalchemy import text

from app.database import engine_for_url, initialize_database
from app.setup_env import create


def test_upgrade_unversioned_sqlite(tmp_path):
    url = "sqlite:///" + str(tmp_path / "legacy.db")
    engine = engine_for_url(url)
    with engine.begin() as conn:
        cfg = Config("alembic.ini")
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0001_initial_schema")
        conn.execute(
            text(
                "INSERT INTO leads (name,created_at,updated_at) VALUES ('Taylor','2026-01-01','2026-01-01')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO drafts (lead_id,channel,body,created_at) VALUES (1,'sms','Hi','2026-01-01')"
            )
        )
        conn.execute(text("DROP TABLE alembic_version"))
    initialize_database(url)
    initialize_database(url)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT name,workspace FROM leads")).one() == ("Taylor", "default")
        assert conn.execute(text("SELECT body,provider FROM drafts")).one() == ("Hi", "gemini")
    engine.dispose()


def test_private_configuration_is_never_overwritten(tmp_path):
    import pytest

    target = tmp_path / "prod.env"
    create(target)
    data = target.read_text()
    assert "default:admin:" in data and "POSTGRES_PASSWORD=\n" not in data
    with pytest.raises(FileExistsError):
        create(target)
    assert target.read_text() == data
