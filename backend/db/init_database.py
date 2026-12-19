import asyncpg
import logging
logger = logging.getLogger(__name__)

from urllib.parse import urlsplit, urlunsplit


def _quote_ident(name: str) -> str:
    """Quote a Postgres identifier (a DB name can't be a $1 parameter)."""
    return '"' + name.replace('"', '""') + '"'

# Decide which database to connect to for administrative tasks (e.g. CREATE DATABASE).
def split_dsn(dsn: str, maintenance_db: str="postgres") -> tuple[str, str]:
    """Return (dsn pointing at the maintenance DB, target database name)."""
    parts = urlsplit(dsn)
    db_name = parts.path.lstrip("/")
    if not db_name:
        raise ValueError("DATABASE_URL has no database name")
    admin_dsn = urlunsplit(parts._replace(path=f"/{maintenance_db}"))
    return admin_dsn, db_name


async def create_database(db_conn: asyncpg.Connection, db_name: str) -> bool:
    """
    Create ``db_name`` if it doesn't exist. Idempotent.

    ``db_conn`` must be connected to a maintenance database (e.g. ``postgres``),
    not to ``db_name`` itself. Returns True if created, False if it already existed.
    """
    exists = await db_conn.fetchval(
        "SELECT EXISTS (SELECT 1 FROM pg_database WHERE datname = $1)",
        db_name,
    )
    if exists:
        logger.info("Database %s already exists, skipping creation", db_name)
        return False

    try:
        await db_conn.execute(f"CREATE DATABASE {_quote_ident(db_name)}")
    except asyncpg.DuplicateDatabaseError:
        logger.info("Database %s was created concurrently, skipping", db_name)
        return False

    logger.info("Database %s created successfully", db_name)
    return True