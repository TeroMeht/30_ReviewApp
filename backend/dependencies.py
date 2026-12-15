from typing import AsyncGenerator
from fastapi import HTTPException, Request
import asyncpg
import asyncio
import logging

from data_sources.ib._client import IBSource, connect as ib_connect
logger = logging.getLogger(__name__)
_ib_lock = asyncio.Lock()

async def get_connected_ib_source(request: Request) -> IBSource:
    """Return the IBSource, connecting on first use (or after a drop)."""
    source: IBSource = request.app.state.ib_source
    if source.ib.isConnected():
        return source

    async with _ib_lock:                      # double-clicks connect only once
        if source.ib.isConnected():
            return source
        try:
            await asyncio.wait_for(ib_connect(source), timeout=15)
        except Exception as e:
            logger.warning("IB connect failed: %r", e)
            raise HTTPException(
                status_code=503,
                detail=(
                    f"Could not connect to IB Gateway "
                    f"({source.host}:{source.port}, clientId={source.client_id}): {e!r}"
                ),
            )
    return source

async def get_db_conn(
    request: Request,
) -> AsyncGenerator[asyncpg.Connection, None]:
    """Yield a pooled asyncpg connection scoped to the request."""
    pool: asyncpg.Pool = request.app.state.db_pool
    async with pool.acquire() as conn:
        yield conn


def get_db_pool(request: Request) -> asyncpg.Pool:
    """Return the shared asyncpg pool (for spawning long-running background tasks)."""
    return request.app.state.db_pool
