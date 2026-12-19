import asyncpg

import logging
logger = logging.getLogger(__name__)
from datetime import date
from typing import Optional

from schemas.api_schemas import PlaybookGalleryTrade





async def create_playbook_table(db_conn: asyncpg.Connection) -> None:
    """Create the setup_playbook table. Idempotent.

    Forward-compatible ALTER TABLE block lets us add new structured
    fields later (e.g. an ``r_multiple_target`` or ``filters`` column)
    without breaking existing deployments. Pattern matches db/trades.py.
    """
    exists = await db_conn.fetchval("""
        SELECT EXISTS (
            SELECT 1 FROM information_schema.tables
            WHERE table_schema = 'public' AND table_name = 'setup_playbook'
        )
    """)

    if exists:
        logger.info("setup_playbook table already exists, skipping creation")
        # Reserved for future ALTER TABLE additions. Keeping the block
        # in place so adding a column is a one-line change.
        return

    await db_conn.execute("""
        CREATE TABLE setup_playbook (
            setup_label      TEXT PRIMARY KEY,
            description      TEXT NOT NULL DEFAULT '',
            entry_rules      TEXT NOT NULL DEFAULT '',
            exit_rules       TEXT NOT NULL DEFAULT '',
            common_mistakes  TEXT NOT NULL DEFAULT '',
            examples         TEXT NOT NULL DEFAULT '',
            updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    logger.info("Created setup_playbook table")



async def fetch_playbook_trades(
    db_conn: asyncpg.Connection,
    *,
    setups: Optional[list[str]] = None,
    ratings: Optional[list[str]] = None,
    since: Optional[date] = None,
    timezone: str,
) -> list[PlaybookGalleryTrade]:
    """
    Trades matching the optional setup / rating / start-date filters, newest first.
    ``since`` is compared against the trade date in ``timezone``.
    Trades without executions are included.
    """
    where = ["TRUE"]
    args: list = []

    if setups:
        args.append(setups)
        where.append(f"t.setup = ANY(${len(args)}::text[])")
    if ratings:
        args.append(ratings)
        where.append(f"t.category = ANY(${len(args)}::text[])")
    if since is not None:
        args.append(since)
        since_pos = len(args)
        args.append(timezone)
        where.append(
            f"(t.date AT TIME ZONE ${len(args)}::text)::date >= ${since_pos}::date"
        )

    rows = await db_conn.fetch(
        f"""
        SELECT t.tradeid, t.symbol, t.date, t.setup, t.category
        FROM trades t
        WHERE {" AND ".join(where)}
        ORDER BY t.date DESC, t.tradeid DESC
        """,
        *args,
    )
    return [
        PlaybookGalleryTrade(
            tradeid=r["tradeid"],
            symbol=r["symbol"],
            date=r["date"],
            setup=r["setup"],
            rating=r["category"],
        )
        for r in rows
    ]

