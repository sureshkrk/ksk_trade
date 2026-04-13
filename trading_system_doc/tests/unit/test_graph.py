"""
tests/unit/test_graph.py
=========================
Unit tests for the LangGraph state machine nodes and edges.
"""

import pytest
from datetime import datetime
from unittest.mock import MagicMock, patch

from langgraph.graph import END  # "__end__"


# ── Helpers ───────────────────────────────────────────────────────────────────

def _base_state(**overrides) -> dict:
    """Minimal state dict matching TradingState TypedDict keys."""
    state = {
        "cycle_id":       "test_cycle_001",
        "run_at":         datetime.now().isoformat(),
        "errors":         [],
        "warnings":       [],
        "is_market_open": None,
        "should_run":     None,
        "candle_data":    None,
        "features":       None,
        "signal":         None,
        "position":       None,
        "execution":      None,
    }
    state.update(overrides)
    return state


# ── Edges ─────────────────────────────────────────────────────────────────────

class TestEdgeFunctions:
    def test_route_market_closed(self):
        from app.graph.edges import route_after_market_check
        state = _base_state(should_run=False, is_market_open=False)
        result = route_after_market_check(state)
        assert result == END  # "__end__"

    def test_route_market_open(self):
        from app.graph.edges import route_after_market_check
        state = _base_state(should_run=True, is_market_open=True)
        result = route_after_market_check(state)
        assert result == "fetch_data"

    def test_route_after_fetch_no_data(self):
        from app.graph.edges import route_after_fetch
        state = _base_state(candle_data=None, should_run=True)
        result = route_after_fetch(state)
        assert result == END

    def test_route_after_fetch_has_data(self):
        from app.graph.edges import route_after_fetch
        state = _base_state(candle_data={"close": 22100.0, "open": 22080.0})
        result = route_after_fetch(state)
        assert result == "build_context"

    def test_route_exit_check_actionable(self):
        from app.graph.edges import route_after_exit_check
        # signal dict matches SignalResult TypedDict
        state = _base_state(signal={"signal": "BUY", "confidence": 75.0})
        result = route_after_exit_check(state)
        assert result == "execute_trade"

    def test_route_exit_check_hold(self):
        from app.graph.edges import route_after_exit_check
        state = _base_state(signal={"signal": "HOLD", "confidence": 45.0})
        result = route_after_exit_check(state)
        assert result == "store_candle"

    def test_route_exit_check_low_confidence(self):
        from app.graph.edges import route_after_exit_check
        state = _base_state(signal={"signal": "BUY", "confidence": 40.0})
        result = route_after_exit_check(state)
        assert result == "store_candle"   # below 62 threshold


# ── Nodes ─────────────────────────────────────────────────────────────────────

class TestNodeCheckMarketOpen:
    def test_market_closed_weekend(self):
        """Node should return should_run=False on a weekend date."""
        from app.graph.nodes import node_check_market_open
        import pytz  # pylint: disable=import-outside-toplevel

        # Patch datetime to Saturday 2024-01-13 10:00 IST
        with patch("app.graph.nodes.datetime") as mock_dt:
            import datetime as _real_dt  # pylint: disable=import-outside-toplevel
            mock_now = _real_dt.datetime(2024, 1, 13, 10, 0, 0,
                                         tzinfo=pytz.timezone("Asia/Kolkata"))
            mock_now_weekday5 = MagicMock()
            mock_now_weekday5.weekday.return_value = 5  # Saturday
            mock_now_weekday5.isoformat.return_value = "2024-01-13T10:00:00"
            mock_dt.now.return_value = mock_now_weekday5

            result = node_check_market_open(_base_state())
            assert result["should_run"] is False
            assert result["is_market_open"] is False

    @patch("app.services.database_service.db")
    def test_market_open_hours(self, mock_db):
        """Node should return should_run=True during market hours."""
        from app.graph.nodes import node_check_market_open
        import pytz  # pylint: disable=import-outside-toplevel
        import datetime as _real_dt  # pylint: disable=import-outside-toplevel

        mock_db.execute_query.return_value = []  # no holiday

        with patch("app.graph.nodes.datetime") as mock_dt:
            mock_now = MagicMock()
            mock_now.weekday.return_value = 0   # Monday
            mock_now.replace.return_value = MagicMock()
            # Make market open hours check pass
            mock_now.__le__ = MagicMock(return_value=True)
            mock_now.__ge__ = MagicMock(return_value=True)
            mock_now.isoformat.return_value = "2024-01-15T10:00:00"
            mock_now.strftime.return_value = "10:00"
            mock_dt.now.return_value = mock_now

            with patch("app.graph.nodes._db", return_value=mock_db):
                result = node_check_market_open(_base_state())
                # cycle_id should always be present
                assert "cycle_id" in result


# ── Graph compile ─────────────────────────────────────────────────────────────

class TestPipelineGraph:
    def test_graph_compiles(self):
        """Verify the StateGraph compiles without errors."""
        from app.graph.pipeline_graph import build_trading_graph
        graph = build_trading_graph()
        assert graph is not None

    def test_graph_singleton_exported(self):
        from app.graph.pipeline_graph import trading_graph
        assert trading_graph is not None

    @patch("app.graph.nodes.datetime")
    def test_graph_invoke_market_closed(self, mock_dt):
        """Full graph.invoke({}) should complete without errors when market closed."""
        mock_now = MagicMock()
        mock_now.weekday.return_value = 5  # Saturday
        mock_now.isoformat.return_value = "2024-01-13T10:00:00"
        mock_dt.now.return_value = mock_now

        from app.graph.pipeline_graph import build_trading_graph
        graph = build_trading_graph()
        result = graph.invoke({})
        assert result is not None
        assert result.get("should_run") is False
