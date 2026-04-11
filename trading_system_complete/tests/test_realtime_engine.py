"""
tests/test_realtime_engine.py
================================
Unit/integration tests for RealtimeEngine.

These tests:
  • Do NOT start the background fetch thread (to avoid real network calls).
  • Directly manipulate engine state to verify logic.
  • Market-hours logic is purely time-math — tested with mocked datetime.
"""

import pytest
import sys
import os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from unittest.mock import patch, MagicMock
from datetime import datetime
import pytz

IST = pytz.timezone("Asia/Kolkata")


# ─── Import guard ────────────────────────────────────────────────────────────

def test_realtime_engine_import():
    """Module must import without crashing."""
    from trading.realtime_engine import _RealtimeEngine  # noqa: F401


# ─── Singleton ───────────────────────────────────────────────────────────────

def test_singleton_not_none():
    from trading.realtime_engine import realtime_engine
    assert realtime_engine is not None


# ─── Initial state ───────────────────────────────────────────────────────────

class TestInitialState:
    def setup_method(self):
        from trading.realtime_engine import _RealtimeEngine
        self.engine = _RealtimeEngine.__new__(_RealtimeEngine)
        self.engine.__init__()

    def test_is_running_false(self):
        assert self.engine.is_running is False

    def test_current_price_zero(self):
        assert self.engine.current_price == 0.0

    def test_data_source_none(self):
        assert self.engine.data_source == "NONE"

    def test_candles_empty(self):
        assert len(self.engine.candles_1m) == 0

    def test_ticks_empty(self):
        assert len(self.engine.ticks) == 0


# ─── start / stop ────────────────────────────────────────────────────────────

class TestStartStop:
    def test_start_sets_is_running(self):
        from trading.realtime_engine import _RealtimeEngine
        engine = _RealtimeEngine.__new__(_RealtimeEngine)
        engine.__init__()
        import threading
        with patch.object(threading.Thread, "start"):
            engine.start()
        assert engine.is_running is True

    def test_start_is_idempotent(self):
        """Calling start() twice must not raise or launch a second thread."""
        from trading.realtime_engine import _RealtimeEngine
        import threading
        engine = _RealtimeEngine.__new__(_RealtimeEngine)
        engine.__init__()
        launch_count = [0]
        def counting_start(self):
            launch_count[0] += 1
        with patch.object(threading.Thread, "start", counting_start):
            engine.start()
            engine.start()   # second call
        assert launch_count[0] == 1, "Thread must only start once"

    def test_stop_clears_is_running(self):
        from trading.realtime_engine import _RealtimeEngine
        import threading
        engine = _RealtimeEngine.__new__(_RealtimeEngine)
        engine.__init__()
        with patch.object(threading.Thread, "start"):
            engine.start()
        engine.stop()
        assert engine.is_running is False


# ─── snapshot() ──────────────────────────────────────────────────────────────

class TestSnapshot:
    def _fresh_engine(self):
        from trading.realtime_engine import _RealtimeEngine
        e = _RealtimeEngine.__new__(_RealtimeEngine)
        e.__init__()
        return e

    def test_snapshot_keys_present(self):
        engine = self._fresh_engine()
        snap = engine.snapshot()
        required = {
            "price", "prev_close", "change", "change_pct",
            "day_open", "day_high", "day_low",
            "is_market", "data_source", "updated_at", "n_candles_1m",
        }
        assert required.issubset(snap.keys())

    def test_snapshot_default_price_zero(self):
        engine = self._fresh_engine()
        assert engine.snapshot()["price"] == 0.0

    def test_snapshot_reflects_price_change(self):
        engine = self._fresh_engine()
        engine.current_price = 24000.0
        engine.prev_close    = 23900.0
        snap = engine.snapshot()
        assert snap["price"]      == 24000.0
        assert snap["prev_close"] == 23900.0
        assert snap["change"]     == pytest.approx(100.0, abs=0.01)
        assert snap["change_pct"] == pytest.approx(100 / 23900 * 100, abs=0.01)

    def test_snapshot_n_candles(self):
        from datetime import datetime
        engine = self._fresh_engine()
        # Inject 5 synthetic candles into the deque
        for i in range(5):
            engine.candles_1m.append({
                "time": datetime(2024, 1, 2, 9, 15 + i, 0),
                "open": 24000.0, "high": 24010.0,
                "low": 23990.0, "close": 24005.0, "volume": 100,
            })
        snap = engine.snapshot()
        assert snap["n_candles_1m"] == 5


# ─── get_candles() ────────────────────────────────────────────────────────────

class TestGetCandles:
    def _engine_with_candles(self, n: int = 10):
        from trading.realtime_engine import _RealtimeEngine
        from datetime import datetime
        engine = _RealtimeEngine.__new__(_RealtimeEngine)
        engine.__init__()
        for i in range(n):
            engine.candles_1m.append({
                "time": datetime(2024, 1, 2, 9, 15 + i, 0),
                "open":  24000.0 + i,
                "high":  24010.0 + i,
                "low":   23990.0 + i,
                "close": 24005.0 + i,
                "volume": 100,
            })
        return engine

    def test_get_candles_returns_list(self):
        engine = self._engine_with_candles(10)
        candles = engine.get_candles(10)
        assert isinstance(candles, list)

    def test_get_candles_respects_n(self):
        engine = self._engine_with_candles(10)
        assert len(engine.get_candles(5)) == 5

    def test_get_candles_ohlcv_keys(self):
        engine = self._engine_with_candles(3)
        candle = engine.get_candles(1)[0]
        for key in ("t", "o", "h", "l", "c", "v"):
            assert key in candle, f"Candle dict missing key '{key}'"

    def test_get_close_series_returns_floats(self):
        engine = self._engine_with_candles(10)
        closes = engine.get_close_series(5)
        assert len(closes) == 5
        assert all(isinstance(v, float) for v in closes)


# ─── Market hours (_market_open) ─────────────────────────────────────────────

class TestMarketHours:
    """_market_open() uses datetime.now(IST) internally — test via the instance."""

    def _fresh_engine(self):
        from trading.realtime_engine import _RealtimeEngine
        e = _RealtimeEngine.__new__(_RealtimeEngine)
        e.__init__()
        return e

    def test_weekday_within_hours_returns_true(self):
        # Monday 10:00 IST (weekday=0, hour=10, minute=0)
        mock_dt = IST.localize(datetime(2024, 1, 8, 10, 0, 0))
        with patch("trading.realtime_engine.datetime") as mock_date:
            mock_date.now.return_value = mock_dt
            result = self._fresh_engine()._market_open()
        assert result is True

    def test_weekday_before_market_returns_false(self):
        mock_dt = IST.localize(datetime(2024, 1, 8, 8, 59, 0))   # Monday 08:59
        with patch("trading.realtime_engine.datetime") as mock_date:
            mock_date.now.return_value = mock_dt
            assert self._fresh_engine()._market_open() is False

    def test_weekday_after_close_returns_false(self):
        mock_dt = IST.localize(datetime(2024, 1, 8, 15, 31, 0))  # Monday 15:31
        with patch("trading.realtime_engine.datetime") as mock_date:
            mock_date.now.return_value = mock_dt
            assert self._fresh_engine()._market_open() is False

    def test_saturday_returns_false(self):
        mock_dt = IST.localize(datetime(2024, 1, 6, 11, 0, 0))   # Saturday 11:00
        with patch("trading.realtime_engine.datetime") as mock_date:
            mock_date.now.return_value = mock_dt
            assert self._fresh_engine()._market_open() is False

    def test_sunday_returns_false(self):
        mock_dt = IST.localize(datetime(2024, 1, 7, 11, 0, 0))   # Sunday
        with patch("trading.realtime_engine.datetime") as mock_date:
            mock_date.now.return_value = mock_dt
            assert self._fresh_engine()._market_open() is False
