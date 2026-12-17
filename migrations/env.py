from alembic import context
from dotenv import load_dotenv

from app import models  # noqa: F401
from app.database import Base, engine_for_url, get_database_url

load_dotenv()
config = context.config


def run(connection):
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        if connection.dialect.name == "postgresql":
            connection.exec_driver_sql("CREATE EXTENSION IF NOT EXISTS vector")
        context.run_migrations()


if context.is_offline_mode():
    context.configure(url=get_database_url(), target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
elif "connection" in config.attributes:
    run(config.attributes["connection"])
else:
    with engine_for_url(get_database_url()).connect() as connection:
        run(connection)
