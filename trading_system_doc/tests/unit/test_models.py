"""
tests/unit/test_models.py
=========================
Unit tests for Pydantic domain models: Candle, Signal, Trade.
"""

import pytest
from datetime import datetime
from app.models.candle import Candle
from app.models.signal import Signal
from app.models.trade import Trade


# ── Candle ────────────────────────────────────────────────────────────────────

class TestCandle:
    @pytest.fixture
    def candle(self, sample_candle_dict):
        # Candle model fields: candle_time, open, high, low, close, volume
        return Candle(
            candle_time=sample_candle_dict["candle_time"],
            open=sample_candle_dict["open"],
            high=sample_candle_dict["high"],
            low=sample_candle_dict["low"],
            close=sample_candle_dict["close"],
            volume=sample_candle_dict["volume"],
        )

    def test_valid_candle(self, candle):
        assert candle.close == 22130.60

    def test_candle_body_size(self, candle):
        assert candle.body == pytest.approx(abs(22130.60 - 22100.50), rel=1e-3)

    def test_candle_range(self, candle):
        assert candle.range == pytest.approx(22150.75 - 22080.25, rel=1e-3)

    def test_candle_is_bullish(self, candle):
        assert candle.is_bullish is True  # close >= open

    def test_candle_is_bearish(self, sample_candle_dict):
        c = Candle(
            candle_time=sample_candle_dict["candle_time"],
            open=22200.0,
            high=22200.0,
            low=22080.0,
            close=22100.0,
            volume=sample_candle_dict["volume"],
        )
        assert c.is_bullish is False

    def test_candle_negative_volume_invalid(self, sample_candle_dict):
        with pytest.raises(Exception):
            Candle(
                candle_time=sample_candle_dict["candle_time"],
                open=sample_candle_dict["open"],
                high=sample_candle_dict["high"],
                low=sample_candle_dict["low"],
                close=sample_candle_dict["close"],
                volume=-1,
            )

    def test_candle_zero_price_invalid(self, sample_candle_dict):
        with pytest.raises(Exception):
            Candle(
                candle_time=sample_candle_dict["candle_time"],
                open=0,  # must be > 0
                high=sample_candle_dict["high"],
                low=sample_candle_dict["low"],
                close=sample_candle_dict["close"],
                volume=1000,
            )


# ── Signal ────────────────────────────────────────────────────────────────────

class TestSignal:
    def test_buy_signal(self):
        sig = Signal(signal="BUY", confidence=85.0)
        assert sig.signal == "BUY"
        assert sig.is_actionable is True

    def test_hold_signal_not_actionable(self):
        sig = Signal(signal="HOLD", confidence=50.0)
        assert sig.is_actionable is False

    def test_low_confidence_not_actionable(self):
        # BUY but confidence below 62 threshold
        sig = Signal(signal="BUY", confidence=40.0)
        assert sig.is_actionable is False

    def test_signal_confidence_bounds(self):
        with pytest.raises(Exception):
            Signal(signal="BUY", confidence=150.0)  # > 100.0

    def test_sell_signal(self):
        sig = Signal(signal="SELL", confidence=78.0)
        assert sig.signal == "SELL"
        assert sig.is_actionable is True

    def test_invalid_signal_type(self):
        with pytest.raises(Exception):
            Signal(signal="UNKNOWN", confidence=80.0)


# ── Trade ─────────────────────────────────────────────────────────────────────

class TestTrade:
    def test_open_trade(self):
        trade = Trade(
            trade_type="BUY",
            entry_price=22130.60,
            quantity=65,
        )
        assert trade.status == "OPEN"
        assert trade.pnl is None

    def test_trade_net_pnl_profit(self):
        trade = Trade(trade_type="BUY", entry_price=22130.60, quantity=65)
        trade.exit_price = 22250.0
        pnl = trade.net_pnl
        assert pnl == pytest.approx((22250.0 - 22130.60) * 65, rel=1e-3)
        assert pnl > 0

    def test_trade_net_pnl_loss(self):
        trade = Trade(trade_type="BUY", entry_price=22130.60, quantity=65)
        trade.exit_price = 22000.0
        pnl = trade.net_pnl
        assert pnl < 0

    def test_trade_sell_net_pnl(self):
        trade = Trade(trade_type="SELL", entry_price=22130.60, quantity=65)
        trade.exit_price = 22000.0     # price fell, SELL wins
        assert trade.net_pnl > 0

    def test_trade_no_exit_price_zero_pnl(self):
        trade = Trade(trade_type="BUY", entry_price=22130.60, quantity=65)
        assert trade.net_pnl == 0.0

    def test_trade_zero_quantity_invalid(self):
        with pytest.raises(Exception):
            Trade(trade_type="BUY", entry_price=22130.60, quantity=0)

    def test_trade_zero_price_invalid(self):
        with pytest.raises(Exception):
            Trade(trade_type="BUY", entry_price=0.0, quantity=65)
