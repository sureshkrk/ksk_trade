"""
Trading Controller
==================
Coordinates paper/live trading state, model training,
and paper-trade reporting.

MVC Role: Controller.
"""

import asyncio
from typing import Dict, Any
from loguru import logger


class TradingController:

    # ── Paper trading ─────────────────────────────────────────────────────────

    def start_paper_trading(self, mode: str = "PAPER") -> Dict[str, Any]:
        try:
            from app.trading.paper_engine import paper_engine  # pylint: disable=import-outside-toplevel
            paper_engine.start(mode)
            return {"status": "started", "mode": mode}
        except Exception as exc:
            logger.error(f"start_paper_trading: {exc}")
            return {"status": "error", "message": str(exc)}

    def stop_paper_trading(self) -> Dict[str, Any]:
        try:
            from app.trading.paper_engine import paper_engine  # pylint: disable=import-outside-toplevel
            paper_engine.stop()
            return {"status": "stopped"}
        except Exception as exc:
            return {"status": "error", "message": str(exc)}

    def get_paper_status(self) -> Dict[str, Any]:
        try:
            from app.trading.paper_engine import paper_engine  # pylint: disable=import-outside-toplevel
            return paper_engine.status()
        except Exception as exc:
            return {"status": "error", "message": str(exc)}

    def get_paper_trades(self) -> Dict[str, Any]:
        try:
            from app.trading.paper_engine import paper_engine  # pylint: disable=import-outside-toplevel
            return {"status": "success", "trades": paper_engine.closed_trades_today()}
        except Exception as exc:
            return {"status": "error", "message": str(exc)}

    # ── Realtime engine ───────────────────────────────────────────────────────

    def start_realtime_engine(self) -> Dict[str, Any]:
        try:
            from app.trading.realtime_engine import realtime_engine  # pylint: disable=import-outside-toplevel
            realtime_engine.start()
            return {"status": "started"}
        except Exception as exc:
            return {"status": "error", "message": str(exc)}

    def stop_realtime_engine(self) -> Dict[str, Any]:
        try:
            from app.trading.realtime_engine import realtime_engine  # pylint: disable=import-outside-toplevel
            realtime_engine.stop()
            return {"status": "stopped"}
        except Exception as exc:
            return {"status": "error", "message": str(exc)}

    def get_ticker(self) -> Dict[str, Any]:
        try:
            from app.trading.realtime_engine import realtime_engine  # pylint: disable=import-outside-toplevel
            return realtime_engine.snapshot()
        except Exception as exc:
            return {"error": str(exc)}

    # ── Model training ────────────────────────────────────────────────────────

    async def train_model(self, days: int = 30) -> Dict[str, Any]:
        try:
            from app.ml.trainer import model_trainer  # pylint: disable=import-outside-toplevel
            result = await asyncio.get_event_loop().run_in_executor(
                None, lambda: model_trainer.train(days_back=days)
            )
            return {"status": "success", "result": result}
        except Exception as exc:
            logger.error(f"train_model: {exc}")
            return {"status": "error", "message": str(exc)}

    def get_model_info(self) -> Dict[str, Any]:
        try:
            from app.ml.predictor import model_predictor  # pylint: disable=import-outside-toplevel
            return model_predictor.info()
        except Exception as exc:
            return {"status": "error", "message": str(exc)}

    # ── Make trade-ready ──────────────────────────────────────────────────────

    def make_trade_ready(self, capital: float = 500_000.0) -> Dict[str, Any]:
        """
        1-click setup: reload Zerodha token, start realtime engine,
        load ML model, set capital.
        Returns per-step status dict.
        """
        result: Dict[str, Any] = {}

        # Step 1 – Zerodha
        try:
            from app.services.zerodha_service import zerodha_service  # pylint: disable=import-outside-toplevel
            if zerodha_service.is_connected:
                profile = zerodha_service.get_profile() or {}
                result["zerodha"] = {
                    "ok": True,
                    "user": profile.get("user_name", "Unknown"),
                }
            else:
                result["zerodha"] = {"ok": False, "message": "Not connected"}
        except Exception as exc:
            result["zerodha"] = {"ok": False, "message": str(exc)}

        # Step 2 – Realtime engine
        try:
            from app.trading.realtime_engine import realtime_engine  # pylint: disable=import-outside-toplevel
            realtime_engine.start()
            snap = realtime_engine.snapshot()
            result["realtime_engine"] = {"ok": True, "price": snap.get("ltp", 0)}
        except Exception as exc:
            result["realtime_engine"] = {"ok": False, "message": str(exc)}

        # Step 3 – Capital
        try:
            from app.trading.paper_engine import paper_engine  # pylint: disable=import-outside-toplevel
            paper_engine.set_capital(capital)
            result["capital"] = {"ok": True, "amount": capital}
        except Exception as exc:
            result["capital"] = {"ok": False, "message": str(exc)}

        # Step 4 – ML Model
        try:
            from app.ml.predictor import model_predictor  # pylint: disable=import-outside-toplevel
            info = model_predictor.info()
            result["ml_model"] = {"ok": info.get("loaded", False),
                                  "version": info.get("version", "N/A")}
        except Exception as exc:
            result["ml_model"] = {"ok": False, "message": str(exc)}

        return result


trading_controller = TradingController()
