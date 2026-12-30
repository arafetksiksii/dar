from uuid import uuid4

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from dar_api.core import registry  # noqa: F401  # every table must be mapped before any session flushes
from dar_api.core.config import get_settings

# One engine per process; pool_pre_ping survives Neon suspending an idle database.
# No statement caches and unique statement names: Neon's pooler (PgBouncer, transaction mode)
# hands each transaction any server, where a cached plan or a reused name breaks.
engine = create_async_engine(
    get_settings().database_url,
    pool_pre_ping=True,
    connect_args={
        "statement_cache_size": 0,
        "prepared_statement_cache_size": 0,
        "prepared_statement_name_func": lambda: f"__asyncpg_{uuid4()}__",
    },
)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)
