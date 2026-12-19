import asyncpg
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable, NamedTuple, Sequence

from data_sources._base import HistoryWindow   # missing before; TimeframeSpec needs it

import logging
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TimeframeSpec:
    label:  str            # e.g. "daily" -- used in logs and as URL/key
    table:  str            # PG table name
    window: HistoryWindow  # bar_size + lookback_days; end filled per fetch



# ─── Schema setup ─────────────────────────────────────────────────────────────

async def create_trade_bars_tables(db_conn: asyncpg.Connection,timeframes: Sequence[TimeframeSpec]) -> None:
    """Create one bar table per timeframe. Idempotent."""
    for tf in timeframes:
        await db_conn.execute(f"""
            CREATE TABLE IF NOT EXISTS {tf.table} (
                tradeid    INTEGER NOT NULL
                           REFERENCES trades(tradeid) ON DELETE CASCADE,
                time       TIMESTAMPTZ NOT NULL,
                open       NUMERIC(14, 4) NOT NULL,
                high       NUMERIC(14, 4) NOT NULL,
                low        NUMERIC(14, 4) NOT NULL,
                close      NUMERIC(14, 4) NOT NULL,
                volume     BIGINT NOT NULL,
                PRIMARY KEY (tradeid, time)
            )
        """)
        await db_conn.execute(f"""
            CREATE INDEX IF NOT EXISTS {tf.table}_tradeid_idx
            ON {tf.table} (tradeid)
        """)
        logger.info("Bar table ready: %s", tf.table)


# ─── Read helpers ─────────────────────────────────────────────────────────────

async def count_bars(
    db_conn: asyncpg.Connection,
    tradeid: int,
    timeframe: TimeframeSpec,
) -> int:
    """How many bar rows exist for (tradeid, timeframe)?"""
    n = await db_conn.fetchval(
        f"SELECT COUNT(*) FROM {timeframe.table} WHERE tradeid = $1",
        tradeid,
    )
    return int(n or 0)


# ─── Write helpers ────────────────────────────────────────────────────────────

class BarRow(NamedTuple):
    tradeid: int
    time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: int


async def insert_bars(db_conn: asyncpg.Connection,timeframe: TimeframeSpec,rows: Iterable[BarRow]) -> int:
    """Bulk insert bars. ON CONFLICT DO NOTHING so re-runs are safe."""
    rows_list = list(rows)
    if not rows_list:
        return 0
    await db_conn.executemany(
        f"""
        INSERT INTO {timeframe.table}
            (tradeid, time, open, high, low, close, volume)
        VALUES ($1, $2, $3, $4, $5, $6, $7)
        ON CONFLICT (tradeid, time) DO NOTHING
        """,
        rows_list,
    )
    return len(rows_list)





async def fetch_bar_counts_for_trades(
    db_conn: asyncpg.Connection,
    tradeids: list[int],
    timeframes: Sequence[TimeframeSpec],
) -> dict[int, dict[str, int]]:
    """For each tradeid, return a {timeframe_label: row_count} map."""
    out: dict[int, dict[str, int]] = {
        tid: {tf.label: 0 for tf in timeframes} for tid in tradeids
    }
    if not tradeids:
        return out
    for tf in timeframes:
        rows = await db_conn.fetch(
            f"""
            SELECT tradeid, COUNT(*) AS n
            FROM {tf.table}
            WHERE tradeid = ANY($1::int[])
            GROUP BY tradeid
            """,
            tradeids,
        )
        for r in rows:
            out[int(r["tradeid"])][tf.label] = int(r["n"])
    return out


async def find_incomplete_tradeids(
    db_conn: asyncpg.Connection,
    timeframes: Sequence[TimeframeSpec],
) -> list[int]:
    """Return tradeids missing at least one timeframe of bar data."""
    if not timeframes:
        return []
    not_exists_clauses = " OR ".join(
        f"NOT EXISTS (SELECT 1 FROM {tf.table} WHERE tradeid = t.tradeid)"
        for tf in timeframes
    )
    rows = await db_conn.fetch(f"""
        SELECT t.tradeid
        FROM trades t
        WHERE {not_exists_clauses}
        ORDER BY t.tradeid ASC
    """)
    return [int(r["tradeid"]) for r in rows]