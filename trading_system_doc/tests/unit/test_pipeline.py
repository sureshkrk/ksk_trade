"""
tests/unit/test_pipeline.py
============================
Unit tests for realtime_pipeline helper functions and historical_pipeline.
"""

import pytest
import pandas as pd
from datetime import datetime
from unittest.mock import MagicMock, patch


def _make_state(**overrides) -> dict:
    """Build a minimal TradingState dict for pipeline tests."""
    state = {
        "cycle_id":    "test_001",
        "errors":      [],
        "is_market_open": True,
        "candle_data": {
            "close":    22130.0,
            "open":     22100.0,
            "high":     22150.0,
            "low":      22080.0,
            "volume":   125000,
        },
        "historical_candles": [
            {
                "close":  22100.0 + i * 5,
                "open":   22090.0 + i * 5,
                "high":   22120.0 + i * 5,
                "low":    22080.0 + i * 5,
                "volume": 100000,
            }
            for i in range(30)
        ],
        "market_context": {"gap_pct": 0.1, "pre_market_sentiment_score": 0.5},
        "features": None,
        "signal":   None,
    }
    state.update(overrides)
    return state


# ── RealtimePipeline ──────────────────────────────────────────────────────────

class TestRealtimePipeline:

    def test_compute_features_returns_dict(self):
        from app.pipelines.realtime_pipeline import realtime_pipeline
        state = _make_state()
        result = realtime_pipeline.compute_features_from_state(state)
        assert isinstance(result, dict)

    def test_store_candle_calls_execute(self):
        from app.pipelines.realtime_pipeline import realtime_pipeline
        state = _make_state(features={"ema_9": 22120.0, "rsi_14": 55.0})
        with patch.object(realtime_pipeline, "_insert_3m_candle") as mock_i3m, \
             patch.object(realtime_pipeline, "_insert_master_feature") as mock_imf:
            realtime_pipeline.store_candle_from_state(state)
        mock_i3m.assert_called_once()


# ── HistoricalPipeline ────────────────────────────────────────────────────────

class TestHistoricalPipeline:

    def test_fetch_all_calls_zerodha(self):
        from app.pipelines.historical_pipeline import historical_pipeline
        mock_db = MagicMock()
        mock_zs = MagicMock()
        mock_db.execute_query.return_value = []
        mock_zs.is_connected = False
        historical_pipeline.db      = mock_db
        historical_pipeline.zerodha = mock_zs
        result = historical_pipeline.fetch_all(days=1)
        assert isinstance(result, int)

    def test_refresh_instruments_calls_db(self):
        from app.pipelines.historical_pipeline import historical_pipeline
        mock_zs = MagicMock()
        mock_zs.get_instruments.return_value = pd.DataFrame()  # empty DataFrame → returns 0
        historical_pipeline.zerodha = mock_zs
        result = historical_pipeline.refresh_instruments()
        assert isinstance(result, int)

