"""
Realtime Data Pipeline
======================
Orchestrates the 3-minute live data cycle.
Responsible for:
  1. Fetching NIFTY spot / futures / options data from Zerodha
  2. Computing 250+ technical/fundamental features
  3. Inserting rows into nifty_3m_candle + master_trading_feature_table
  4. Pre-market sentiment (09:15) and EOD daily record (15:31)

MVC Role: Pipeline (Domain service, called by Graph nodes and Controller).

The LangGraph nodes call this pipeline's targeted methods:
  • compute_features_from_state(state) → Dict of feature values
  • store_candle_from_state(state)     → persists to DB
  • run_pre_market_cycle()             → fills pre_market_sentiment
  • run_end_of_day_cycle()             → fills nifty_daywise_data
"""

import sys
import os
import json
from datetime import datetime, timedelta, time as dt_time
from decimal import Decimal
from typing import Dict, List, Optional, Any

import pandas as pd
import numpy as np
import pytz
from loguru import logger

from config.settings import config
from app.services.database_service import db
from app.services.zerodha_service import zerodha_service

IST = pytz.timezone("Asia/Kolkata")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _safe(value, default=None):
    """Convert NaN/None/non-finite Decimal to safe primitive."""
    if value is None:
        return default
    try:
        if isinstance(value, float) and (value != value):  # NaN check
            return default
        if isinstance(value, Decimal):
            return float(value) if value.is_finite() else default
        return float(value)
    except (TypeError, ValueError):
        return default


def _safe_int(value, default=None):
    try:
        if value is None or (isinstance(value, float) and value != value):
            return default
        return int(float(value))
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------------
# Lightweight technical indicators (no external dependency)
# ---------------------------------------------------------------------------

def _ema(prices: list, period: int) -> Optional[float]:
    if len(prices) < period:
        return None
    k = 2.0 / (period + 1)
    e = float(prices[0])
    for p in prices[1:]:
        e = float(p) * k + e * (1 - k)
    return round(e, 2)


def _rsi(prices: list, period: int = 14) -> float:
    if len(prices) < period + 1:
        return 50.0
    diffs  = [float(prices[i]) - float(prices[i - 1]) for i in range(1, len(prices))]
    recent = diffs[-period:]
    gains  = sum(d for d in recent if d > 0)
    losses = sum(-d for d in recent if d < 0)
    avg_g  = gains / period
    avg_l  = losses / period
    if avg_l < 1e-8:
        return 100.0
    return round(100 - 100 / (1 + avg_g / avg_l), 2)


def _atr(candles: list, period: int = 14) -> float:
    if len(candles) < 2:
        return 0.0
    trs = []
    for i in range(1, len(candles)):
        h  = float(candles[i].get("high") or candles[i].get("h", 0))
        l_ = float(candles[i].get("low")  or candles[i].get("l", 0))
        pc = float(candles[i - 1].get("close") or candles[i - 1].get("c", 0))
        trs.append(max(h - l_, abs(h - pc), abs(l_ - pc)))
    recent = trs[-period:]
    return round(sum(recent) / len(recent), 2) if recent else 0.0


def _vwap(candles: list) -> Optional[float]:
    today   = datetime.now(IST).date().isoformat()
    today_c = [c for c in candles if str(c.get("candle_time") or c.get("t", "")).startswith(today)]
    if not today_c:
        return None
    pv = tv = 0.0
    for c in today_c:
        v  = float(c.get("volume") or c.get("v", 1) or 1)
        h  = float(c.get("high")   or c.get("h", 0))
        l_ = float(c.get("low")    or c.get("l", 0))
        cl = float(c.get("close")  or c.get("c", 0))
        tp = (h + l_ + cl) / 3.0
        pv += tp * v
        tv += v
    return round(pv / tv, 2) if tv else None


# ---------------------------------------------------------------------------
# Core pipeline class
# ---------------------------------------------------------------------------

class RealtimePipeline:
    """
    Realtime data pipeline.  All public methods are called from Graph nodes
    or the PipelineController.
    """

    def __init__(self):
        self.db           = db
        self.zerodha      = zerodha_service
        self.ist          = IST
        self.is_running   = False
        self._pre_market_done_date = None
        self._eod_done_date        = None

    # ── Market open check ─────────────────────────────────────────────────────

    def is_market_open(self) -> bool:
        now = datetime.now(self.ist)
        if now.weekday() >= 5:
            return False
        rows = self.db.execute_query(
            "SELECT is_holiday FROM trading_calendar WHERE trade_date = CURRENT_DATE"
        )
        if rows and rows[0].get("is_holiday"):
            return False
        open_t  = now.replace(hour=9,  minute=15, second=0, microsecond=0)
        close_t = now.replace(hour=15, minute=30, second=0, microsecond=0)
        return open_t <= now <= close_t

    # ── Feature computation (called by Graph node) ────────────────────────────

    def compute_features_from_state(self, state: dict) -> Dict[str, Any]:
        """
        Compute technical features from historical candles in state.
        Returns a feature dict (subset of master_trading_feature_table columns).
        """
        hist = state.get("historical_candles") or []
        candle = state.get("candle_data") or {}
        closes  = [float(c.get("close") or c.get("c", 0)) for c in hist]
        ctx     = state.get("market_context") or {}

        features: Dict[str, Any] = {}

        # EMAs
        features["ema_9"]  = _ema(closes[-30:], 9)
        features["ema_21"] = _ema(closes[-30:], 21)
        features["ema_50"] = _ema(closes[-60:], 50)
        features["ema_200"] = _ema(closes, 200)

        # RSI
        features["rsi_14"] = _rsi(closes[-20:])

        # ATR
        features["atr_14"] = _atr(hist[-15:])

        # VWAP
        features["vwap"] = _vwap(hist)

        # MACD
        fast = _ema(closes[-40:], 12)
        slow = _ema(closes[-40:], 26)
        if fast and slow:
            features["macd"] = round(fast - slow, 2)

        # Volume features
        vols = [float(c.get("volume") or c.get("v", 0)) for c in hist]
        if vols:
            features["volume"]         = vols[-1] if vols else 0
            features["volume_sma20"]   = round(sum(vols[-20:]) / min(len(vols), 20), 0) if vols else 0
            features["volume_ratio"]   = round(
                vols[-1] / (features["volume_sma20"] or 1), 2
            )

        # Price vs EMAs
        close = candle.get("close", 0.0)
        if close and features.get("ema_21"):
            features["price_vs_ema21"] = round((close - features["ema_21"]) / features["ema_21"] * 100, 3)

        # Gap
        features["gap_pct"] = ctx.get("gap_pct", 0.0)

        # Sentiment
        features["pre_market_sentiment_score"] = ctx.get("pre_market_sentiment_score", 0.0)

        # Candle body
        o = float(candle.get("open", 0))
        h = float(candle.get("high", 0))
        l = float(candle.get("low", 0))
        c = float(candle.get("close", 0))
        if h > l:
            features["candle_body_pct"] = round(abs(c - o) / (h - l) * 100, 1)

        return features

    # ── DB persistence (called by Graph node) ─────────────────────────────────

    def store_candle_from_state(self, state: dict) -> None:
        """Insert current candle + features into nifty_3m_candle and master table."""
        candle   = state.get("candle_data") or {}
        features = state.get("features") or {}
        signal   = state.get("signal") or {}

        if not candle.get("close"):
            logger.warning("store_candle_from_state: no close price, skipping")
            return

        try:
            self._insert_3m_candle(candle, features)
        except Exception as exc:
            logger.error(f"store_candle: nifty_3m_candle insert failed: {exc}")

        try:
            self._insert_master_feature(candle, features, signal, state.get("market_context") or {})
        except Exception as exc:
            logger.error(f"store_candle: master_feature insert failed: {exc}")

    def _insert_3m_candle(self, candle: dict, features: dict) -> None:
        q = """
            INSERT INTO nifty_3m_candle (candle_time, open, high, low, close, volume,
                                         vwap, ema_9, ema_21, rsi_14, atr_14)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (candle_time) DO UPDATE SET
                close = EXCLUDED.close,
                volume = EXCLUDED.volume
        """
        self.db.execute_command(q, (
            candle.get("candle_time"),
            _safe(candle.get("open")),
            _safe(candle.get("high")),
            _safe(candle.get("low")),
            _safe(candle.get("close")),
            _safe_int(candle.get("volume")),
            _safe(features.get("vwap")),
            _safe(features.get("ema_9")),
            _safe(features.get("ema_21")),
            _safe(features.get("rsi_14")),
            _safe(features.get("atr_14")),
        ))

    def _insert_master_feature(self, candle: dict, features: dict,
                                signal: dict, ctx: dict) -> None:
        q = """
            INSERT INTO master_trading_feature_table
                (candle_time, open_price, high_price, low_price, close_price, volume,
                 ema_9, ema_21, ema_50, rsi_14, atr_14, vwap, macd,
                 signal_direction, model_confidence, pre_market_sentiment_score,
                 gap_pct, is_expiry_day, trade_date)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, CURRENT_DATE)
            ON CONFLICT (candle_time) DO NOTHING
        """
        self.db.execute_command(q, (
            candle.get("candle_time"),
            _safe(candle.get("open")),
            _safe(candle.get("high")),
            _safe(candle.get("low")),
            _safe(candle.get("close")),
            _safe_int(candle.get("volume")),
            _safe(features.get("ema_9")),
            _safe(features.get("ema_21")),
            _safe(features.get("ema_50")),
            _safe(features.get("rsi_14")),
            _safe(features.get("atr_14")),
            _safe(features.get("vwap")),
            _safe(features.get("macd")),
            signal.get("signal", "HOLD"),
            _safe(signal.get("confidence")),
            _safe(features.get("pre_market_sentiment_score")),
            _safe(ctx.get("gap_pct")),
            bool(ctx.get("is_expiry_day", False)),
        ))

    # ── Pre-market cycle ──────────────────────────────────────────────────────

    def run_pre_market_cycle(self) -> None:
        """Populate pre_market_sentiment once at ~09:15."""
        try:
            logger.info("Running pre-market cycle…")
            # Sentiment from yfinance global indices
            sentiment_score = self._calc_global_sentiment()
            self.db.execute_command(
                """INSERT INTO pre_market_sentiment
                   (date, sentiment_score, source, created_at)
                   VALUES (CURRENT_DATE, %s, 'AUTO', NOW())
                   ON CONFLICT (date) DO NOTHING""",
                (sentiment_score,),
            )
            logger.info(f"Pre-market sentiment: {sentiment_score:.3f}")
        except Exception as exc:
            logger.error(f"run_pre_market_cycle: {exc}")

    def _calc_global_sentiment(self) -> float:
        """Derive a -1..+1 sentiment score from global index returns."""
        try:
            import yfinance as yf  # pylint: disable=import-outside-toplevel
            tickers = ["^GSPC", "^N225", "GC=F"]  # S&P, Nikkei, Gold
            scores  = []
            for sym in tickers:
                t = yf.Ticker(sym)
                h = t.history(period="2d", interval="1d")
                if len(h) >= 2:
                    ret = (h["Close"].iloc[-1] - h["Close"].iloc[-2]) / h["Close"].iloc[-2]
                    scores.append(float(ret))
            return round(sum(scores) / len(scores), 4) if scores else 0.0
        except Exception:
            return 0.0

    # ── EOD cycle ─────────────────────────────────────────────────────────────

    def run_end_of_day_cycle(self) -> None:
        """Insert daily summary into nifty_daywise_data at 15:31."""
        try:
            logger.info("Running EOD cycle…")
            rows = self.db.execute_query("""
                SELECT MIN(open_price)::float  AS open_p,
                       MAX(high_price)::float  AS high_p,
                       MIN(low_price)::float   AS low_p,
                       MAX(close_price)::float AS close_p,
                       SUM(volume)::bigint     AS vol
                FROM master_trading_feature_table
                WHERE trade_date = CURRENT_DATE
            """)
            if not rows or not rows[0].get("close_p"):
                logger.warning("EOD: no data for today")
                return
            r = rows[0]
            self.db.execute_command(
                """INSERT INTO nifty_daywise_data
                   (trade_date, open_price, high_price, low_price, close_price, volume)
                   VALUES (CURRENT_DATE, %s, %s, %s, %s, %s)
                   ON CONFLICT (trade_date) DO UPDATE SET
                       close_price = EXCLUDED.close_price,
                       volume = EXCLUDED.volume""",
                (r["open_p"], r["high_p"], r["low_p"], r["close_p"], r["vol"]),
            )
            logger.info("EOD cycle complete")
        except Exception as exc:
            logger.error(f"run_end_of_day_cycle: {exc}")


# Module-level singleton
realtime_pipeline = RealtimePipeline()
