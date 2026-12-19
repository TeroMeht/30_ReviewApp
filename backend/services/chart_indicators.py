from datetime import date as date_cls, datetime, timedelta
from typing import Optional, Sequence
from zoneinfo import ZoneInfo

import pandas as pd

from indicators.atr        import atr_series
from indicators.candle_row import CandleRow
from indicators.ema        import ema_series
from indicators.relatr     import next_relatr
from indicators.rvol       import avg_volume_model, rvol_series
from indicators.sma        import sma_series
from indicators.vwap       import vwap_series

from helpers.speed_metrics import compute_speed_series

from schemas.api_schemas import (
    BarRow as BarRowSchema,
    IndicatorPoint,
    IndicatorSeries,
)

from core.config import settings
import logging

logger = logging.getLogger(__name__)

# ─── Chart conventions ────────────────────────────────────────────────────────

EMA_PERIOD:         int = 9
VWAP_ANCHOR_HOUR:   int = 11
VWAP_ANCHOR_MINUTE: int = 0
VWAP_ANCHOR_TZ:     str = settings.TIMEZONE
ATR_PERIOD:         int = 14
SMA200_PERIOD:      int = 200
EMA65_PERIOD:       int = 65    # 30-min chart, all bars incl. ext hours

# Frontend-styling hints (frontend is free to ignore).
EMA_COLOR:    str = "#2563eb"   # blue
VWAP_COLOR:   str = "#dc2626"   # red
SMA200_COLOR: str = "#dc2626"   # red (daily chart)
EMA65_COLOR:  str = "#2563eb"   # amber (30-min chart)
RELATR_COLOR: str = "#2563eb"   # blue (sub-pane 1)
RVOL_COLOR:   str = "#a855f7"   # purple (sub-pane 2)
SPEED_COLOR:  str = "#ea580c"   # orange (sub-pane 3)


# ─── Adapters ────────────────────────────────────────────────────────────────

def _to_candle_rows(
    bars: Sequence[BarRowSchema], symbol: str,
) -> list[CandleRow]:

    tz = ZoneInfo(VWAP_ANCHOR_TZ)
    out: list[CandleRow] = []
    for b in bars:
        ts = b.time
        local = ts if ts.tzinfo is not None else ts.replace(tzinfo=tz)
        local = local.astimezone(tz)
        out.append(CandleRow(
            symbol = symbol,
            open   = float(b.open),
            high   = float(b.high),
            low    = float(b.low),
            close  = float(b.close),
            volume = float(b.volume),
            ts     = ts,
            date   = local.date(),
            time   = local.time(),
        ))
    return out


def _candle_df(candles: Sequence[CandleRow]) -> pd.DataFrame:
    return pd.DataFrame({
        "symbol": [c.symbol for c in candles],
        "time":   [c.time   for c in candles],
        "open":   [c.open   for c in candles],
        "high":   [c.high   for c in candles],
        "low":    [c.low    for c in candles],
        "close":  [c.close  for c in candles],
        "volume": [c.volume for c in candles],
    })


def _session_anchor_date(
    ts: datetime,
    anchor_hour: int,
    anchor_minute: int,
    tz: ZoneInfo,
) -> date_cls:
    
    local = ts.astimezone(tz)
    if (local.hour, local.minute) >= (anchor_hour, anchor_minute):
        return local.date()
    return (local - timedelta(days=1)).date()


def _local_date(ts: datetime, tz: ZoneInfo) -> date_cls:
    """Calendar date of ``ts`` in ``tz`` (naive timestamps are assumed to be in ``tz``)."""
    return (ts if ts.tzinfo else ts.replace(tzinfo=tz)).astimezone(tz).date()


def _prior_day_atr(
    daily_bars: Optional[Sequence[BarRowSchema]],
    trade_day: Optional[date_cls],
    tz: ZoneInfo,
    symbol: str = "",
) -> Optional[float]:
    """
    Latest daily ATR using only bars strictly before ``trade_day``
    (no lookahead). ``None`` if there are no usable bars.
    """
    all_bars = list(daily_bars or [])
    rows = [
        (_local_date(b.time, tz), float(b.high), float(b.low), float(b.close))
        for b in all_bars
        if trade_day is None or _local_date(b.time, tz) < trade_day
    ]
    if not rows:
        logger.warning("ATR%d %s trade_day=%s: no daily bars before trade day "
                       "(%d bars supplied)", ATR_PERIOD, symbol, trade_day, len(all_bars))
        return None

    dates, high, low, close = zip(*rows)
    high, low, close = pd.Series(high), pd.Series(low), pd.Series(close)
    atr = atr_series(high, low, close, span=ATR_PERIOD).dropna()
    if atr.empty:
        logger.warning("ATR%d %s trade_day=%s: ATR empty from %d bars",
                       ATR_PERIOD, symbol, trade_day, len(rows))
        return None
    value = float(atr.iloc[-1])

    # Debug table. TR is recomputed here for display only;
    # the ATR column is the real atr_series output.
    frame = pd.DataFrame({"date": dates, "high": high, "low": low, "close": close})
    frame["tr"] = pd.concat(
        [high - low, (high - close.shift()).abs(), (low - close.shift()).abs()],
        axis=1,
    ).max(axis=1)
    frame["atr"] = atr.reindex(frame.index)

    logger.info(
        "ATR%d %s trade_day=%s used=%.4f | bars used=%d (%s .. %s), "
        "excluded (>= trade day)=%d\n%s",
        ATR_PERIOD, symbol, trade_day, value,
        len(rows), dates[0], dates[-1], len(all_bars) - len(rows),
        frame.tail(20).round(4).to_string(index=False),
    )
    return value


# ─── Public entrypoint ───────────────────────────────────────────────────────

def build_indicators(
    timeframe: str,
    bars: Sequence[BarRowSchema],
    daily_bars: Optional[Sequence[BarRowSchema]] = None,
    symbol: str = "",
) -> list[IndicatorSeries]:
    """Compute the overlay set for a given timeframe."""
    if not bars:
        return []

    candles = _to_candle_rows(bars, symbol)

    # ─── Daily chart: SMA200 only ─────────────────────────────────────────
    if timeframe == "daily":
        closes = pd.Series([c.close for c in candles])
        sma_vals = sma_series(closes, SMA200_PERIOD).tolist()
        return [
            IndicatorSeries(
                name=f"sma{SMA200_PERIOD}",
                label=f"SMA {SMA200_PERIOD}",
                color=SMA200_COLOR,
                pane=0,
                series_type="line",
                points=[
                    IndicatorPoint(time=c.ts, value=v)
                    for c, v in zip(candles, sma_vals)
                ],
            )
        ]

    # ─── 30-min chart: EMA65 on close over ALL bars ────────────────────
    if timeframe == "30min":
        closes = pd.Series([c.close for c in candles])
        ema65 = ema_series(closes, span=EMA65_PERIOD).tolist()
        return [
            IndicatorSeries(
                name=f"ema{EMA65_PERIOD}",
                label=f"EMA {EMA65_PERIOD} (close, incl. ext hours)",
                color=EMA65_COLOR,
                pane=0,
                series_type="line",
                points=[
                    IndicatorPoint(time=c.ts, value=v)
                    for c, v in zip(candles, ema65)
                ],
            )
        ]

    if timeframe != "2min":
        return []

    tz = ZoneInfo(VWAP_ANCHOR_TZ)
    df = _candle_df(candles)

    # ─── Pane 0: EMA9 -- runs over the whole 5-day slice (no reset).
    ema_vals = ema_series(df["close"], span=EMA_PERIOD).tolist()

    # ─── Pane 0: anchored VWAP -- reset per 11:00 Helsinki session by
    session_ids: list[date_cls] = [
        _session_anchor_date(c.ts, VWAP_ANCHOR_HOUR, VWAP_ANCHOR_MINUTE, tz)
        for c in candles
    ]
    df["_session"] = session_ids

    vwap_vals: list[Optional[float]] = [None] * len(candles)
    for _, g in df.groupby("_session", sort=False):
        v = vwap_series(g["open"], g["high"], g["low"], g["close"], g["volume"])
        for idx, val in zip(g.index, v.tolist()):
            vwap_vals[idx] = val

    # Fold results back onto the CandleRow slots -- same enriched-bar
    # shape 22 / 32 use downstream.
    for c, e, v in zip(candles, ema_vals, vwap_vals):
        c.ema9 = e
        c.vwap = v

    times = [c.ts for c in candles]
    series: list[IndicatorSeries] = [
        IndicatorSeries(
            name=f"ema{EMA_PERIOD}",
            label=f"EMA {EMA_PERIOD}",
            color=EMA_COLOR,
            pane=0,
            series_type="line",
            points=[
                IndicatorPoint(time=t, value=c.ema9)
                for t, c in zip(times, candles)
            ],
        ),
        IndicatorSeries(
            name="vwap",
            label=(
                f"VWAP (anchor "
                f"{VWAP_ANCHOR_HOUR:02d}:{VWAP_ANCHOR_MINUTE:02d} "
                f"{VWAP_ANCHOR_TZ})"
            ),
            color=VWAP_COLOR,
            pane=0,
            series_type="line",
            points=[
                IndicatorPoint(time=t, value=c.vwap)
                for t, c in zip(times, candles)
            ],
        ),
    ]

    # ─── Pane 1: Relatr -- (VWAP - Close) / daily ATR.
    trade_day  = session_ids[-1] if session_ids else None
    atr_scalar = _prior_day_atr(daily_bars, trade_day, tz, symbol)
    
    if atr_scalar:  # not None and > 0
        for c in candles:
            if pd.notna(c.vwap):
                c.relatr = next_relatr(c.vwap, c.close, atr_scalar)

    series.append(
        IndicatorSeries(
            name="relatr",
            label=(
                f"Relatr (ATR{ATR_PERIOD}={atr_scalar:.4f})"
                if atr_scalar is not None
                else "Relatr (no daily ATR)"
            ),
            color=RELATR_COLOR,
            pane=1,
            series_type="line",
            points=[
                IndicatorPoint(time=t, value=c.relatr)
                for t, c in zip(times, candles)
            ],
        )
    )

    # ─── Pane 2: RVOL -- 5-prior-day baseline, trade-day line only.
    trade_day = session_ids[-1] if session_ids else None
    if trade_day is not None:
        prior_mask = df["_session"] != trade_day
        trade_mask = df["_session"] == trade_day
        prior_df = df.loc[prior_mask, ["symbol", "time", "volume"]]
        trade_df = df.loc[
            trade_mask,
            ["symbol", "time", "open", "high", "low", "close", "volume"],
        ].reset_index(drop=True)
        trade_positions = [i for i, m in enumerate(trade_mask.tolist()) if m]

        if not trade_df.empty:
            # k=None matches the chart's historical behaviour (no
            # per-slot winsorization on the baseline). Every other
            # project seeds ``rvol_baseline`` via the same call.
            baseline = avg_volume_model(prior_df, k=None)
            rvol_df = rvol_series(trade_df, baseline)
            for pos, val in zip(trade_positions, rvol_df["rvol"].tolist()):
                candles[pos].rvol = val

    series.append(
        IndicatorSeries(
            name="rvol",
            label="Rvol (cum vs 5-day baseline)",
            color=RVOL_COLOR,
            pane=2,
            series_type="histogram",
            points=[
                IndicatorPoint(time=t, value=c.rvol)
                for t, c in zip(times, candles)
            ],
        )
    )

    # ─── Pane 3: Speed of move -- %/bar since the last EMA9 cross-down.
    ema9_by_time = {c.ts: c.ema9 for c in candles}
    speed_by_time = compute_speed_series(
        bars, ema9_by_time=ema9_by_time, direction="long",
    )
    series.append(
        IndicatorSeries(
            name="speed",
            label="Speed (%/bar from EMA9 cross-down)",
            color=SPEED_COLOR,
            pane=3,
            series_type="line",
            points=[
                IndicatorPoint(time=t, value=speed_by_time.get(t))
                for t in times
            ],
        )
    )

    return series
