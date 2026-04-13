"""
LangGraph Trading State
=======================
Central `TradingState` TypedDict that flows through every node of the
3-minute trading pipeline graph.

Why LangGraph?
--------------
LangGraph's `StateGraph` gives us:
  • Explicit, inspectable state at every node boundary
  • Conditional branching (e.g. skip execution when market is closed)
  • Built-in checkpointing / replay for debugging
  • Easy extension with LLM-based nodes (e.g. sentiment analysis via LLM)

State fields are grouped by pipeline stage:

  market_context   → rich context about the current candle / session
  candle_data      → live fetched OHLCV values
  features         → computed 250+ technical features
  signal           → current BUY/SELL/HOLD decision
  position         → live open position (if any)
  execution_result → order outcome
  metadata         → timestamps, errors, flags
"""

from typing import Any, Dict, List, Optional, TypedDict


class MarketContext(TypedDict, total=False):
    """Session-level context passed to every graph node."""

    trade_date: str                       # "2026-04-13"
    session_open: float                   # today's opening price
    prev_close: float                     # yesterday's close
    gap_pct: float                        # (open - prev_close) / prev_close * 100
    market_regime: str                    # "TRENDING" | "RANGING" | "VOLATILE"
    vix: Optional[float]
    pcr: Optional[float]                  # Put-Call Ratio
    pre_market_sentiment_score: float     # -1 to +1
    global_market_bias: str               # "POSITIVE" | "NEUTRAL" | "NEGATIVE"
    is_expiry_day: bool
    time_of_day_slot: str                 # "OPENING" | "MID" | "CLOSING"
    # LLM-generated narrative (populated by optional LLM node)
    llm_summary: Optional[str]


class CandleData(TypedDict, total=False):
    """Raw OHLCV data for the current 3-minute bar."""

    candle_time: str
    open: float
    high: float
    low: float
    close: float
    volume: int
    vwap: Optional[float]
    nifty_spot: Optional[float]
    nifty_future: Optional[float]
    atm_ce_price: Optional[float]
    atm_pe_price: Optional[float]


class FeatureSet(TypedDict, total=False):
    """Subset of the 250+ computed features used by the signal / ML nodes."""

    ema9: Optional[float]
    ema21: Optional[float]
    ema50: Optional[float]
    rsi_14: Optional[float]
    macd: Optional[float]
    macd_signal: Optional[float]
    bb_upper: Optional[float]
    bb_lower: Optional[float]
    atr_14: Optional[float]
    adx_14: Optional[float]
    supertrend: Optional[float]
    vwap: Optional[float]
    pivot_point: Optional[float]
    support_1: Optional[float]
    resistance_1: Optional[float]
    max_pain: Optional[float]
    pcr_oi: Optional[float]
    # Allow arbitrary extra features
    extras: Dict[str, Any]


class SignalResult(TypedDict, total=False):
    """Output from signal / ML node."""

    signal: str                # "BUY" | "SELL" | "HOLD"
    confidence: float          # 0-100
    tier: str                  # "RULE_BASED" | "ML" | "ENSEMBLE"
    strategy: str
    stop_loss: Optional[float]
    target: Optional[float]
    model_version: Optional[str]


class PositionInfo(TypedDict, total=False):
    """Current open position (None if flat)."""

    trade_type: str            # "BUY" | "SELL"
    entry_price: float
    quantity: int
    stop_loss: float
    target: float
    entry_time: str
    unrealised_pnl: float


class ExecutionResult(TypedDict, total=False):
    """Outcome from the execution node."""

    order_id: Optional[str]
    action: str                # "ENTERED" | "EXITED" | "SKIPPED" | "SL_HIT" | "TARGET_HIT"
    price: float
    quantity: int
    pnl: Optional[float]
    reason: str


# ---------------------------------------------------------------------------
# Master state object
# ---------------------------------------------------------------------------

class TradingState(TypedDict, total=False):
    """
    Master state object that flows through every LangGraph node.

    Design principles:
    - total=False  → every field is optional; nodes only fill what they own
    - Immutable updates → each node returns a *new* partial dict to merge
    - Typed sub-dicts make reading / testing much easier
    """

    # ── Pipeline control ──────────────────────────────────────────────────
    cycle_id: str                          # uuid for this 3-min cycle
    is_market_open: bool
    should_run: bool                       # False → graph terminates early
    pipeline_stage: str                    # last node that ran

    # ── Data ─────────────────────────────────────────────────────────────
    market_context: MarketContext
    candle_data: CandleData
    features: FeatureSet
    historical_candles: List[Dict]         # last N candles for indicators

    # ── Intelligence ──────────────────────────────────────────────────────
    signal: SignalResult

    # ── Execution ─────────────────────────────────────────────────────────
    position: Optional[PositionInfo]
    execution: ExecutionResult

    # ── Diagnostics ───────────────────────────────────────────────────────
    errors: List[str]
    warnings: List[str]
    run_at: str                            # ISO timestamp when cycle started
    duration_ms: Optional[float]          # total cycle wall-time
