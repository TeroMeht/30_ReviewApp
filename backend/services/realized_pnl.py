"""
Realised P/L per trade, FIFO-matched across days.

Why not plain cash flow?
    SUM(-quantity * tradeprice) only equals realised P/L when the trade is
    flat at the end of the day. Buy 18 GEV, sell 9 at +$30 -> cash flow
    is about -9 * price (a big "loss"), while realised P/L is +$270.

How it works:
    For every symbol involved, walk ALL executions of that symbol in time
    order and keep a FIFO queue of open lots. When an execution reduces
    the position, P/L for the closed quantity is
        closed_qty * (exit_price - entry_price) * side
    and is credited to the trade (trade_fk) of the CLOSING execution.
    So a position opened Monday and partly closed Tuesday shows its
    realised P/L on Tuesday's trade.

Commissions:
    Every commission paid on a trade's own executions is added to that
    trade's realised P/L (ibcommission is stored negative). Opening
    commission on a part still held is therefore booked on the entry day.

quantity is signed: BUY +N, SELL -N.
"""

from __future__ import annotations

from collections import defaultdict, deque
from decimal import Decimal
from typing import Iterable, Optional

import asyncpg


async def compute_realized_pnl_by_trade(
    db_conn: asyncpg.Connection,
    tradeids: Iterable[int],
) -> dict[int, Optional[Decimal]]:
    """Return {tradeid: realised P/L (Decimal) or None if no executions}."""
    tradeids = list({int(t) for t in tradeids})
    if not tradeids:
        return {}

    # Symbols involved, then the full execution history of those symbols
    # (needed so positions carried in from earlier days have a cost basis).
    rows = await db_conn.fetch(
        """
        SELECT e.trade_fk, e.symbol, e.datetime, e.tradeid,
               e.quantity, e.tradeprice, e.ibcommission
        FROM   executions e
        WHERE  e.symbol IN (
                   SELECT symbol FROM trades WHERE tradeid = ANY($1::int[])
               )
        ORDER BY e.symbol, e.datetime ASC, e.tradeid ASC
        """,
        tradeids,
    )

    wanted = set(tradeids)
    pnl: dict[int, Decimal] = {}
    lots: dict[str, deque] = defaultdict(deque)  # symbol -> deque[[qty, price]]

    for r in rows:
        sym = r["symbol"]
        qty = int(r["quantity"])
        price = Decimal(r["tradeprice"])
        comm = Decimal(r["ibcommission"] or 0)
        tfk = r["trade_fk"]

        realized = Decimal(0)
        queue = lots[sym]
        remaining = qty

        # Close against opposite-side lots (FIFO).
        while remaining != 0 and queue and (queue[0][0] > 0) != (remaining > 0):
            lot = queue[0]
            closed = min(abs(remaining), abs(lot[0]))
            side = 1 if lot[0] > 0 else -1          # +1 long lot, -1 short lot
            realized += Decimal(closed) * (price - lot[1]) * side
            lot[0] -= closed * side
            remaining += closed * side
            if lot[0] == 0:
                queue.popleft()

        # Anything left opens (or adds to) a position at this price.
        if remaining != 0:
            queue.append([remaining, price])

        if tfk is not None and tfk in wanted:
            pnl[tfk] = pnl.get(tfk, Decimal(0)) + realized + comm

    return {tid: pnl.get(tid) for tid in tradeids}
