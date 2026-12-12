import asyncio
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context

from app.helper.Config import settings
from app.models.Base import Base

# Alembic Config object
config = context.config

# Override sqlalchemy.url from environment
config.set_main_option(
    "sqlalchemy.url",
    f"mysql+asyncmy://{settings.DB_USER}:{settings.DB_PASSWORD}"
    f"@{settings.DB_HOST}:{settings.DB_PORT}/{settings.DB_NAME}"
)

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Import all models so Alembic can detect schema changes
import app.models.UserModel                     # noqa: F401
import app.models.PortfolioModel                # noqa: F401
import app.models.SubscriptionModel             # noqa: F401
import app.models.SubscriptionBillingEventModel # noqa: F401
import app.models.TradeModel                    # noqa: F401
import app.models.BrokerageModel                # noqa: F401
import app.models.AdminModel                    # noqa: F401
import app.models.OrderModel                    # noqa: F401
import app.models.CongressModel                 # noqa: F401
import app.models.Sec13fModel                   # noqa: F401
import app.models.PerformanceModel              # noqa: F401
import app.models.TickerLogoModel               # noqa: F401

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection):
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
