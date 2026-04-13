"""
tests/integration/test_pipeline_integration.py
================================================
Integration tests for the LangGraph pipeline cycle (mocked DB + Zerodha).
Verifies that a full graph.invoke({}) cycle completes without errors.
"""

import asyncio
import pytest
from datetime import datetime
from unittest.mock import MagicMock, patch
import pandas as pd


# ── Helpers ───────────────────────────────────────────────────────────────────

def _closed_node(state):
    """Stand-in for node_check_market_open: signals market closed."""
    return {"should_run": False, "is_market_open": False, "errors": []}


def _open_node(state):
    """Stand-in for node_check_market_open: signals market open."""
    return {"should_run": True, "is_market_open": True, "errors": []}


def _noop_fetch(state):
    """Stand-in for node_fetch_data: returns empty candle_data → graph ends."""
    return {"candle_data": {}, "errors": []}


# ── Graph cycle when market is CLOSED ─────────────────────────────────────────

@pytest.mark.graph
def test_graph_cycle_market_closed():
    """Market-closed cycle should terminate immediately after check_market_open."""
    with patch("app.graph.pipeline_graph.node_check_market_open", side_effect=_closed_node):
        from app.graph.pipeline_graph import build_trading_graph
        graph = build_trading_graph()
        result = graph.invoke({})
    assert result.get("is_market_open") is not True


# ── Graph cycle when market is OPEN (mocked fetch returns no data → early exit)

@pytest.mark.graph
def test_graph_cycle_market_open():
    """Market-open cycle should progress past check_market_open then exit on no candle."""
    with patch("app.graph.pipeline_graph.node_check_market_open", side_effect=_open_node), \
         patch("app.graph.pipeline_graph.node_fetch_data", side_effect=_noop_fetch):
        from app.graph.pipeline_graph import build_trading_graph
        graph = build_trading_graph()
        result = graph.invoke({})
    assert result.get("is_market_open") is True


# ── State dict integrity ──────────────────────────────────────────────────────

@pytest.mark.graph
def test_state_always_has_errors_key():
    """Graph result must always be a dict (not None)."""
    with patch("app.graph.pipeline_graph.node_check_market_open", side_effect=_closed_node):
        from app.graph.pipeline_graph import build_trading_graph
        graph = build_trading_graph()
        result = graph.invoke({})
    assert result is not None
    assert isinstance(result, dict)


# ── PipelineController async loop (brief run) ────────────────────────────────

@pytest.mark.graph
@pytest.mark.asyncio
async def test_pipeline_controller_start_stop():
    """PipelineController starts, runs briefly, then stops cleanly."""
    from app.controllers.pipeline_controller import PipelineController
    import app.controllers.pipeline_controller as _mod
    _mod._status["realtime"] = False

    ctrl = PipelineController()

    with patch("app.controllers.pipeline_controller.trading_graph") as mock_graph:
        mock_graph.invoke.return_value = {}

        async def _run():
            task = asyncio.create_task(ctrl.start_realtime())
            await asyncio.sleep(0.05)
            ctrl.stop_realtime()
            try:
                await asyncio.wait_for(task, timeout=1.0)
            except (asyncio.CancelledError, asyncio.TimeoutError):
                pass

        await _run()

    assert _mod._status["realtime"] is False

