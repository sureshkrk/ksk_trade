"""
tests/test_trading_router.py
================================
FastAPI endpoint tests for the trading router.

Uses FastAPI TestClient — no real network, real DB, or Zerodha needed.
External dependencies (realtime_engine, paper_engine, signal_engine) are mocked.

Endpoint coverage:
  GET  /api/trading/ticker
  GET  /api/trading/candles
  GET  /api/trading/signal
  GET  /api/trading/signal/history
  POST /api/trading/paper/start
  POST /api/trading/paper/stop
  GET  /api/trading/paper/status
  GET  /api/trading/paper/trades
  POST /api/trading/daily-init
"""

import pytest
import sys
import os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from unittest.mock import MagicMock, patch


# ─── Shared fixtures ─────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def test_client():
    """
    Build a TestClient with all external engine dependencies mocked so
    tests run offline with zero DB / Zerodha access.
    """
    # Build lightweight mocks BEFORE importing app/router (avoids side-effects)
    mock_snapshot = {
        "price": 24000.0, "prev_close": 23900.0, "change": 100.0,
        "change_pct": 0.42, "day_open": 23950.0, "day_high": 24050.0,
        "day_low": 23880.0, "is_market": True, "data_source": "NSE",
        "updated_at": "2024-01-02T10:00:00+05:30", "n_candles_1m": 30,
    }
    mock_signal = {
        "signal": "BUY", "confidence": 72, "tier": "RULE_BASED",
        "model_ver": "RULE_BASED", "ema9": 24100.0, "ema21": 24000.0,
        "rsi": 58.0, "atr": 60.0, "vwap": 24010.0,
        "sl": 23910.0, "target": 24150.0, "trailing_sl": 23928.0,
        "rr_ratio": 1.67, "price": 24000.0, "reasons": [],
        "timestamp": "2024-01-02T10:00:00+05:30",
    }
    mock_paper_status = {
        "is_active": False, "capital": 500000.0, "initial_capital": 500000.0,
        "open_count": 0, "closed_today": 0, "realized_pnl": 0.0,
        "unrealized_pnl": 0.0, "total_pnl": 0.0, "open_positions": [],
    }

    with patch.multiple(
        "routers.trading_router",
        realtime_engine=MagicMock(
            snapshot=MagicMock(return_value=mock_snapshot),
            get_candles=MagicMock(return_value=[]),
            current_price=24000.0,
            is_running=True,
            data_source="NSE",
        ),
        signal_engine=MagicMock(
            get_last=MagicMock(return_value=mock_signal),
            get_history=MagicMock(return_value=[mock_signal]),
            model_info=MagicMock(return_value={"model_loaded": False, "version": None}),
            reload_model=MagicMock(return_value=None),
        ),
        paper_engine=MagicMock(
            start=MagicMock(return_value=None),
            stop=MagicMock(return_value=None),
            status=MagicMock(return_value=mock_paper_status),
            today_trades=MagicMock(return_value=[]),
            is_active=False,
            capital=500000.0,
            _load_capital=MagicMock(return_value=None),
        ),
        db=MagicMock(execute_query=MagicMock(return_value=[])),
    ):
        from fastapi.testclient import TestClient
        from fastapi import FastAPI
        from routers.trading_router import router
        app = FastAPI()
        app.include_router(router)
        yield TestClient(app)


# ─── GET /api/trading/ticker ─────────────────────────────────────────────────

class TestTickerEndpoint:
    def test_returns_200(self, test_client):
        resp = test_client.get("/api/trading/ticker")
        assert resp.status_code == 200

    def test_has_price_key(self, test_client):
        data = test_client.get("/api/trading/ticker").json()
        assert "price" in data

    def test_price_is_numeric(self, test_client):
        data = test_client.get("/api/trading/ticker").json()
        assert isinstance(data["price"], (int, float))


# ─── GET /api/trading/candles ─────────────────────────────────────────────────

class TestCandlesEndpoint:
    def test_returns_200(self, test_client):
        resp = test_client.get("/api/trading/candles")
        assert resp.status_code == 200

    def test_returns_list(self, test_client):
        """Router wraps candles in {status, candles, count} — candles key is a list."""
        data = test_client.get("/api/trading/candles").json()
        # Router returns {"status": "success", "candles": [...], "count": N}
        candles = data.get("candles", data)   # accept both flat list and wrapped
        assert isinstance(candles, list)

    def test_n_query_param_accepted(self, test_client):
        resp = test_client.get("/api/trading/candles?n=50")
        assert resp.status_code == 200


# ─── GET /api/trading/signal ──────────────────────────────────────────────────

class TestSignalEndpoint:
    def test_returns_200(self, test_client):
        resp = test_client.get("/api/trading/signal")
        assert resp.status_code == 200

    def test_signal_value_is_valid(self, test_client):
        data = test_client.get("/api/trading/signal").json()
        # Router wraps: {"status": "success", "signal": {...}}
        sig_payload = data.get("signal", data)
        if isinstance(sig_payload, dict):
            signal = sig_payload.get("signal")
        else:
            signal = sig_payload
        assert signal in ("BUY", "SELL", "HOLD", None)


# ─── GET /api/trading/signal/history ─────────────────────────────────────────

class TestSignalHistoryEndpoint:
    def test_returns_200(self, test_client):
        resp = test_client.get("/api/trading/signal/history")
        assert resp.status_code == 200

    def test_returns_list(self, test_client):
        data = test_client.get("/api/trading/signal/history").json()
        # Router wraps: {"status": "success", "signals": [...]}
        signals = data.get("signals", data)  # accept both forms
        assert isinstance(signals, list)


# ─── POST /api/trading/paper/start ───────────────────────────────────────────

class TestPaperStartStop:
    def test_start_returns_200(self, test_client):
        resp = test_client.post("/api/trading/paper/start")
        assert resp.status_code == 200

    def test_stop_returns_200(self, test_client):
        resp = test_client.post("/api/trading/paper/stop")
        assert resp.status_code == 200


# ─── GET /api/trading/paper/status ───────────────────────────────────────────

class TestPaperStatusEndpoint:
    def test_returns_200(self, test_client):
        resp = test_client.get("/api/trading/paper/status")
        assert resp.status_code == 200

    def test_has_is_active(self, test_client):
        data = test_client.get("/api/trading/paper/status").json()
        # Router wraps: {"status": "success", "paper": {...}}
        paper = data.get("paper", data)
        assert "is_active" in paper

    def test_has_capital(self, test_client):
        data = test_client.get("/api/trading/paper/status").json()
        paper = data.get("paper", data)
        assert "capital" in paper


# ─── GET /api/trading/paper/trades ───────────────────────────────────────────

class TestPaperTradesEndpoint:
    def test_returns_200(self, test_client):
        resp = test_client.get("/api/trading/paper/trades")
        assert resp.status_code == 200

    def test_returns_list(self, test_client):
        data = test_client.get("/api/trading/paper/trades").json()
        # Router wraps: {"status": "success", "trades": [...]}
        trades = data.get("trades", data)
        assert isinstance(trades, list)


# ─── POST /api/trading/daily-init ────────────────────────────────────────────

class TestDailyInitEndpoint:
    def test_returns_200(self, test_client):
        resp = test_client.post("/api/trading/daily-init")
        assert resp.status_code == 200

    def test_response_has_steps_list(self, test_client):
        data = test_client.post("/api/trading/daily-init").json()
        assert "steps" in data
        assert isinstance(data["steps"], list)

    def test_response_has_status_key(self, test_client):
        data = test_client.post("/api/trading/daily-init").json()
        assert "status" in data

    def test_at_least_four_steps_returned(self, test_client):
        """daily-init runs at least 4 initialisation steps."""
        data = test_client.post("/api/trading/daily-init").json()
        assert len(data["steps"]) >= 4

    def test_each_step_has_required_keys(self, test_client):
        data = test_client.post("/api/trading/daily-init").json()
        for step in data["steps"]:
            assert "step"   in step, f"Step missing 'step' key: {step}"
            assert "ok"     in step, f"Step missing 'ok' key: {step}"
            assert "detail" in step, f"Step missing 'detail' key: {step}"

    def test_step_ok_is_boolean(self, test_client):
        data = test_client.post("/api/trading/daily-init").json()
        for step in data["steps"]:
            assert isinstance(step["ok"], bool), \
                f"Step 'ok' must be bool, got {type(step['ok'])}"
