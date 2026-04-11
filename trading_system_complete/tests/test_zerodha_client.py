"""
tests/test_zerodha_client.py
==============================
Unit tests for ZerodhaClient.

Test structure:
  • Class TestZerodhaClientUnit — no credentials needed, pure unit tests
  • Class TestZerodhaClientLive — @pytest.mark.zerodha — requires ZERODHA_ACCESS_TOKEN

Run unit tests only:
    pytest tests/test_zerodha_client.py -m "not zerodha"

Run all (after key setup):
    pytest tests/test_zerodha_client.py
"""

import pytest
import sys
import os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))


# ─── Unit tests (no credentials needed) ──────────────────────────────────────

class TestZerodhaClientUnit:
    """These tests must pass even without any Zerodha credentials configured."""

    def test_import_does_not_crash(self):
        """Importing the module with placeholder credentials must not raise."""
        from utils.zerodha_client import ZerodhaClient   # noqa: F401

    def test_singleton_is_not_none(self):
        from utils.zerodha_client import zerodha_client
        assert zerodha_client is not None

    def test_is_configured_false_with_placeholders(self):
        """Factory .env has placeholder 'your_api_key_here' — is_configured must be False."""
        from utils.zerodha_client import zerodha_client
        # If real creds are set this test is a no-op, skip gracefully
        from config.settings import config
        if config.zerodha.api_key not in (None, "", "your_api_key_here") \
                and config.zerodha.is_configured:
            pytest.skip("Real credentials present — is_configured test skipped")
        assert zerodha_client.is_configured is False

    def test_is_connected_false_without_token(self):
        from utils.zerodha_client import zerodha_client
        from config.settings import config
        if config.zerodha.is_connected:
            pytest.skip("Access token already set — skip is_connected=False test")
        assert zerodha_client.is_connected is False

    def test_login_url_returns_empty_or_string(self):
        """login_url() returns empty string when not configured, or a valid https:// URL."""
        from utils.zerodha_client import zerodha_client
        result = zerodha_client.login_url()
        assert isinstance(result, str), "login_url() must always return a str"
        if zerodha_client.is_configured:
            assert result.startswith("https://")
        else:
            assert result == "", "unconfigured client must return empty string"

    def test_get_profile_returns_none_when_not_connected(self):
        from utils.zerodha_client import zerodha_client
        if zerodha_client.is_connected:
            pytest.skip("Connected — skip not-connected test")
        result = zerodha_client.get_profile()
        assert result is None

    def test_get_margins_raises_when_not_connected(self):
        """get_margins() raises RuntimeError when not connected."""
        from utils.zerodha_client import zerodha_client
        if zerodha_client.is_connected:
            pytest.skip("Connected — skip not-connected test")
        with pytest.raises(Exception):  # RuntimeError or similar
            zerodha_client.get_margins()

    def test_get_nifty_ohlc_returns_none_when_not_connected(self):
        from utils.zerodha_client import zerodha_client
        if zerodha_client.is_connected:
            pytest.skip("Connected — skip not-connected test")
        result = zerodha_client.get_nifty_ohlc()
        assert result is None

    def test_place_order_returns_none_or_paper_id_when_not_connected(self):
        """place_order() in PAPER mode should return a PAPER_ string
        but raises RuntimeError in live mode when not connected."""
        from utils.zerodha_client import zerodha_client
        from config.settings import config
        if zerodha_client.is_connected:
            pytest.skip("Connected — skip not-connected test")
        if config.trading.mode == "PAPER":
            # In PAPER mode it should return a fake order ID without needing a connection
            order_id = zerodha_client.place_order(
                tradingsymbol="NIFTY24JAN24FUT",
                exchange="NFO",
                transaction_type="BUY",
                quantity=75,
            )
            assert isinstance(order_id, str)
            assert order_id.startswith("PAPER_")
        else:
            with pytest.raises(Exception):
                zerodha_client.place_order(
                    tradingsymbol="NIFTY24JAN24FUT",
                    exchange="NFO",
                    transaction_type="BUY",
                    quantity=75,
                )

    def test_save_credentials_writes_to_env(self, tmp_path, monkeypatch):
        """save_credentials() must update the .env file without crashing."""
        import importlib
        import utils.zerodha_client as zc_module

        # Point _ENV_PATH at a temp file
        fake_env = tmp_path / ".env"
        fake_env.write_text(
            "ZERODHA_API_KEY=old_key\n"
            "ZERODHA_API_SECRET=old_secret\n"
            "ZERODHA_USER_ID=old_user\n"
        )
        monkeypatch.setattr(zc_module, "_ENV_PATH", str(fake_env))

        # Should not raise
        try:
            zc_module._write_env_key("ZERODHA_API_KEY", "new_key_test")
            content = fake_env.read_text()
            assert "new_key_test" in content
        except Exception as e:
            pytest.fail(f"_write_env_key raised unexpectedly: {e}")

    def test_write_env_key_appends_missing_key(self, tmp_path, monkeypatch):
        """_write_env_key must append a new key if it doesn't exist in .env."""
        import utils.zerodha_client as zc_module
        fake_env = tmp_path / ".env"
        fake_env.write_text("EXISTING_KEY=value\n")
        monkeypatch.setattr(zc_module, "_ENV_PATH", str(fake_env))
        zc_module._write_env_key("NEW_KEY", "new_value")
        assert "NEW_KEY=new_value" in fake_env.read_text()

    def test_write_env_key_updates_existing_key(self, tmp_path, monkeypatch):
        """_write_env_key must overwrite an existing key in place."""
        import utils.zerodha_client as zc_module
        fake_env = tmp_path / ".env"
        fake_env.write_text("ZERODHA_API_KEY=old\nOTHER=val\n")
        monkeypatch.setattr(zc_module, "_ENV_PATH", str(fake_env))
        zc_module._write_env_key("ZERODHA_API_KEY", "updated")
        content = fake_env.read_text()
        assert "ZERODHA_API_KEY=updated" in content
        assert "ZERODHA_API_KEY=old" not in content


# ─── Live tests (require real Zerodha credentials) ────────────────────────────

@pytest.mark.zerodha
class TestZerodhaClientLive:
    """
    These tests only run when ZERODHA_ACCESS_TOKEN is set to a real token.
    Run after completing the Zerodha auth flow:
        pytest tests/test_zerodha_client.py -m zerodha
    """

    def test_is_configured_true(self):
        from utils.zerodha_client import zerodha_client
        assert zerodha_client.is_configured is True, \
            "is_configured must be True when credentials are set"

    def test_is_connected_true(self):
        from utils.zerodha_client import zerodha_client
        assert zerodha_client.is_connected is True, \
            "is_connected must be True when access token is active"

    def test_login_url_is_valid_https(self):
        from utils.zerodha_client import zerodha_client
        url = zerodha_client.login_url()
        assert url is not None
        assert url.startswith("https://kite.zerodha.com")

    def test_get_profile_returns_user_id(self):
        from utils.zerodha_client import zerodha_client
        profile = zerodha_client.get_profile()
        assert profile is not None
        assert "user_id" in profile
        assert isinstance(profile["user_id"], str)
        assert len(profile["user_id"]) > 0

    def test_get_margins_has_equity(self):
        from utils.zerodha_client import zerodha_client
        margins = zerodha_client.get_margins()
        assert margins is not None
        assert "equity" in margins, "Margins must contain 'equity' key"

    def test_margins_live_balance_positive(self):
        from utils.zerodha_client import zerodha_client
        margins = zerodha_client.get_margins()
        assert margins is not None
        available = margins.get("equity", {}).get("available", {})
        live_balance = float(available.get("live_balance", -1))
        assert live_balance >= 0, "Live balance must be non-negative"

    def test_get_nifty_ohlc_has_last_price(self):
        from utils.zerodha_client import zerodha_client
        ohlc = zerodha_client.get_nifty_ohlc()
        assert ohlc is not None, "OHLC data must not be None when connected"
        assert "last_price" in ohlc

    def test_nifty_price_sane_range(self):
        """NIFTY 50 should be between 15000 and 35000 (wide safety bounds)."""
        from utils.zerodha_client import zerodha_client
        ohlc = zerodha_client.get_nifty_ohlc()
        assert ohlc is not None
        price = float(ohlc["last_price"])
        assert 15_000 < price < 35_000, f"NIFTY price {price} outside expected range"

    def test_place_order_paper_mode_returns_paper_id(self):
        """In PAPER mode, place_order must return a fake order ID like 'PAPER_xxx'."""
        from utils.zerodha_client import zerodha_client
        from config.settings import config
        if config.trading.mode != "PAPER":
            pytest.skip("Not in PAPER mode — skip to avoid placing a real order")
        order_id = zerodha_client.place_order(
            tradingsymbol="NIFTY24JAN24FUT",
            exchange="NFO",
            transaction_type="BUY",
            quantity=75,
        )
        assert isinstance(order_id, str)
        assert order_id.startswith("PAPER_")

    def test_get_positions_returns_list(self):
        from utils.zerodha_client import zerodha_client
        positions = zerodha_client.get_positions()
        assert isinstance(positions, list)
