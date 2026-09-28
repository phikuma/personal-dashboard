from logging.config import fileConfig

from alembic import context
from app import models  # noqa: F401
from app.core.config import config as app_config
from app.core.db import Base, make_engine

config = context.config
if config.config_file_name:
    fileConfig(config.config_file_name)
target_metadata = Base.metadata


def render_item(type_, obj, autogen_context):
    if type_ == "type" and obj.__class__.__name__ == "UTCDateTime":
        autogen_context.imports.add("from app.core.types import UTCDateTime")
        return "UTCDateTime()"
    return False


def run_migrations_offline():
    context.configure(
        url=app_config.db_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
        render_item=render_item,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    if app_config.database_url is None:
        app_config.data_dir.mkdir(parents=True, exist_ok=True)
    engine = make_engine(app_config.db_url)
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,
            render_item=render_item,
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
