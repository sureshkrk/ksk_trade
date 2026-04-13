"""
tests/unit/test_controllers.py
================================
Unit tests for PipelineController, TradingController, ZerodhaController.
"""

import asyncio
import pytest
from unittest.mock import MagicMock, patch


# ── PipelineController ────────────────────────────────────────────────────────

class TestPipelineController:
    @pytest.fixture(autouse=True)
    def _setup(self):
        import app.controllers.pipeline_controller as _mod
        _mod._status["realtime"] = False  # reset between tests
        from app.controllers.pipeline_controller import PipelineController
        self.ctrl = PipelineController()
        self._mod = _mod

    def test_initial_state_not_running(self):
        assert self.ctrl.get_status()["realtime"] is False

    def test_stop_when_not_running(self):
        """stop_realtime() should be a no-op when not running."""
        self.ctrl.stop_realtime()
        assert self.ctrl.get_status()["realtime"] is False

    @patch("app.controllers.pipeline_controller.trading_graph")
    def test_start_sets_running_flag(self, mock_graph):
        mock_graph.invoke.return_value = {}

        async def _run():
            task = asyncio.create_task(self.ctrl.start_realtime())
            await asyncio.sleep(0.05)
            self.ctrl.stop_realtime()
            try:
                await asyncio.wait_for(task, timeout=1.0)
            except (asyncio.CancelledError, asyncio.TimeoutError):
                pass

        asyncio.run(_run())


# ── TradingController ─────────────────────────────────────────────────────────

class TestTradingController:
    @pytest.fixture(autouse=True)
    def _setup(self):
        from app.controllers.trading_controller import TradingController
        self.ctrl = TradingController()

    def test_paper_trading_status_initial(self):
        with patch("app.trading.paper_engine.paper_engine") as mock_engine:
            mock_engine.status.return_value = {"is_active": False, "mode": "PAPER"}
            status = self.ctrl.get_paper_status()
            assert isinstance(status, dict)

    @patch("app.trading.paper_engine.paper_engine")
    def test_start_paper_trading(self, mock_engine):
        mock_engine.start.return_value = None
        result = self.ctrl.start_paper_trading()
        mock_engine.start.assert_called_once()
        assert "status" in result

    @patch("app.trading.paper_engine.paper_engine")
    def test_stop_paper_trading(self, mock_engine):
        mock_engine.stop.return_value = None
        result = self.ctrl.stop_paper_trading()
        mock_engine.stop.assert_called_once()
        assert "status" in result


# ── ZerodhaController ─────────────────────────────────────────────────────────

class TestZerodhaController:
    @pytest.fixture(autouse=True)
    def _setup(self):
        from app.controllers.zerodha_controller import ZerodhaController
        self.ctrl = ZerodhaController()

    @patch("app.services.zerodha_service.zerodha_service")
    def test_get_status_disconnected(self, mock_svc):
        mock_svc.is_configured = False
        mock_svc.is_connected = False
        status = self.ctrl.get_status()
        assert status["is_connected"] is False

    @patch("app.services.zerodha_service.zerodha_service")
    def test_get_status_connected(self, mock_svc):
        mock_svc.is_configured = True
        mock_svc.is_connected = True
        mock_svc.get_profile.return_value = {"user_name": "Test User", "user_id": "T001"}
        status = self.ctrl.get_status()
        assert status["is_connected"] is True

    @patch("app.services.zerodha_service.zerodha_service")
    def test_get_login_url(self, mock_svc):
        mock_svc.login_url.return_value = "https://kite.zerodha.com/connect/login?api_key=test"
        result = self.ctrl.get_login_url()
        assert "login_url" in result
        assert "kite" in result["login_url"] or "zerodha" in result["login_url"]

    @patch("app.services.zerodha_service.zerodha_service")
    def test_set_token(self, mock_svc):
        mock_svc.set_access_token.return_value = None
        result = self.ctrl.set_token("fake_token_123")
        assert result.get("status") == "success"

        mock_svc.set_access_token.assert_called_once_with("fake_token_123")
