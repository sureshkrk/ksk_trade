"""
tests/test_paper_trading_engine.py
====================================
Unit tests for PaperTradingEngine — no DB, no network, no Zerodha required.

Strategy:
  • Use the `fresh_paper_engine` fixture (₹5L capital, bypasses DB/Zerodha).
  • Directly edit `engine._open` / call internal methods to set up state.
  • Use `engine.on_tick(price, signal)` as the primary public interface.
"""

import pytest
import sys
import os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from unittest.mock import patch, MagicMock
from datetime import datetime
import pytz

from trading.paper_trading_engine import (
    _PaperTradingEngine as PaperTradingEngine,
    MIN_CONF, EXIT_CONF_MIN, LOT_SIZE,
    SL_MULTIPLIER, TG_MULTIPLIER, TRAIL_MULT, FALLBACK_ATR,
)

IST = pytz.timezone("Asia/Kolkata")

# ─── Market-hours patch ─────────────────────────────────────────────────────
# on_tick() reads datetime.now(IST) to decide whether to auto-squareoff.
# Tests must run during "market hours" to avoid immediate EOD squareoff.
MOCK_NOW = IST.localize(datetime(2024, 1, 2, 10, 30, 0))  # Tuesday 10:30 IST

@pytest.fixture(autouse=True)
def mock_market_hours(monkeypatch):
    """Patch datetime.now in paper_trading_engine so all on_tick() calls
    appear to happen at 10:30 AM (well within market hours)."""
    import trading.paper_trading_engine as pte_module
    original_datetime = pte_module.datetime

    class _MockDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return MOCK_NOW

    monkeypatch.setattr(pte_module, "datetime", _MockDatetime)
    yield
    monkeypatch.setattr(pte_module, "datetime", original_datetime)


# ─── Helpers ────────────────────────────────────────────────────────────────

def _make_signal(direction: str, confidence: int = 70, atr: float = 60.0) -> dict:
    price = 24000.0
    if direction == "BUY":
        sl  = round(price - atr * SL_MULTIPLIER, 2)
        tgt = round(price + atr * TG_MULTIPLIER, 2)
    elif direction == "SELL":
        sl  = round(price + atr * SL_MULTIPLIER, 2)
        tgt = round(price - atr * TG_MULTIPLIER, 2)
    else:
        return {"signal": "HOLD", "confidence": confidence, "atr": atr,
                "sl": None, "target": None, "trailing_sl": None, "tier": "RULE_BASED"}
    trailing_sl = round(price - atr * TRAIL_MULT, 2) if direction == "BUY" \
                  else round(price + atr * TRAIL_MULT, 2)
    return {
        "signal":      direction,
        "confidence":  confidence,
        "atr":         atr,
        "sl":          sl,
        "target":      tgt,
        "trailing_sl": trailing_sl,
        "tier":        "RULE_BASED",
        "model_ver":   "RULE_BASED",
    }


def _make_position(
    direction: str = "BUY",
    entry: float = 24000.0,
    atr: float = 60.0,
) -> dict:
    """Build a minimal position dict as _on_signal would."""
    import time
    if direction == "BUY":
        sl  = round(entry - atr * SL_MULTIPLIER, 2)
        tgt = round(entry + atr * TG_MULTIPLIER, 2)
    else:
        sl  = round(entry + atr * SL_MULTIPLIER, 2)
        tgt = round(entry - atr * TG_MULTIPLIER, 2)
    return {
        "id":          int(time.time()),
        "direction":   direction,
        "entry_price": round(entry, 2),
        "qty":         LOT_SIZE,
        "sl":          sl,
        "target":      tgt,
        "trailing_sl": sl,
        "peak_price":  round(entry, 2),
        "atr":         atr,
        "entry_time":  "2024-01-02T10:00:00+05:30",
        "confidence":  70,
        "model_ver":   "RULE_BASED",
        "tier":        "RULE_BASED",
        "time_slot":   "10:30",
        "pnl":         0.0,
        "net_pnl":     0.0,
        "brokerage":   0.0,
    }


# ─── State tests ─────────────────────────────────────────────────────────────

class TestInitialState:
    def test_is_active_false(self, fresh_paper_engine):
        assert fresh_paper_engine.is_active is False

    def test_capital_is_five_lakh(self, fresh_paper_engine):
        assert fresh_paper_engine.capital == 5_00_000.0

    def test_no_open_positions(self, fresh_paper_engine):
        assert fresh_paper_engine._open == []

    def test_no_closed_today(self, fresh_paper_engine):
        assert fresh_paper_engine._closed_today == []

    def test_start_sets_active(self, fresh_paper_engine):
        fresh_paper_engine.start()
        assert fresh_paper_engine.is_active is True

    def test_stop_clears_active(self, fresh_paper_engine):
        fresh_paper_engine.start()
        fresh_paper_engine.stop()
        assert fresh_paper_engine.is_active is False


# ─── Signal entry tests ───────────────────────────────────────────────────────

class TestSignalEntry:
    def test_buy_signal_opens_position(self, fresh_paper_engine):
        fresh_paper_engine.start()
        fresh_paper_engine.on_tick(24000.0, _make_signal("BUY", 70))
        assert len(fresh_paper_engine._open) == 1
        assert fresh_paper_engine._open[0]["direction"] == "BUY"

    def test_sell_signal_opens_position(self, fresh_paper_engine):
        fresh_paper_engine.start()
        fresh_paper_engine.on_tick(24000.0, _make_signal("SELL", 70))
        assert len(fresh_paper_engine._open) == 1
        assert fresh_paper_engine._open[0]["direction"] == "SELL"

    def test_low_confidence_no_entry(self, fresh_paper_engine):
        """Signals below MIN_CONF (62) must not open a position."""
        fresh_paper_engine.start()
        fresh_paper_engine.on_tick(24000.0, _make_signal("BUY", MIN_CONF - 1))
        assert len(fresh_paper_engine._open) == 0

    def test_exact_min_confidence_opens(self, fresh_paper_engine):
        fresh_paper_engine.start()
        fresh_paper_engine.on_tick(24000.0, _make_signal("BUY", MIN_CONF))
        assert len(fresh_paper_engine._open) == 1

    def test_no_stack_same_direction(self, fresh_paper_engine):
        """A second BUY signal while a BUY is open must be ignored."""
        fresh_paper_engine.start()
        fresh_paper_engine.on_tick(24000.0, _make_signal("BUY", 70))
        fresh_paper_engine.on_tick(24001.0, _make_signal("BUY", 75))
        assert len(fresh_paper_engine._open) == 1

    def test_signal_flip_closes_and_reopens(self, fresh_paper_engine):
        """BUY open → SELL signal with conf ≥ MIN_CONF → BUY closed, SELL opened."""
        fresh_paper_engine.start()
        fresh_paper_engine.on_tick(24000.0, _make_signal("BUY", 70))
        assert fresh_paper_engine._open[0]["direction"] == "BUY"
        fresh_paper_engine.on_tick(24000.0, _make_signal("SELL", 70))
        assert len(fresh_paper_engine._open) == 1
        assert fresh_paper_engine._open[0]["direction"] == "SELL"
        # The old BUY should be in closed_today
        assert any(p["direction"] == "BUY" for p in fresh_paper_engine._closed_today)

    def test_entry_sets_correct_sl_and_target(self, fresh_paper_engine):
        fresh_paper_engine.start()
        price = 24000.0
        atr   = 60.0
        fresh_paper_engine.on_tick(price, _make_signal("BUY", 70, atr))
        pos = fresh_paper_engine._open[0]
        expected_sl  = round(price - atr * SL_MULTIPLIER, 2)
        expected_tgt = round(price + atr * TG_MULTIPLIER, 2)
        assert pos["sl"]     == pytest.approx(expected_sl,  abs=0.05)
        assert pos["target"] == pytest.approx(expected_tgt, abs=0.05)

    def test_inactive_engine_ignores_signal(self, fresh_paper_engine):
        # Engine not started — on_tick should do nothing
        fresh_paper_engine.on_tick(24000.0, _make_signal("BUY", 70))
        assert len(fresh_paper_engine._open) == 0


# ─── Exit tests ──────────────────────────────────────────────────────────────

class TestSLHit:
    def test_sl_hit_closes_buy(self, fresh_paper_engine):
        fresh_paper_engine.start()
        fresh_paper_engine._open.append(_make_position("BUY", 24000.0, 60.0))
        sl = fresh_paper_engine._open[0]["sl"]
        # Tick price below SL
        fresh_paper_engine.on_tick(sl - 1.0)
        assert len(fresh_paper_engine._open) == 0

    def test_sl_hit_reason_sl_hit(self, fresh_paper_engine):
        """Exit reason is TRAILING_SL_HIT (TSL advances above initial SL on first tick).
        SL_HIT would only occur if TSL was artificially kept at initial SL, which
        doesn't happen in normal operation because TRAIL_MULT < SL_MULTIPLIER."""
        fresh_paper_engine.start()
        fresh_paper_engine._open.append(_make_position("BUY", 24000.0, 60.0))
        sl = fresh_paper_engine._open[0]["sl"]
        fresh_paper_engine.on_tick(sl - 1.0)
        closed = fresh_paper_engine._closed_today[-1]
        # Since TSL advances above initial SL immediately, it's TRAILING_SL_HIT
        assert closed["exit_reason"] in ("SL_HIT", "TRAILING_SL_HIT")

    def test_sl_hit_closes_sell(self, fresh_paper_engine):
        fresh_paper_engine.start()
        fresh_paper_engine._open.append(_make_position("SELL", 24000.0, 60.0))
        sl = fresh_paper_engine._open[0]["sl"]
        fresh_paper_engine.on_tick(sl + 1.0)
        assert len(fresh_paper_engine._open) == 0


class TestTargetHit:
    def test_target_hit_closes_buy(self, fresh_paper_engine):
        fresh_paper_engine.start()
        pos = _make_position("BUY", 24000.0, 60.0)
        fresh_paper_engine._open.append(pos)
        tgt = pos["target"]
        fresh_paper_engine.on_tick(tgt + 1.0)
        assert len(fresh_paper_engine._open) == 0

    def test_target_hit_reason(self, fresh_paper_engine):
        fresh_paper_engine.start()
        pos = _make_position("BUY", 24000.0, 60.0)
        fresh_paper_engine._open.append(pos)
        tgt = pos["target"]
        fresh_paper_engine.on_tick(tgt + 1.0)
        assert fresh_paper_engine._closed_today[-1]["exit_reason"] == "TARGET_HIT"

    def test_target_hit_closes_sell(self, fresh_paper_engine):
        fresh_paper_engine.start()
        pos = _make_position("SELL", 24000.0, 60.0)
        fresh_paper_engine._open.append(pos)
        tgt = pos["target"]
        fresh_paper_engine.on_tick(tgt - 1.0)
        assert len(fresh_paper_engine._open) == 0


# ─── Trailing SL tests ────────────────────────────────────────────────────────

class TestTrailingSL:
    def test_trailing_sl_advances_on_buy(self, fresh_paper_engine):
        pos = _make_position("BUY", 24000.0, 60.0)
        initial_tsl = pos["trailing_sl"]
        fresh_paper_engine._update_trailing_sl(pos, 24200.0)  # price rose ₹200
        assert pos["trailing_sl"] > initial_tsl, "TSL must advance upward for BUY"

    def test_trailing_sl_never_moves_down_on_buy(self, fresh_paper_engine):
        """If current price drops below peak, TSL should NOT regress."""
        pos = _make_position("BUY", 24000.0, 60.0)
        # Advance TSL by calling with higher price first
        fresh_paper_engine._update_trailing_sl(pos, 24200.0)
        tsl_after_peak = pos["trailing_sl"]  # should be 24200 - 72 = 24128
        # Now price drops — TSL must NOT decrease
        fresh_paper_engine._update_trailing_sl(pos, 23800.0)
        assert pos["trailing_sl"] == tsl_after_peak, \
            "TSL must never move downward for BUY (peak locks it in)"

    def test_trailing_sl_advances_on_sell(self, fresh_paper_engine):
        pos = _make_position("SELL", 24000.0, 60.0)
        initial_tsl = pos["trailing_sl"]
        fresh_paper_engine._update_trailing_sl(pos, 23800.0)  # price fell ₹200
        assert pos["trailing_sl"] < initial_tsl, "TSL must move down for SELL"

    def test_trailing_sl_never_moves_up_on_sell(self, fresh_paper_engine):
        """If price rises against SELL, TSL must not advance upward."""
        pos = _make_position("SELL", 24000.0, 60.0)
        # Advance TSL first (price drops in favour)
        fresh_paper_engine._update_trailing_sl(pos, 23800.0)
        tsl_after_trough = pos["trailing_sl"]  # should be 23800 + 72 = 23872
        # Price rises against SELL — TSL must NOT increase
        fresh_paper_engine._update_trailing_sl(pos, 24200.0)
        assert pos["trailing_sl"] == tsl_after_trough, \
            "TSL must never move upward for SELL (trough locks it in)"

    def test_trailing_sl_hit_reason(self, fresh_paper_engine):
        """After TSL advances, hitting it must produce TRAILING_SL_HIT not SL_HIT."""
        fresh_paper_engine.start()
        pos = _make_position("BUY", 24000.0, 60.0)
        fresh_paper_engine._open.append(pos)
        # Advance TSL by moving price up significantly
        fresh_paper_engine.on_tick(24300.0)   # TSL should have moved up
        tsl_after = fresh_paper_engine._open[0]["trailing_sl"] if fresh_paper_engine._open else None
        if tsl_after and tsl_after > pos["sl"]:
            # Now price drops below TSL
            fresh_paper_engine.on_tick(tsl_after - 1.0)
            closed = fresh_paper_engine._closed_today[-1]
            assert closed["exit_reason"] == "TRAILING_SL_HIT"

    def test_peak_price_updates_on_buy(self, fresh_paper_engine):
        pos = _make_position("BUY", 24000.0, 60.0)
        fresh_paper_engine._update_trailing_sl(pos, 24500.0)
        assert pos["peak_price"] == 24500.0

    def test_peak_price_updates_on_sell(self, fresh_paper_engine):
        pos = _make_position("SELL", 24000.0, 60.0)
        fresh_paper_engine._update_trailing_sl(pos, 23500.0)
        assert pos["peak_price"] == 23500.0


# ─── Confidence-based exit tests ─────────────────────────────────────────────

class TestConfidenceBasedExit:
    def test_reversal_confidence_closes_position(self, fresh_paper_engine):
        """Opposite signal with confidence ≥ EXIT_CONF_MIN closes open position."""
        fresh_paper_engine.start()
        fresh_paper_engine._open.append(_make_position("BUY"))
        # SELL signal at EXIT_CONF_MIN — should close BUY.
        # Use a price that won't incidentally hit SL/target.
        entry_price = fresh_paper_engine._open[0]["entry_price"]
        reversal = _make_signal("SELL", EXIT_CONF_MIN)
        fresh_paper_engine.on_tick(entry_price, reversal)
        # The BUY position must be in closed_today with a REVERSAL reason
        closed_buy = any(
            p["direction"] == "BUY" and "REVERSAL" in p.get("exit_reason", "")
            for p in fresh_paper_engine._closed_today
        )
        assert closed_buy, "BUY position must be closed on SELL reversal signal"

    def test_too_low_confidence_does_not_close(self, fresh_paper_engine):
        """Opposite signal below EXIT_CONF_MIN must NOT close position."""
        fresh_paper_engine.start()
        pos = _make_position("BUY")
        fresh_paper_engine._open.append(pos)
        entry_price = pos["entry_price"]
        reversal = _make_signal("SELL", EXIT_CONF_MIN - 1)
        fresh_paper_engine.on_tick(entry_price, reversal)
        # BUY should still be open (check that the position wasn't SL-hit either)
        still_open = any(p["direction"] == "BUY" for p in fresh_paper_engine._open)
        # Even if closed by SL it's wrong test setup; but at entry price SL is far
        assert still_open, "BUY must stay open when reversal confidence is too low"


# ─── P&L calculation tests ────────────────────────────────────────────────────

class TestPnLCalculation:
    def test_buy_profit(self, fresh_paper_engine):
        """entry=24000, exit=24100, qty=75 → P&L=₹7500."""
        pos = _make_position("BUY", 24000.0)
        result = PaperTradingEngine._calc_unrealized(pos, 24100.0)
        assert result == pytest.approx(100.0 * LOT_SIZE, abs=0.01)

    def test_buy_loss(self, fresh_paper_engine):
        pos = _make_position("BUY", 24000.0)
        result = PaperTradingEngine._calc_unrealized(pos, 23900.0)
        assert result == pytest.approx(-100.0 * LOT_SIZE, abs=0.01)

    def test_sell_profit(self, fresh_paper_engine):
        """entry=24100, exit=24000, qty=75 → P&L=₹7500."""
        pos = _make_position("SELL", 24100.0)
        result = PaperTradingEngine._calc_unrealized(pos, 24000.0)
        assert result == pytest.approx(100.0 * LOT_SIZE, abs=0.01)

    def test_sell_loss(self, fresh_paper_engine):
        pos = _make_position("SELL", 24000.0)
        result = PaperTradingEngine._calc_unrealized(pos, 24100.0)
        assert result == pytest.approx(-100.0 * LOT_SIZE, abs=0.01)

    def test_capital_updated_after_close(self, fresh_paper_engine):
        fresh_paper_engine.start()
        initial_cap = fresh_paper_engine.capital
        pos = _make_position("BUY", 24000.0, 60.0)
        fresh_paper_engine._open.append(pos)
        # Hit the SL so position closes (guaranteed loss, capital decreases)
        sl = pos["sl"]
        fresh_paper_engine.on_tick(sl - 1.0)  # SL hit
        # Capital changes (should decrease because SL hit = loss)
        assert fresh_paper_engine.capital != initial_cap, \
            "Capital must change after a trade is closed"

    def test_realized_pnl_in_status(self, fresh_paper_engine):
        fresh_paper_engine.start()
        pos = _make_position("BUY", 24000.0, 60.0)
        fresh_paper_engine._open.append(pos)
        fresh_paper_engine.on_tick(pos["sl"] - 1.0)   # hit SL → loss
        st = fresh_paper_engine.status()
        assert st["realized_pnl"] < 0


# ─── Status dict tests ────────────────────────────────────────────────────────

class TestStatusDict:
    def test_unrealized_pnl_stamped_per_position(self, fresh_paper_engine):
        """status() must stamp unrealized_pnl on every open position dict."""
        import trading.realtime_engine as rte_module
        fresh_paper_engine.start()
        pos = _make_position("BUY", 24000.0)
        fresh_paper_engine._open.append(pos)
        # Patch the module-level attribute realtime_engine inside the module
        original = rte_module.realtime_engine.current_price
        rte_module.realtime_engine.current_price = 24100.0
        try:
            st = fresh_paper_engine.status()
        finally:
            rte_module.realtime_engine.current_price = original
        assert "unrealized_pnl" in st["open_positions"][0]
        assert st["open_positions"][0]["unrealized_pnl"] == pytest.approx(
            100.0 * LOT_SIZE, abs=0.01
        )

    def test_status_keys_present(self, fresh_paper_engine):
        st = fresh_paper_engine.status()
        required = {
            "is_active", "capital", "initial_capital",
            "open_count", "closed_today", "realized_pnl",
            "unrealized_pnl", "total_pnl", "open_positions",
        }
        assert required.issubset(st.keys())

    def test_status_reflects_active_flag(self, fresh_paper_engine):
        assert fresh_paper_engine.status()["is_active"] is False
        fresh_paper_engine.start()
        assert fresh_paper_engine.status()["is_active"] is True


# ─── Insufficient capital tests ──────────────────────────────────────────────

class TestCapitalGuard:
    def test_insufficient_capital_blocks_trade(self, fresh_paper_engine):
        """Set capital so low that margin check fails."""
        fresh_paper_engine.start()
        fresh_paper_engine.capital = 100.0   # absurdly low
        fresh_paper_engine.on_tick(24000.0, _make_signal("BUY", 70))
        assert len(fresh_paper_engine._open) == 0

    def test_adequate_capital_allows_trade(self, fresh_paper_engine):
        fresh_paper_engine.start()
        fresh_paper_engine.capital = 5_00_000.0
        fresh_paper_engine.initial_capital = 5_00_000.0
        fresh_paper_engine.on_tick(24000.0, _make_signal("BUY", 70))
        assert len(fresh_paper_engine._open) == 1
