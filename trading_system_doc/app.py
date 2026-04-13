"""
Trading System — FastAPI Application (New Architecture)
=======================================================
MVC + LangGraph + Docker/WSL

Run:   python app.py
Open:  http://localhost:8000
"""

import sys
import os
import asyncio
import json
from datetime import datetime
from typing import List

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from loguru import logger

# ── Path setup ──────────────────────────────────────────────────────────────
ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

# ── Logging ──────────────────────────────────────────────────────────────────
from config.settings import config

logger.remove()
logger.add(sys.stdout, level=config.logging.level)
logger.add(config.logging.file_path, rotation="1 day", retention="30 days")

# ── FastAPI app ───────────────────────────────────────────────────────────────
app = FastAPI(
    title="Trading System — New Architecture",
    version="2.0.0",
    description="NIFTY Options | FastAPI + PostgreSQL + LangGraph + Zerodha",
)

# ── Static files + templates ──────────────────────────────────────────────────
_static_dir    = os.path.join(ROOT, "static")
_template_dir  = os.path.join(ROOT, "templates")
os.makedirs(_static_dir,   exist_ok=True)
os.makedirs(_template_dir, exist_ok=True)

app.mount("/static", StaticFiles(directory=_static_dir), name="static")
templates = Jinja2Templates(directory=_template_dir)

# ── Register routers (Views) ──────────────────────────────────────────────────
def _include(module_path: str, attr: str = "router") -> None:
    try:
        import importlib  # pylint: disable=import-outside-toplevel
        mod = importlib.import_module(module_path)
        app.include_router(getattr(mod, attr))
        logger.info(f"Router included: {module_path}")
    except Exception as exc:
        logger.warning(f"Could not include router {module_path}: {exc}")


_include("app.views.dashboard_view")
_include("app.views.pipeline_view")
_include("app.views.trading_view")
_include("app.views.zerodha_view")

# ── WebSocket connection manager ──────────────────────────────────────────────

class ConnectionManager:
    def __init__(self):
        self._conns: List[WebSocket] = []

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._conns.append(ws)

    def disconnect(self, ws: WebSocket) -> None:
        if ws in self._conns:
            self._conns.remove(ws)

    async def broadcast(self, data: dict) -> None:
        for ws in list(self._conns):
            try:
                await ws.send_json(data)
            except Exception:
                self.disconnect(ws)


manager = ConnectionManager()


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        while True:
            try:
                from app.trading.realtime_engine import realtime_engine  # pylint: disable=import-outside-toplevel
                snap = realtime_engine.snapshot()
                await websocket.send_json({"type": "tick", **snap})
            except Exception:
                pass
            await asyncio.sleep(1)
    except WebSocketDisconnect:
        manager.disconnect(websocket)


# ── Startup / Shutdown ────────────────────────────────────────────────────────

@app.on_event("startup")
async def on_startup():
    logger.info("Trading System (New Architecture) starting…")
    # Verify DB
    try:
        from app.services.database_service import db  # pylint: disable=import-outside-toplevel
        db.execute_query("SELECT 1")
        logger.info("Database: connected")
    except Exception as exc:
        logger.error(f"Database: {exc}")

    # Verify Zerodha
    try:
        from app.services.zerodha_service import zerodha_service  # pylint: disable=import-outside-toplevel
        if zerodha_service.is_connected:
            profile = zerodha_service.get_profile() or {}
            logger.info(f"Zerodha: connected as {profile.get('user_name')}")
        else:
            logger.warning("Zerodha: not connected (run zerodha_auto_login.py)")
    except Exception as exc:
        logger.warning(f"Zerodha: {exc}")


@app.on_event("shutdown")
async def on_shutdown():
    logger.info("Trading System shutting down…")
    try:
        from app.controllers.pipeline_controller import pipeline_controller  # pylint: disable=import-outside-toplevel
        pipeline_controller.stop_realtime()
    except Exception:
        pass


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=8000,
        reload=False,
        workers=1,
        loop="asyncio",
    )
