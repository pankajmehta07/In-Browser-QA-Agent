import os
import psycopg
from psycopg.conninfo import make_conninfo
from psycopg_pool import AsyncConnectionPool
from utils.logger import log_info, log_success, log_error

_pool: AsyncConnectionPool | None = None


def _build_conninfo() -> str:
    options = {
        'host': os.environ.get('DB_HOST', 'localhost'),
        'port': os.environ.get('DB_PORT', '5432'),
        'dbname': os.environ.get('DB_NAME', 'qa_agent'),
        'user': os.environ.get('DB_USER', 'qa_user'),
        'password': os.environ.get('DB_PASSWORD', ''),
    }
    for name, key in (('DB_SSLMODE', 'sslmode'), ('DB_SSLROOTCERT', 'sslrootcert')):
        if os.environ.get(name): options[key] = os.environ[name]
    return make_conninfo(**options)


async def get_pool() -> AsyncConnectionPool:
    global _pool

    if _pool is None:
        log_info("Initializing database connection pool...")
        _pool = AsyncConnectionPool(
            conninfo=_build_conninfo(),
            min_size=1,
            max_size=5,
            open=False,
        )
        await _pool.open()
        log_success("Database connection pool ready.")

    return _pool


async def close_pool():
    global _pool

    if _pool:
        await _pool.close()
        _pool = None
        log_info("Database connection pool closed.")
