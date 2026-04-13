"""
conftest.py — Shared pytest fixtures for the trading system test suite.
"""

import os
import sys
from datetime import datetime
from decimal import Decimal
from typing import Generator
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

# ── Path setup ────────────────────────────────────────────────────────────────
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


# ── Environment variables (set before any imports) ────────────────────────────
os.environ.setdefault("ZERODHA_API_KEY",     "test_api_key")
os.environ.setdefault("ZERODHA_API_SECRET",  "test_api_secret")
os.environ.setdefault("ZERODHA_USER_ID",     "TEST123")
os.environ.setdefault("ZERODHA_PASSWORD",    "test_password")
os.environ.setdefault("ZERODHA_TOTP_SECRET", "JBSWY3DPEHPK3PXP")
os.environ.setdefault("DB_HOST",             "localhost")
os.environ.setdefault("DB_PORT",             "5432")
os.environ.setdefault("DB_NAME",             "trading_db")
os.environ.setdefault("DB_USER",             "postgres")
os.environ.setdefault("DB_PASSWORD",         "kskraju")


# ── Sample candle data ─────────────────────────────────────────────────────────

@pytest.fixture
def sample_candle_dict() -> dict:
    return {
        "candle_time": datetime(2024, 1, 15, 9, 30),
        "open":        22100.50,
        "high":        22150.75,
        "low":         22080.25,
        "close":       22130.60,
        "volume":      125000,
        "symbol":      "NIFTY",
        "timeframe":   "3min",
    }


@pytest.fixture
def sample_features_df() -> pd.DataFrame:
    return pd.DataFrame([{
        "candle_time":      datetime(2024, 1, 15, 9, 30),
        "close_price":      22130.60,
        "open_price":       22100.50,
        "high_price":       22150.75,
        "low_price":        22080.25,
        "volume":           125000,
        "ema_9":            22120.0,
        "ema_20":           22100.0,
        "ema_50":           22050.0,
        "rsi_14":           55.5,
        "adx_14":           28.0,
        "vwap":             22110.0,
        "atr_14":           45.0,
        "rolling_avg_volume": 110000.0,
    }])


@pytest.fixture
def sample_trade_dict() -> dict:
    return {
        "trade_id":       "t_20240115_001",
        "strategy_id":    1,
        "strategy_name":  "test_strategy",
        "trade_type":     "BUY",
        "instrument":     "NIFTY",
        "entry_price":    22130.60,
        "quantity":       65,
        "entry_time":     datetime(2024, 1, 15, 9, 30),
        "status":         "open",
    }


# ── Mock DB fixture ────────────────────────────────────────────────────────────

@pytest.fixture
def mock_db():
    with patch("app.services.database_service.db") as mock:
        mock.execute_query.return_value = []
        mock.execute_command.return_value = None
        mock.execute_many.return_value = None
        mock.read_sql.return_value = pd.DataFrame()
        yield mock


# ── Mock Zerodha fixture ───────────────────────────────────────────────────────

@pytest.fixture
def mock_zerodha():
    with patch("app.services.zerodha_service.zerodha_service") as mock:
        mock.is_connected = True
        mock.get_ltp.return_value = 22130.60
        mock.get_profile.return_value = {"user_name": "Test User"}
        yield mock


# ── FastAPI test client ────────────────────────────────────────────────────────

@pytest.fixture
def app_client():
    """Provides an async HTTPX test client for the FastAPI app."""
    import importlib  # pylint: disable=import-outside-toplevel
    # Patch DB and Zerodha before importing app
    with patch("app.services.database_service.DatabaseService.execute_query", return_value=[]):
        with patch("app.services.zerodha_service.ZerodhaService.is_connected", False):
            app_module = importlib.import_module("app")
            return app_module.app
