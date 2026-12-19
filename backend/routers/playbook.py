from datetime import date, datetime, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query,HTTPException

from dependencies import get_db_conn
from core.config import settings
from schemas.api_schemas import (
    PlaybookGalleryResponse,
)

import logging
logger = logging.getLogger(__name__)
from db.playbook import fetch_playbook_trades


router = APIRouter(
    prefix="/api/playbook",
    tags=["Playbook"],
)


def _window_start(weeks: Optional[int]) -> Optional[date]:
    """Convert a weeks window to a Helsinki-local Monday cutoff date.

    weeks=1 → this week's Monday (i.e. "this week").
    """
    if weeks is None:
        return None
    today_local = datetime.now(ZoneInfo(settings.TIMEZONE)).date()
    this_monday = today_local - timedelta(days=today_local.weekday())
    return this_monday - timedelta(weeks=weeks - 1)


@router.get("/trades", response_model=PlaybookGalleryResponse)
async def list_playbook_trades(
    setup: Optional[list[str]] = Query(
        None, description="Setup labels to include (repeatable). Omit for all.",
    ),
    rating: Optional[list[str]] = Query(
        None, description="Ratings (trades.category) to include (repeatable). Omit for all.",
    ),
    weeks: Optional[int] = Query(
        None, ge=1, le=520,
        description="Window in weeks (1 = this week); omit for all time.",
    ),
    db_conn=Depends(get_db_conn),
) -> PlaybookGalleryResponse:
    try:
        trades = await fetch_playbook_trades(
            db_conn,
            setups=setup,
            ratings=rating,
            since=_window_start(weeks),
            timezone=settings.TIMEZONE,
        )
    except Exception as e:
        logger.exception("Failed to list playbook trades")
        raise HTTPException(status_code=500, detail=f"Failed to list playbook trades: {e}")

    logger.info(
        "playbook trades listed | setup=%s rating=%s weeks=%s count=%d",
        setup, rating, "all" if weeks is None else weeks, len(trades),
    )
    return PlaybookGalleryResponse(weeks=weeks, trades=trades)
