"""
tests/test_zerodha_live.py
============================
End-to-end live tests that run ONLY after real Zerodha credentials are set.

ALL tests in this file are marked @pytest.mark.zerodha and will be
SKIPPED automatically unless ZERODHA_ACCESS_TOKEN is a real (non-placeholder)
value in the environment.

Run after completing the Zerodha auth flow:
    pytest tests/test_zerodha_live.py -v

Normal CI run (skips this file entirely):
    pytest tests/ -m "not zerodha"
"""

import pytest
import sys
import os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))


# ─── Connection & Auth ────────────────────────────────────────────────────────

@pytest.mark.zerodha
class TestZerodhaAuth:
    def test_client_is_connected(self):
        from utils.zerodha_client import zerodha_client
        assert zerodha_client.is_connected is True

    def test_profile_returns_dict(self):
        from utils.zerodha_client import zerodha_client
        profile = zerodha_client.get_profile()
        assert isinstance(profile, dict)

    def test_profile_has_user_id(self):
        from utils.zerodha_client import zerodha_client
        profile = zerodha_client.get_profile()
        assert "user_id" in profile
        assert len(profile["user_id"]) > 0

    def test_profile_has_username(self):
        from utils.zerodha_client import zerodha_client
        profile = zerodha_client.get_profile()
        assert "user_name" in profile or "name" in profile

    def test_user_type_is_individual(self):
        from utils.zerodha_client import zerodha_client
        profile = zerodha_client.get_profile()
        user_type = profile.get("user_type", "")
        # Retail accounts are "individual"; firms are "corporate"
        assert user_type in ("individual", "corporate", ""), \
            f"Unexpected user_type: {user_type}"


# ─── Margins ─────────────────────────────────────────────────────────────────

@pytest.mark.zerodha
class TestZerodhaMargins:
    def test_margins_not_none(self):
        from utils.zerodha_client import zerodha_client
        assert zerodha_client.get_margins() is not None

    def test_margins_has_equity_key(self):
        from utils.zerodha_client import zerodha_client
        margins = zerodha_client.get_margins()
        assert "equity" in margins

    def test_equity_has_available(self):
        from utils.zerodha_client import zerodha_client
        margins = zerodha_client.get_margins()
        assert "available" in margins["equity"]

    def test_live_balance_is_non_negative(self):
        from utils.zerodha_client import zerodha_client
        margins = zerodha_client.get_margins()
        balance = float(margins["equity"]["available"].get("live_balance", 0))
        assert balance >= 0, f"Live balance must be >= 0, got {balance}"

    def test_commodity_key_present_or_absent(self):
        """We only trade equity, but commodity key (if present) must be dict."""
        from utils.zerodha_client import zerodha_client
        margins = zerodha_client.get_margins()
        if "commodity" in margins:
            assert isinstance(margins["commodity"], dict)


# ─── NIFTY market data ────────────────────────────────────────────────────────

@pytest.mark.zerodha
class TestZerodhaNiftyData:
    def test_ohlc_not_none(self):
        from utils.zerodha_client import zerodha_client
        assert zerodha_client.get_nifty_ohlc() is not None

    def test_ohlc_has_last_price(self):
        from utils.zerodha_client import zerodha_client
        ohlc = zerodha_client.get_nifty_ohlc()
        assert "last_price" in ohlc

    def test_last_price_is_numeric(self):
        from utils.zerodha_client import zerodha_client
        ohlc = zerodha_client.get_nifty_ohlc()
        price = float(ohlc["last_price"])
        assert isinstance(price, float)

    def test_nifty_price_in_sane_range(self):
        """NIFTY should be 15,000–35,000 for the foreseeable future."""
        from utils.zerodha_client import zerodha_client
        ohlc = zerodha_client.get_nifty_ohlc()
        price = float(ohlc["last_price"])
        assert 15_000 < price < 35_000, \
            f"NIFTY price {price} outside 15000–35000 safety range"

    def test_ohlc_high_gte_low(self):
        from utils.zerodha_client import zerodha_client
        ohlc = zerodha_client.get_nifty_ohlc()
        if "ohlc" in ohlc:
            high = float(ohlc["ohlc"].get("high", 0))
            low  = float(ohlc["ohlc"].get("low",  0))
            if high > 0 and low > 0:
                assert high >= low, f"OHLC high {high} < low {low}"


# ─── Paper order placement ────────────────────────────────────────────────────

@pytest.mark.zerodha
class TestZerodhaOrders:
    def test_place_order_paper_mode_returns_paper_id(self):
        """In PAPER mode, place_order returns 'PAPER_<timestamp>' string."""
        from utils.zerodha_client import zerodha_client
        from config.settings import config
        if config.trading.mode != "PAPER":
            pytest.skip("System is in LIVE mode — not placing a real order in test")
        order_id = zerodha_client.place_order("BUY", 24000.0, 75)
        assert isinstance(order_id, str), "order_id must be a string"
        assert order_id.startswith("PAPER_"), \
            f"Expected PAPER_xxx in paper mode, got: {order_id}"

    def test_get_positions_returns_list(self):
        from utils.zerodha_client import zerodha_client
        positions = zerodha_client.get_positions()
        assert isinstance(positions, list)

    def test_positions_have_required_keys_if_any(self):
        """If any positions are open, each must have standard fields."""
        from utils.zerodha_client import zerodha_client
        positions = zerodha_client.get_positions()
        for pos in positions:
            for key in ("tradingsymbol", "quantity", "average_price"):
                assert key in pos, f"Position missing key '{key}': {pos}"


# ─── Realtime engine with Zerodha source ────────────────────────────────────

@pytest.mark.zerodha
@pytest.mark.slow
class TestRealtimeEngineZerodha:
    """Tests that the RealtimeEngine can successfully fetch data from Zerodha."""

    def test_fetch_zerodha_returns_valid_price(self):
        """RealtimeEngine._fetch_zerodha() should return a positive price."""
        from trading.realtime_engine import RealtimeEngine
        engine = RealtimeEngine.__new__(RealtimeEngine)
        engine.__init__()
        price = engine._fetch_zerodha()
        if price is None:
            pytest.skip("Zerodha returned None — may be outside market hours")
        assert isinstance(price, float)
        assert price > 0, f"Expected positive price, got {price}"

    def test_zerodha_data_source_set_after_fetch(self):
        from trading.realtime_engine import RealtimeEngine
        import threading
        engine = RealtimeEngine.__new__(RealtimeEngine)
        engine.__init__()
        price = engine._fetch_zerodha()
        if price is None:
            pytest.skip("Zerodha returned None — may be outside market hours")
        engine.current_price = price
        engine.data_source   = "ZERODHA"
        snap = engine.snapshot()
        assert snap["data_source"] == "ZERODHA"


# ─── Notification service Zerodha connection alert ──────────────────────────

@pytest.mark.zerodha
class TestNotificationZerodhaAlert:
    def test_zerodha_connected_alert_does_not_raise(self):
        """Sending a Zerodha-connected notification must never raise synchronously."""
        from utils.notification_service import notify
        try:
            notify.zerodha_connected("TestUser")
        except Exception as e:
            pytest.fail(f"notify.zerodha_connected raised: {e}")
