"""
Pipeline Controller
===================
Orchestrates the LangGraph-based realtime and historical pipelines.
The FastAPI views call this controller; the controller drives the graph.

MVC Role: Controller (bridges Views ↔ Services/Graph).
"""

import asyncio
import threading
from datetime import datetime, time as dtime
from typing import Dict, Any
import pytz
from loguru import logger

from app.graph.pipeline_graph import trading_graph

IST = pytz.timezone("Asia/Kolkata")

# ── Pipeline state registry (in-process) ─────────────────────────────────────
_status: Dict[str, bool] = {
    "realtime": False,
    "paper_trading": False,
    "live_trading": False,
}
_pre_market_done_date = None
_eod_done_date = None


class PipelineController:
    """Controls start/stop of realtime and historical pipelines."""

    # ── Realtime ─────────────────────────────────────────────────────────────

    async def start_realtime(self) -> Dict[str, Any]:
        """Start the async 3-min LangGraph loop."""
        if _status["realtime"]:
            return {"status": "already_running"}
        _status["realtime"] = True
        asyncio.create_task(self._realtime_loop())
        logger.info("Realtime pipeline started (LangGraph)")
        return {"status": "started"}

    def stop_realtime(self) -> Dict[str, Any]:
        _status["realtime"] = False
        logger.info("Realtime pipeline stopped")
        return {"status": "stopped"}

    def get_status(self) -> Dict[str, Any]:
        return dict(_status)

    # ── Core async loop ───────────────────────────────────────────────────────

    async def _realtime_loop(self) -> None:
        """
        Runs forever (while `_status['realtime']` is True).
        Every 3 minutes it invokes the LangGraph trading graph.
        Special triggers:
          • 09:14 → run pre-market cycle
          • 15:31 → run end-of-day cycle
        """
        global _pre_market_done_date, _eod_done_date

        logger.info("Realtime loop running…")
        while _status["realtime"]:
            now = datetime.now(IST)
            today = now.date()

            # ── Pre-market (09:14–09:16) ──────────────────────────────────
            if (now.hour == 9 and now.minute in (14, 15)
                    and _pre_market_done_date != today):
                _pre_market_done_date = today
                await asyncio.get_event_loop().run_in_executor(
                    None, self._run_pre_market_cycle
                )

            # ── End-of-day (15:31–15:35) ──────────────────────────────────
            if (now.hour == 15 and now.minute >= 31
                    and _eod_done_date != today):
                _eod_done_date = today
                await asyncio.get_event_loop().run_in_executor(
                    None, self._run_eod_cycle
                )

            # ── Main 3-minute trading cycle ───────────────────────────────
            try:
                result = await asyncio.get_event_loop().run_in_executor(
                    None,
                    lambda: trading_graph.invoke({}),
                )
                logger.debug(f"Graph cycle complete: stage={result.get('pipeline_stage')}")
            except Exception as exc:
                logger.error(f"Realtime loop error: {exc}")

            await asyncio.sleep(180)  # wait 3 minutes

        logger.info("Realtime loop exited.")

    # ── Pre-market / EOD helpers ──────────────────────────────────────────────

    def _run_pre_market_cycle(self) -> None:
        """Populate pre_market_sentiment table (runs at ~09:15)."""
        try:
            from app.pipelines.realtime_pipeline import realtime_pipeline  # pylint: disable=import-outside-toplevel
            realtime_pipeline.run_pre_market_cycle()
        except Exception as exc:
            logger.error(f"Pre-market cycle error: {exc}")

    def _run_eod_cycle(self) -> None:
        """Populate nifty_daywise_data table (runs at 15:31)."""
        try:
            from app.pipelines.realtime_pipeline import realtime_pipeline  # pylint: disable=import-outside-toplevel
            realtime_pipeline.run_end_of_day_cycle()
        except Exception as exc:
            logger.error(f"EOD cycle error: {exc}")

    # ── Historical backfill ───────────────────────────────────────────────────

    async def fetch_historical(self, days: int = 30) -> Dict[str, Any]:
        try:
            from app.pipelines.historical_pipeline import historical_pipeline  # pylint: disable=import-outside-toplevel
            result = await asyncio.get_event_loop().run_in_executor(
                None, lambda: historical_pipeline.fetch_all(days)
            )
            return {"status": "success", "rows_inserted": result}
        except Exception as exc:
            logger.error(f"Historical fetch error: {exc}")
            return {"status": "error", "message": str(exc)}


pipeline_controller = PipelineController()
