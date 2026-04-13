"""
tests/unit/test_paper_engine.py
================================
Unit tests for the paper trading engine.

Actual API:
  on_tick(price: float, signal: dict) -> None
  status() -> dict  keys: is_active, mode, capital, open_pos, trades_today, pnl_today, win_rate
"""

import pytest
from datetime import datetime, time as dtime
from unittest.mock import MagicMock, patch


def _signal(sig: str = "HOLD", conf: float = 0.0, atr: float = 50.0) -> dict:
    return {"signal": sig, "confidence": conf, "atr": atr, "strategy": "test"}


class TestPaperEngine:
    @pytest.fixture(autouse=True)
    def _setup(self):
        # Patch DB capital load so engine initialises without real DB
        with patch("app.trading.paper_engine.db") as mock_db:
            mock_db.execute_query.return_value = [{"capital": 1_000_000.0}]
            from app.trading.paper_engine import _PaperTradingEngine
            self.engine = _PaperTradingEngine()
            self.engine.is_active = True
            self.engine._open = []
            self.engine._closed_today = []
            self.engine._squaredoff = False
            yield

    # ── Status ────────────────────────────────────────────────────────────

    def test_initial_status_has_expected_keys(self):
        status = self.engine.status()
        assert "is_active"    in status
        assert "open_pos"     in status
        assert "trades_today" in status
        assert "pnl_today"    in status

    def test_initial_no_open_position(self):
        assert self.engine.status()["open_pos"] == []

    # ── on_tick — BUY ─────────────────────────────────────────────────────

    def test_on_tick_buy_opens_position(self):
        sig = _signal("BUY", conf=75.0)
        with patch("app.trading.paper_engine.datetime") as mock_dt:
            mock_now = MagicMock()
            mock_now.time.return_value = dtime(10, 0)
            mock_dt.now.return_value = mock_now
            self.engine.on_tick(price=22100.0, signal=sig)
        assert len(self.engine._open) == 1
        assert self.engine._open[0]["type"] == "BUY"

    def test_hold_does_not_open_position(self):
        sig = _signal("HOLD", conf=0.0)
        with patch("app.trading.paper_engine.datetime") as mock_dt:
            mock_now = MagicMock()
            mock_now.time.return_value = dtime(10, 0)
            mock_dt.now.return_value = mock_now
            self.engine.on_tick(price=22100.0, signal=sig)
        assert len(self.engine._open) == 0

    def test_low_confidence_no_entry(self):
        """BUY with confidence below MIN_CONF should be ignored."""
        sig = _signal("BUY", conf=30.0)  # below MIN_CONF (usually 62)
        with patch("app.trading.paper_engine.datetime") as mock_dt:
            mock_now = MagicMock()
            mock_now.time.return_value = dtime(10, 0)
            mock_dt.now.return_value = mock_now
            self.engine.on_tick(price=22100.0, signal=sig)
        assert len(self.engine._open) == 0

    # ── SELL side ─────────────────────────────────────────────────────────

    def test_on_tick_sell_opens_short(self):
        sig = _signal("SELL", conf=75.0)
        with patch("app.trading.paper_engine.datetime") as mock_dt:
            mock_now = MagicMock()
            mock_now.time.return_value = dtime(10, 0)
            mock_dt.now.return_value = mock_now
            self.engine.on_tick(price=22100.0, signal=sig)
        assert len(self.engine._open) == 1
        assert self.engine._open[0]["type"] == "SELL"

    # ── EOD square-off ────────────────────────────────────────────────────

    def test_eod_squareoff_closes_position(self):
        self.engine._open = [{
            "type": "BUY", "entry": 22100.0, "qty": 65,
            "sl": 21900.0, "target": 22400.0, "peak": 22100.0,
            "entry_time": "2024-01-15T10:00:00", "strategy": "test",
        }]
        with patch("app.trading.paper_engine.datetime") as mock_dt:
            mock_now = MagicMock()
            mock_now.time.return_value = dtime(15, 21)  # after 15:20
            mock_dt.now.return_value = mock_now
            self.engine.on_tick(price=22110.0, signal=_signal("HOLD"))
        assert len(self.engine._open) == 0
        assert len(self.engine._closed_today) == 1
