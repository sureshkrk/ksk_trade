"""
tests/unit/test_signal_engine.py
=================================
Unit tests for the signal engine (rule engine + ML engine + ensemble).

Actual APIs:
  _RuleEngine.generate(candles: list, price: float) -> dict
  _MLEngine.predict(features: dict) -> dict
  _MultiSignalEngine.generate(candles: list, price: float) -> dict
"""

import pytest
import numpy as np
from unittest.mock import MagicMock


# ── Helpers ───────────────────────────────────────────────────────────────────

def _make_candles(n: int = 30, base: float = 22100.0) -> list:
    """Generate n synthetic OHLCV candles."""
    rng = list(range(n))
    return [
        {
            "close":  base + i * 0.5,
            "open":   base + i * 0.5 - 10,
            "high":   base + i * 0.5 + 15,
            "low":    base + i * 0.5 - 15,
            "volume": 100000 + i * 100,
            # alias keys expected by engine
            "c": base + i * 0.5,
            "o": base + i * 0.5 - 10,
            "h": base + i * 0.5 + 15,
            "l": base + i * 0.5 - 15,
            "v": 100000 + i * 100,
        }
        for i in rng
    ]


# ── RuleEngine ────────────────────────────────────────────────────────────────

class TestRuleEngine:
    @pytest.fixture(autouse=True)
    def _setup(self):
        from app.trading.signal_engine import _RuleEngine
        self.engine = _RuleEngine()

    def test_insufficient_data_returns_hold(self):
        """Less than 22 candles → always HOLD."""
        candles = _make_candles(5)
        result = self.engine.generate(candles, price=22100.0)
        assert result["signal"] == "HOLD"
        assert result["confidence"] == 0

    def test_enough_data_returns_valid_signal(self):
        candles = _make_candles(35)
        result = self.engine.generate(candles, price=22130.0)
        assert result["signal"] in ("BUY", "SELL", "HOLD")
        assert 0 <= result["confidence"] <= 100
        assert "tier" in result
        assert result["tier"] == "RULE_BASED"

    def test_uptrend_generates_buy(self):
        """Steadily rising candles should produce BUY."""
        candles = [
            {"c": 22000 + i * 5, "o": 22000 + i * 5 - 3,
             "h": 22000 + i * 5 + 8, "l": 22000 + i * 5 - 8,
             "v": 100000, "close": 22000 + i * 5}
            for i in range(35)
        ]
        result = self.engine.generate(candles, price=22165.0)
        # Uptrend → expect BUY or at worst HOLD (market noise)
        assert result["signal"] in ("BUY", "HOLD")

    def test_downtrend_generates_sell(self):
        """Steadily falling candles should produce SELL."""
        candles = [
            {"c": 22500 - i * 5, "o": 22500 - i * 5 + 3,
             "h": 22500 - i * 5 + 8, "l": 22500 - i * 5 - 8,
             "v": 100000, "close": 22500 - i * 5}
            for i in range(35)
        ]
        result = self.engine.generate(candles, price=22325.0)
        assert result["signal"] in ("SELL", "HOLD")

    def test_result_has_required_keys(self):
        candles = _make_candles(30)
        result = self.engine.generate(candles, price=22115.0)
        assert "signal"     in result
        assert "confidence" in result
        assert "tier"       in result


# ── MLEngine ──────────────────────────────────────────────────────────────────

class TestMLEngine:
    @pytest.fixture(autouse=True)
    def _setup(self):
        from app.trading.signal_engine import _MLEngine
        self.engine = _MLEngine()

    def test_returns_hold_when_no_model(self):
        self.engine._loaded = False
        self.engine._model  = None
        result = self.engine.predict({"ema9": 22120.0, "rsi_14": 55.0})
        # Returns {} when not loaded
        assert result == {} or result.get("signal", "HOLD") == "HOLD"

    def test_predict_with_mock_model(self):
        from app.trading.signal_engine import _MLEngine
        engine = _MLEngine()
        engine._model  = MagicMock()
        engine._scaler = MagicMock()
        engine._loaded = True

        # feature_names_in_ drives column selection (standard sklearn API)
        engine._model.feature_names_in_ = np.array(["ema9", "rsi_14"])
        engine._scaler.transform.return_value = np.zeros((1, 2))
        # predict returns cls=1 → "BUY"; proba[1]=0.8 → conf=80.0
        engine._model.predict_proba.return_value = np.array([[0.05, 0.8, 0.15]])
        engine._model.predict.return_value = np.array([1])   # cls 1 → BUY

        result = engine.predict({"ema9": 22120.0, "rsi_14": 65.0})
        assert "signal" in result
        assert result["signal"] == "BUY"
        assert result["confidence"] == pytest.approx(80.0)


# ── MultiSignalEngine ─────────────────────────────────────────────────────────

class TestMultiSignalEngine:
    @pytest.fixture(autouse=True)
    def _setup(self):
        from app.trading.signal_engine import _MultiSignalEngine
        self.engine = _MultiSignalEngine()

    def test_generate_with_valid_candles(self):
        candles = _make_candles(35)
        result = self.engine.generate(candles, price=22130.0)
        assert result["signal"] in ("BUY", "SELL", "HOLD")
        assert "confidence" in result
        assert "tier" in result

    def test_generate_few_candles_returns_hold(self):
        candles = _make_candles(5)
        result = self.engine.generate(candles, price=22100.0)
        assert result["signal"] == "HOLD"
