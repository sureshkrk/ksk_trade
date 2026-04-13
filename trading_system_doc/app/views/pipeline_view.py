"""
Pipeline View (Router)
======================
Maps HTTP endpoints to PipelineController methods.

MVC Role: View (HTTP interface).
Prefix: /api/pipeline
"""

from fastapi import APIRouter, BackgroundTasks
from app.controllers.pipeline_controller import pipeline_controller

router = APIRouter(prefix="/api/pipeline", tags=["pipeline"])


@router.get("/status")
def get_pipeline_status():
    return pipeline_controller.get_status()


@router.post("/start/realtime")
async def start_realtime():
    return await pipeline_controller.start_realtime()


@router.post("/stop/realtime")
def stop_realtime():
    return pipeline_controller.stop_realtime()


@router.post("/fetch-historical")
async def fetch_historical(days: int = 30):
    return await pipeline_controller.fetch_historical(days)


@router.post("/pre-market")
async def run_pre_market():
    """Manually trigger pre-market cycle."""
    import asyncio  # pylint: disable=import-outside-toplevel
    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, pipeline_controller._run_pre_market_cycle)  # pylint: disable=protected-access
    return {"status": "done"}


@router.post("/end-of-day")
async def run_eod():
    """Manually trigger EOD cycle."""
    import asyncio  # pylint: disable=import-outside-toplevel
    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, pipeline_controller._run_eod_cycle)  # pylint: disable=protected-access
    return {"status": "done"}
