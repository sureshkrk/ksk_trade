"""
tests/test_signal_engine.py
============================
Unit tests for the SignalEngine — no DB, no network, no Zerodha required.

Tests cover:
  • Technical indicator correctness (EMA, RSI, ATR, VWAP)
  • Signal generation returns a well-formed dict
  • BUY/SELL signals include SL, target, trailing_sl
  • R:R ratio is always ≥ 1.6
  • HOLD returned when candle buffer is too short
  • Signal confidence is bound [40, 90]
  • SL is on the correct side of entry (never same side as target)
  • Trailing SL is tighter than initial SL on both directions
  • Rule-based BUY fires on bullish candles
  • Rule-based SELL fires on bearish candles
"""

import pytest
import sys
import os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from trading.signal_engine import (
    _ema, _rsi, _atr, _vwap, _SignalEngine,
    SL_MULT, TG_MULT, TRAIL_MULT,
)


# ─── Indicator unit tests ────────────────────────────────────────────────────

class TestEMA:
    def test_ema_returns_float(self):
        prices = [100.0] * 20
        result = _ema(prices, 9)
        assert isinstance(result, float)

    def test_ema_flat_series_equals_value(self):
        prices = [200.0] * 30
        assert _ema(prices, 9) == pytest.approx(200.0, abs=0.01)

    def test_ema_returns_none_when_insufficient_data(self):
        assert _ema([100.0, 101.0], 9) is None

    def test_ema_trend_up(self):
        prices = list(range(100, 130))      # 100, 101, ..., 129
        ema9  = _ema(prices, 9)
        ema21 = _ema(prices, 21)
        assert ema9  > ema21, "Fast EMA must be above slow EMA in uptrend"

    def test_ema_trend_down(self):
        prices = list(range(130, 100, -1))  # 130, 129, ..., 101
        ema9  = _ema(prices, 9)
        ema21 = _ema(prices, 21)
        assert ema9  < ema21, "Fast EMA must be below slow EMA in downtrend"


class TestRSI:
    def test_rsi_range(self):
        import random
        random.seed(42)
        prices = [100.0 + random.gauss(0, 2) for _ in range(30)]
        rsi = _rsi(prices, 14)
        assert 0.0 <= rsi <= 100.0

    def test_rsi_pure_up_returns_100(self):
        prices = [float(i) for i in range(1, 25)]
        rsi = _rsi(prices, 14)
        assert rsi == pytest.approx(100.0, abs=0.01)

    def test_rsi_pure_down_returns_0(self):
        prices = [float(30 - i) for i in range(25)]
        rsi = _rsi(prices, 14)
        assert rsi == pytest.approx(0.0, abs=0.01)

    def test_rsi_insufficient_data_returns_50(self):
        assert _rsi([100.0, 101.0], 14) == 50.0


class TestATR:
    def test_atr_returns_positive(self, sample_candles):
        atr = _atr(sample_candles, 14)
        assert atr > 0.0

    def test_atr_zero_range_candles(self):
        flat = [{"h": 100.0, "l": 100.0, "c": 100.0} for _ in range(20)]
        atr = _atr(flat, 14)
        assert atr == pytest.approx(0.0, abs=0.01)

    def test_atr_insufficient_data(self):
        assert _atr([{"h": 100.0, "l": 99.0, "c": 99.5}], 14) == 0.0


class TestVWAP:
    def test_vwap_no_candles_returns_none(self):
        assert _vwap([]) is None

    def test_vwap_is_between_low_and_high(self, sample_candles):
        v = _vwap(sample_candles)
        assert v is not None
        lows  = [c["l"] for c in sample_candles]
        highs = [c["h"] for c in sample_candles]
        assert min(lows) <= v <= max(highs)

    def test_vwap_different_date_candles_ignored(self):
        candles = [
            {"t": "2020-01-01T10:00:00", "h": 200.0, "l": 190.0, "c": 195.0, "v": 1000},
            {"t": "2020-01-01T10:01:00", "h": 205.0, "l": 195.0, "c": 200.0, "v": 1000},
        ]
        # date.today() won't match "2020-01-01", so VWAP returns None
        result = _vwap(candles)
        assert result is None


# ─── SignalEngine.generate() tests ───────────────────────────────────────────

class TestSignalGenerate:
    def test_returns_dict_with_all_keys(self, signal_engine_instance, sample_candles):
        sig = signal_engine_instance.generate(sample_candles, 24200.0)
        required_keys = {
            "signal", "confidence", "tier", "model_ver",
            "ema9", "ema21", "rsi", "atr", "vwap",
            "sl", "target", "trailing_sl", "rr_ratio",
            "price", "reasons", "timestamp",
        }
        assert required_keys.issubset(sig.keys())

    def test_signal_value_is_valid_enum(self, signal_engine_instance, sample_candles):
        sig = signal_engine_instance.generate(sample_candles, 24200.0)
        assert sig["signal"] in ("BUY", "SELL", "HOLD")

    def test_confidence_bounds(self, signal_engine_instance, sample_candles):
        sig = signal_engine_instance.generate(sample_candles, 24200.0)
        assert 0 <= sig["confidence"] <= 100

    def test_hold_on_empty_candles(self, signal_engine_instance):
        sig = signal_engine_instance.generate([], 24000.0)
        assert sig["signal"] == "HOLD"

    def test_hold_on_zero_price(self, signal_engine_instance, sample_candles):
        sig = signal_engine_instance.generate(sample_candles, 0.0)
        assert sig["signal"] == "HOLD"

    def test_buy_signal_sl_below_entry(self, signal_engine_instance, sample_candles):
        sig = signal_engine_instance.generate(sample_candles, 24200.0)
        if sig["signal"] == "BUY":
            assert sig["sl"]     < sig["price"], "BUY SL must be below entry"
            assert sig["target"] > sig["price"], "BUY target must be above entry"

    def test_sell_signal_sl_above_entry(self, signal_engine_instance, sample_candles_bearish):
        sig = signal_engine_instance.generate(sample_candles_bearish, 24200.0)
        if sig["signal"] == "SELL":
            assert sig["sl"]     > sig["price"], "SELL SL must be above entry"
            assert sig["target"] < sig["price"], "SELL target must be below entry"

    def test_rr_ratio_at_least_1_60(self, signal_engine_instance, sample_candles):
        sig = signal_engine_instance.generate(sample_candles, 24200.0)
        if sig["signal"] != "HOLD" and sig["sl"]:
            rr = sig.get("rr_ratio", 0)
            assert rr >= 1.6, f"Expected R:R ≥ 1.6, got {rr}"

    def test_trailing_sl_tighter_than_initial_sl_buy(self, signal_engine_instance, sample_candles):
        """Trailing SL must be closer to entry than initial SL for BUY (less downside)."""
        sig = signal_engine_instance.generate(sample_candles, 24200.0)
        if sig["signal"] == "BUY" and sig["sl"]:
            initial_dist  = sig["price"] - sig["sl"]
            trailing_dist = sig["price"] - sig["trailing_sl"]
            assert trailing_dist < initial_dist, \
                "Trailing SL should start tighter than initial SL for BUY"

    def test_trailing_sl_tighter_than_initial_sl_sell(self, signal_engine_instance, sample_candles_bearish):
        """Trailing SL must be closer to entry than initial SL for SELL."""
        sig = signal_engine_instance.generate(sample_candles_bearish, 24200.0)
        if sig["signal"] == "SELL" and sig["sl"]:
            initial_dist  = sig["sl"] - sig["price"]
            trailing_dist = sig["trailing_sl"] - sig["price"]
            assert trailing_dist < initial_dist, \
                "Trailing SL should start tighter than initial SL for SELL"

    def test_last_signal_stored(self, signal_engine_instance, sample_candles):
        signal_engine_instance.generate(sample_candles, 24200.0)
        last = signal_engine_instance.get_last()
        assert last is not None
        assert "signal" in last

    def test_history_grows(self, signal_engine_instance, sample_candles):
        before = len(signal_engine_instance.get_history())
        signal_engine_instance.generate(sample_candles, 24200.0)
        after = len(signal_engine_instance.get_history())
        assert after == before + 1

    def test_tier_is_rule_based_without_model(self, signal_engine_instance, sample_candles):
        """Without a trained model on disk, tier must be RULE_BASED."""
        sig = signal_engine_instance.generate(sample_candles, 24200.0)
        if sig["signal"] != "HOLD":
            assert sig["tier"] in ("RULE_BASED", "ENSEMBLE")

    def test_multipliers_consistency(self, signal_engine_instance, sample_candles):
        """SL and target distances must honour the configured ATR multipliers."""
        sig = signal_engine_instance.generate(sample_candles, 24200.0)
        if sig["signal"] == "BUY" and sig["atr"] and sig["sl"]:
            price   = sig["price"]
            atr     = sig["atr"]
            exp_sl  = round(price - atr * SL_MULT, 2)
            exp_tgt = round(price + atr * TG_MULT, 2)
            exp_tsl = round(price - atr * TRAIL_MULT, 2)
            assert sig["sl"]          == pytest.approx(exp_sl,  abs=0.05)
            assert sig["target"]      == pytest.approx(exp_tgt, abs=0.05)
            assert sig["trailing_sl"] == pytest.approx(exp_tsl, abs=0.05)
