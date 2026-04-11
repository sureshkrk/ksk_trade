"""
Shared pytest fixtures for the trading system test suite.

Run all tests:
    cd trading_system_complete
    ../.venv/Scripts/pytest tests/ -v

Run one module:
    ../.venv/Scripts/pytest tests/test_signal_engine.py -v

Tests that require live Zerodha credentials are marked @pytest.mark.zerodha
and are SKIPPED unless ZERODHA_API_KEY / ZERODHA_ACCESS_TOKEN are set in .env
"""

import sys
import os
import pytest
from datetime import datetime, date

# Ensure project root is importable regardless of cwd
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


# ─── pytest markers ──────────────────────────────────────────────────────────
def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "zerodha: requires live Zerodha API credentials (ZERODHA_ACCESS_TOKEN)"
    )
    config.addinivalue_line(
        "markers",
        "db: requires a running PostgreSQL trading_db"
    )
    config.addinivalue_line(
        "markers",
        "slow: longer-running integration tests"
    )


# ─── Helpers ─────────────────────────────────────────────────────────────────
def _zerodha_available() -> bool:
    tok = os.getenv("ZERODHA_ACCESS_TOKEN", "")
    key = os.getenv("ZERODHA_API_KEY", "")
    placeholders = {"your_zerodha_api_key", "your_zerodha_access_token", "", None}
    return tok not in placeholders and key not in placeholders


def _db_available() -> bool:
    try:
        from utils.database import db
        db.execute_query("SELECT 1")
        return True
    except Exception:
        return False


# ─── Shared fixtures ─────────────────────────────────────────────────────────

@pytest.fixture(scope="session")
def zerodha_available():
    return _zerodha_available()


@pytest.fixture(scope="session")
def db_available():
    return _db_available()


@pytest.fixture
def sample_candles():
    """
    30 realistic 1-minute NIFTY candles — enough for EMA/RSI/ATR/VWAP.
    Prices simulate a mild uptrend (≈24 000 → 24 200).
    """
    today = date.today().isoformat()
    base  = 24_000.0
    candles = []
    for i in range(30):
        o = round(base + i * 7.0, 2)
        c = round(o + 5.0, 2)
        h = round(c + 10.0, 2)
        l = round(o - 8.0, 2)
        candles.append({
            "t": f"{today}T09:{15 + i // 60:02d}:{i % 60:02d}",
            "o": o, "h": h, "l": l, "c": c,
            "v": 100_000 + i * 1_000,
        })
    return candles


@pytest.fixture
def sample_candles_bearish():
    """30 candles in a downtrend — for SELL signal tests."""
    today = date.today().isoformat()
    base  = 24_500.0
    candles = []
    for i in range(30):
        o = round(base - i * 7.0, 2)
        c = round(o - 5.0, 2)
        h = round(o + 8.0, 2)
        l = round(c - 10.0, 2)
        candles.append({
            "t": f"{today}T09:{15 + i // 60:02d}:{i % 60:02d}",
            "o": o, "h": h, "l": l, "c": c,
            "v": 100_000 + i * 1_000,
        })
    return candles


@pytest.fixture
def fresh_paper_engine():
    """A paper engine with known deterministic capital (no DB, no Zerodha)."""
    from trading.paper_trading_engine import _PaperTradingEngine
    engine = _PaperTradingEngine.__new__(_PaperTradingEngine)
    import threading
    engine._lock          = threading.Lock()
    engine.is_active      = False
    engine.initial_capital = 500_000.0
    engine.capital         = 500_000.0
    engine._open           = []
    engine._closed_today   = []
    engine._squaredoff     = False
    engine._last_sq_date   = None
    return engine


@pytest.fixture
def signal_engine_instance():
    from trading.signal_engine import _SignalEngine
    return _SignalEngine()
