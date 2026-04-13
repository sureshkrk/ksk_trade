"""
LangGraph Conditional Edges
===========================
Edge routing functions for the trading pipeline graph.
Each function receives the current state and returns the name
of the next node to execute (or END).
"""

from typing import Literal
from langgraph.graph import END

from app.graph.state import TradingState


def route_after_market_check(
    state: TradingState,
) -> Literal["fetch_data", "__end__"]:
    """After market-open check: proceed only if market is open."""
    if state.get("should_run", False):
        return "fetch_data"
    return END


def route_after_fetch(
    state: TradingState,
) -> Literal["build_context", "__end__"]:
    """After data fetch: only continue if we have valid candle data."""
    candle = state.get("candle_data") or {}
    if candle.get("close", 0) > 0:
        return "build_context"
    return END


def route_after_signal(
    state: TradingState,
) -> Literal["check_exit", "store_candle"]:
    """
    After signal generation:
    - Always run check_exit (handles SL/target for open positions)
    - If HOLD → skip execute_trade (handled inside check_exit node's routing)
    """
    return "check_exit"


def route_after_exit_check(
    state: TradingState,
) -> Literal["execute_trade", "store_candle"]:
    """
    After exit check: only run execute_trade if signal is actionable.
    Otherwise jump straight to store_candle.
    """
    sig = state.get("signal") or {}
    signal_val = sig.get("signal", "HOLD")
    confidence = float(sig.get("confidence", 0))
    if signal_val != "HOLD" and confidence >= 62:
        return "execute_trade"
    return "store_candle"
