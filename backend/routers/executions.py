from fastapi import APIRouter, HTTPException, Depends
from typing import List
from services.ib_flex import fetch_executions_from_ib
from db.executions import (
    insert_executions,
    fetch_executions_for_trade,
)

import logging
logger = logging.getLogger(__name__)

from schemas.api_schemas import Execution
from dependencies import get_db_conn

router = APIRouter(
    prefix="/api/executions",
    tags=["Flex query"]
)


@router.get("/{tradeid}/executions", response_model=list[Execution])
async def list_trade_executions(tradeid: int, db_conn=Depends(get_db_conn)):
    """All executions linked to this trade, ordered by fill time."""
    try:
        return await fetch_executions_for_trade(db_conn, tradeid)
    except Exception as e:
        logger.exception("Failed to list executions for tradeid=%d", tradeid)
        raise HTTPException(status_code=500, detail=f"Failed to fetch executions: {e}")


@router.get("/ib", response_model=List[Execution])
async def update_my_db_from_flex_executions_data(db_conn=Depends(get_db_conn)):
    """
    Fetch executions from IBKR via the Flex Web Service. This will fetch execution data 
    starting from year first day of the current year, so it should be used periodically to keep the DB in sync with IBKR.
    """
    try:
        executions = await fetch_executions_from_ib()

    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to fetch executions from IB Flex: {e}",
        )
    try:
        return await insert_executions(db_conn, executions)
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to persist IB executions: {e}",
        )






