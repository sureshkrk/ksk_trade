"""
LangGraph Pipeline Nodes
========================
Each function here is a LangGraph *node* — it receives the current
`TradingState`, does one focused job, and returns a partial state dict
that LangGraph merges back into the running state.

Node execution order (see pipeline_graph.py):
  check_market_open
    → fetch_data
      → build_context
        → compute_features
          → generate_signal
            → check_exit
              → execute_trade
                → store_candle
                  → log_cycle

All database / Zerodha calls go through the Service layer, never directly.
"""

import uuid
from datetime import datetime
from typing import Dict, Any

import pytz
from loguru import logger

from app.graph.state import TradingState

IST = pytz.timezone("Asia/Kolkata")


# ---------------------------------------------------------------------------
# Helpers (imported lazily to avoid circular imports at module load)
# ---------------------------------------------------------------------------

def _db():
    from app.services.database_service import db  # pylint: disable=import-outside-toplevel
    return db


def _zerodha():
    from app.services.zerodha_service import zerodha_service  # pylint: disable=import-outside-toplevel
    return zerodha_service


# ---------------------------------------------------------------------------
# Node 1: check_market_open
# ---------------------------------------------------------------------------

def node_check_market_open(state: TradingState) -> Dict[str, Any]:
    """
    Determine whether the market is currently open.
    Sets `is_market_open` and `should_run`.
    If closed, sets should_run=False so the graph short-circuits.
    """
    now = datetime.now(IST)
    cycle_id = str(uuid.uuid4())[:8]

    try:
        # Weekend?
        if now.weekday() >= 5:
            logger.info(f"[{cycle_id}] Market closed: weekend")
            return {"cycle_id": cycle_id, "run_at": now.isoformat(),
                    "is_market_open": False, "should_run": False,
                    "pipeline_stage": "check_market_open", "errors": [], "warnings": []}

        # Holiday?
        rows = _db().execute_query(
            "SELECT is_holiday FROM trading_calendar WHERE trade_date = CURRENT_DATE"
        )
        if rows and rows[0]["is_holiday"]:
            logger.info(f"[{cycle_id}] Market closed: holiday")
            return {"cycle_id": cycle_id, "run_at": now.isoformat(),
                    "is_market_open": False, "should_run": False,
                    "pipeline_stage": "check_market_open", "errors": [], "warnings": []}

        # Market hours 9:15–15:30
        market_open = now.replace(hour=9, minute=15, second=0, microsecond=0)
        market_close = now.replace(hour=15, minute=30, second=0, microsecond=0)
        is_open = market_open <= now <= market_close

        if not is_open:
            logger.debug(f"[{cycle_id}] Outside market hours ({now.strftime('%H:%M')})")

        return {
            "cycle_id": cycle_id,
            "run_at": now.isoformat(),
            "is_market_open": is_open,
            "should_run": is_open,
            "pipeline_stage": "check_market_open",
            "errors": [],
            "warnings": [],
        }
    except Exception as exc:  # pylint: disable=broad-except
        logger.error(f"[{cycle_id}] node_check_market_open error: {exc}")
        return {"cycle_id": cycle_id, "run_at": now.isoformat(),
                "is_market_open": False, "should_run": False,
                "pipeline_stage": "check_market_open",
                "errors": [str(exc)], "warnings": []}


# ---------------------------------------------------------------------------
# Node 2: fetch_data
# ---------------------------------------------------------------------------

def node_fetch_data(state: TradingState) -> Dict[str, Any]:
    """
    Fetch current NIFTY spot OHLCV from Zerodha.
    Populates `candle_data` and `historical_candles`.
    """
    cycle_id = state.get("cycle_id", "?")
    errors = list(state.get("errors", []))
    warnings = list(state.get("warnings", []))

    try:
        z = _zerodha()
        quote = z.get_quote(["NSE:NIFTY 50"])
        if not quote:
            # Fallback: fetch last 3m candle from DB
            rows = _db().execute_query(
                "SELECT * FROM nifty_3m_candle ORDER BY candle_time DESC LIMIT 1"
            )
            if rows:
                r = rows[0]
                candle_data = {
                    "candle_time": str(r.get("candle_time")),
                    "open": float(r.get("open", 0)),
                    "high": float(r.get("high", 0)),
                    "low": float(r.get("low", 0)),
                    "close": float(r.get("close", 0)),
                    "volume": int(r.get("volume", 0)),
                }
                warnings.append("Zerodha unavailable – used last DB candle")
            else:
                errors.append("No NIFTY data available")
                return {"pipeline_stage": "fetch_data", "errors": errors, "warnings": warnings,
                        "should_run": False}
        else:
            nifty_data = quote.get("NSE:NIFTY 50", {})
            ohlc = nifty_data.get("ohlc", {})
            candle_data = {
                "candle_time": datetime.now(IST).isoformat(),
                "open": float(ohlc.get("open", 0)),
                "high": float(ohlc.get("high", 0)),
                "low": float(ohlc.get("low", 0)),
                "close": float(nifty_data.get("last_price", ohlc.get("close", 0))),
                "volume": int(nifty_data.get("volume", 0)),
                "nifty_spot": float(nifty_data.get("last_price", 0)),
            }

        # Historical candles for indicator calculation
        hist_rows = _db().execute_query(
            """SELECT candle_time, open, high, low, close, volume
               FROM nifty_3m_candle
               ORDER BY candle_time DESC LIMIT 100"""
        )
        historical_candles = [dict(r) for r in hist_rows]

        logger.debug(f"[{cycle_id}] fetch_data: spot={candle_data.get('close'):.0f}")
        return {
            "pipeline_stage": "fetch_data",
            "candle_data": candle_data,
            "historical_candles": historical_candles,
            "errors": errors,
            "warnings": warnings,
        }
    except Exception as exc:
        logger.error(f"[{cycle_id}] node_fetch_data: {exc}")
        errors.append(str(exc))
        return {"pipeline_stage": "fetch_data", "errors": errors, "warnings": warnings,
                "should_run": False}


# ---------------------------------------------------------------------------
# Node 3: build_context
# ---------------------------------------------------------------------------

def node_build_context(state: TradingState) -> Dict[str, Any]:
    """
    Build rich `MarketContext` for the current candle:
    - gap from previous close
    - market regime (from features or DB)
    - VIX, PCR, pre-market sentiment
    - time slot (opening / mid / closing)
    - expiry flag
    This context is available to ALL downstream nodes via state.
    """
    cycle_id = state.get("cycle_id", "?")
    now = datetime.now(IST)
    errors = list(state.get("errors", []))
    warnings = list(state.get("warnings", []))

    try:
        # Time slot
        hour, minute = now.hour, now.minute
        if hour == 9:
            slot = "OPENING"
        elif hour >= 15 or (hour == 14 and minute >= 30):
            slot = "CLOSING"
        else:
            slot = "MID"

        # Previous day close + gap
        prev_rows = _db().execute_query(
            """SELECT close_price FROM nifty_daywise_data
               WHERE trade_date < CURRENT_DATE ORDER BY trade_date DESC LIMIT 1"""
        )
        prev_close = float(prev_rows[0]["close_price"]) if prev_rows else 0.0
        current_close = (state.get("candle_data") or {}).get("close", 0.0)
        gap_pct = ((current_close - prev_close) / prev_close * 100) if prev_close else 0.0

        # Expiry flag
        exp_rows = _db().execute_query(
            "SELECT is_expiry_day FROM trading_calendar WHERE trade_date = CURRENT_DATE"
        )
        is_expiry = bool(exp_rows and exp_rows[0].get("is_expiry_day"))

        # Pre-market sentiment
        sent_rows = _db().execute_query(
            """SELECT sentiment_score FROM pre_market_sentiment
               WHERE date = CURRENT_DATE ORDER BY created_at DESC LIMIT 1"""
        )
        sentiment_score = float(sent_rows[0]["sentiment_score"]) if sent_rows else 0.0

        context = {
            "trade_date": now.strftime("%Y-%m-%d"),
            "prev_close": prev_close,
            "gap_pct": round(gap_pct, 3),
            "time_of_day_slot": slot,
            "is_expiry_day": is_expiry,
            "pre_market_sentiment_score": sentiment_score,
            "market_regime": "UNKNOWN",   # updated by compute_features
            "llm_summary": None,
        }

        logger.debug(f"[{cycle_id}] build_context: slot={slot} gap={gap_pct:.2f}% expiry={is_expiry}")
        return {"pipeline_stage": "build_context", "market_context": context,
                "errors": errors, "warnings": warnings}
    except Exception as exc:
        logger.error(f"[{cycle_id}] node_build_context: {exc}")
        errors.append(str(exc))
        return {"pipeline_stage": "build_context", "errors": errors, "warnings": warnings}


# ---------------------------------------------------------------------------
# Node 4: compute_features
# ---------------------------------------------------------------------------

def node_compute_features(state: TradingState) -> Dict[str, Any]:
    """
    Compute 250+ technical features from historical candles + current candle.
    Delegates to the existing feature calculators (ported to app/pipelines).
    Stores feature row into master_trading_feature_table via the pipeline.
    """
    cycle_id = state.get("cycle_id", "?")
    errors = list(state.get("errors", []))
    warnings = list(state.get("warnings", []))

    try:
        from app.pipelines.realtime_pipeline import realtime_pipeline  # pylint: disable=import-outside-toplevel
        features = realtime_pipeline.compute_features_from_state(state)
        logger.debug(f"[{cycle_id}] compute_features: {len(features)} features computed")
        return {"pipeline_stage": "compute_features", "features": features,
                "errors": errors, "warnings": warnings}
    except Exception as exc:
        logger.error(f"[{cycle_id}] node_compute_features: {exc}")
        errors.append(str(exc))
        return {"pipeline_stage": "compute_features", "features": {}, "errors": errors, "warnings": warnings}


# ---------------------------------------------------------------------------
# Node 5: generate_signal
# ---------------------------------------------------------------------------

def node_generate_signal(state: TradingState) -> Dict[str, Any]:
    """
    Generate BUY / SELL / HOLD signal using rule-based + ML ensemble.
    Populates `signal` in state.
    """
    cycle_id = state.get("cycle_id", "?")
    errors = list(state.get("errors", []))
    warnings = list(state.get("warnings", []))

    try:
        from app.trading.signal_engine import multi_signal_engine  # pylint: disable=import-outside-toplevel
        candles = state.get("historical_candles", [])
        price = (state.get("candle_data") or {}).get("close", 0.0)
        sig = multi_signal_engine.generate(candles, price)
        logger.info(
            f"[{cycle_id}] Signal: {sig.get('signal')} conf={sig.get('confidence',.0):.1f}%"
        )
        return {"pipeline_stage": "generate_signal", "signal": sig,
                "errors": errors, "warnings": warnings}
    except Exception as exc:
        logger.error(f"[{cycle_id}] node_generate_signal: {exc}")
        errors.append(str(exc))
        return {"pipeline_stage": "generate_signal",
                "signal": {"signal": "HOLD", "confidence": 0, "tier": "ERROR"},
                "errors": errors, "warnings": warnings}


# ---------------------------------------------------------------------------
# Node 6: check_exit
# ---------------------------------------------------------------------------

def node_check_exit(state: TradingState) -> Dict[str, Any]:
    """
    Check whether any open position has hit stop-loss or target.
    Updates execution result if exit triggered.
    Delegates to paper_engine / live executor.
    """
    cycle_id = state.get("cycle_id", "?")
    errors = list(state.get("errors", []))
    warnings = list(state.get("warnings", []))

    try:
        from app.trading.paper_engine import paper_engine  # pylint: disable=import-outside-toplevel
        price = (state.get("candle_data") or {}).get("close", 0.0)
        sig = state.get("signal") or {}
        sig_dict = {
            "signal": sig.get("signal", "HOLD"),
            "confidence": sig.get("confidence", 0),
            "atr": (state.get("features") or {}).get("atr_14"),
        }
        paper_engine.on_tick(price, sig_dict)
        return {"pipeline_stage": "check_exit", "errors": errors, "warnings": warnings}
    except Exception as exc:
        logger.error(f"[{cycle_id}] node_check_exit: {exc}")
        errors.append(str(exc))
        return {"pipeline_stage": "check_exit", "errors": errors, "warnings": warnings}


# ---------------------------------------------------------------------------
# Node 7: execute_trade
# ---------------------------------------------------------------------------

def node_execute_trade(state: TradingState) -> Dict[str, Any]:
    """
    Execute a trade (open new position) if signal is actionable.
    Only runs when signal != HOLD and confidence >= threshold.
    """
    cycle_id = state.get("cycle_id", "?")
    errors = list(state.get("errors", []))
    warnings = list(state.get("warnings", []))

    sig = state.get("signal") or {}
    signal_value = sig.get("signal", "HOLD")
    confidence = float(sig.get("confidence", 0))

    if signal_value == "HOLD" or confidence < 62:
        return {"pipeline_stage": "execute_trade",
                "execution": {"action": "SKIPPED", "reason": f"{signal_value} conf={confidence:.0f}"},
                "errors": errors, "warnings": warnings}

    try:
        from app.trading.paper_engine import paper_engine  # pylint: disable=import-outside-toplevel
        price = (state.get("candle_data") or {}).get("close", 0.0)
        atr = (state.get("features") or {}).get("atr_14")
        sig_dict = {
            "signal": signal_value,
            "confidence": confidence,
            "atr": atr,
            "strategy": sig.get("strategy", ""),
        }
        paper_engine.on_tick(price, sig_dict)
        exec_result = {
            "action": "ENTERED",
            "price": price,
            "quantity": 65,
            "reason": f"{signal_value} conf={confidence:.1f}%",
        }
        logger.info(f"[{cycle_id}] execute_trade: {signal_value} @ ₹{price:,.0f}")
        return {"pipeline_stage": "execute_trade", "execution": exec_result,
                "errors": errors, "warnings": warnings}
    except Exception as exc:
        logger.error(f"[{cycle_id}] node_execute_trade: {exc}")
        errors.append(str(exc))
        return {"pipeline_stage": "execute_trade",
                "execution": {"action": "ERROR", "reason": str(exc)},
                "errors": errors, "warnings": warnings}


# ---------------------------------------------------------------------------
# Node 8: store_candle
# ---------------------------------------------------------------------------

def node_store_candle(state: TradingState) -> Dict[str, Any]:
    """
    Persist the current candle + features into the DB.
    Delegates to the realtime pipeline's store method.
    """
    cycle_id = state.get("cycle_id", "?")
    errors = list(state.get("errors", []))
    warnings = list(state.get("warnings", []))

    try:
        from app.pipelines.realtime_pipeline import realtime_pipeline  # pylint: disable=import-outside-toplevel
        realtime_pipeline.store_candle_from_state(state)
        logger.debug(f"[{cycle_id}] store_candle: persisted to DB")
        return {"pipeline_stage": "store_candle", "errors": errors, "warnings": warnings}
    except Exception as exc:
        logger.error(f"[{cycle_id}] node_store_candle: {exc}")
        errors.append(str(exc))
        return {"pipeline_stage": "store_candle", "errors": errors, "warnings": warnings}


# ---------------------------------------------------------------------------
# Node 9: log_cycle
# ---------------------------------------------------------------------------

def node_log_cycle(state: TradingState) -> Dict[str, Any]:
    """
    Emit a structured log line summarising the completed cycle.
    Computes total cycle duration.
    """
    cycle_id = state.get("cycle_id", "?")
    import time as _time  # pylint: disable=import-outside-toplevel
    run_at = state.get("run_at", "")
    try:
        start = datetime.fromisoformat(run_at)
        duration_ms = (datetime.now(IST) - start).total_seconds() * 1000
    except Exception:
        duration_ms = None

    sig = state.get("signal") or {}
    exec_ = state.get("execution") or {}
    candle = state.get("candle_data") or {}

    logger.info(
        f"CYCLE [{cycle_id}] "
        f"price={candle.get('close', 0):.0f} "
        f"signal={sig.get('signal','?')}({sig.get('confidence',0):.0f}%) "
        f"exec={exec_.get('action','?')} "
        f"stage={state.get('pipeline_stage')} "
        f"dur={duration_ms:.0f}ms"
        if duration_ms else
        f"CYCLE [{cycle_id}] signal={sig.get('signal','?')} exec={exec_.get('action','?')}"
    )

    errors = list(state.get("errors", []))
    if errors:
        logger.warning(f"[{cycle_id}] Errors in cycle: {errors}")

    return {"pipeline_stage": "log_cycle", "duration_ms": duration_ms}
