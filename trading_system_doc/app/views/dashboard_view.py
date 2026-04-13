"""
Dashboard View (Router)
=======================
Serves the HTML dashboard and main stats endpoints.

MVC Role: View.
"""

from decimal import Decimal
from datetime import datetime
from typing import Any, Dict

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from loguru import logger

from app.services.database_service import db

router = APIRouter(tags=["dashboard"])
templates = Jinja2Templates(directory="templates")


def _safe(val: Any) -> Any:
    """Convert Decimal/datetime to JSON-safe Python primitives."""
    if isinstance(val, Decimal):
        return float(val) if val.is_finite() else None
    if hasattr(val, "isoformat"):
        return val.isoformat()
    return val


def _safe_row(row: dict) -> dict:
    return {k: _safe(v) for k, v in row.items()}


# ── HTML pages ────────────────────────────────────────────────────────────────

@router.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})


@router.get("/paper-trading", response_class=HTMLResponse)
def paper_trading_page(request: Request):
    return templates.TemplateResponse("paper_trading.html", {"request": request})


# ── Data API endpoints ────────────────────────────────────────────────────────

@router.get("/api/stats")
def get_stats():
    try:
        rows = db.execute_query("""
            SELECT
                (SELECT COUNT(*) FROM nifty_3m_candle) AS candle_rows,
                (SELECT COUNT(*) FROM master_trading_feature_table) AS master_rows,
                (SELECT COUNT(*) FROM trade_execution_log) AS trade_rows,
                (SELECT MAX(candle_time) FROM nifty_3m_candle) AS last_candle
        """)
        return {"status": "success", **_safe_row(rows[0])} if rows else {"status": "no_data"}
    except Exception as exc:
        return {"status": "error", "message": str(exc)}


@router.get("/api/corporate-events")
def get_corporate_events():
    try:
        rows = db.execute_query(
            "SELECT * FROM nifty_corporate_events ORDER BY ex_date DESC LIMIT 50"
        )
        return [_safe_row(r) for r in rows]
    except Exception as exc:
        logger.error(f"corporate-events: {exc}")
        return []


@router.get("/api/nifty/daywise")
def get_nifty_daywise(days: int = 30):
    try:
        rows = db.execute_query(
            f"SELECT * FROM nifty_daywise_data ORDER BY trade_date DESC LIMIT {days}"
        )
        return {"status": "success", "data": [_safe_row(r) for r in rows]}
    except Exception as exc:
        return {"status": "error", "message": str(exc)}


@router.get("/api/nifty/candles")
def get_nifty_candles(n: int = 100):
    try:
        rows = db.execute_query(
            f"SELECT * FROM nifty_3m_candle ORDER BY candle_time DESC LIMIT {n}"
        )
        return {"status": "success", "data": [_safe_row(r) for r in rows]}
    except Exception as exc:
        return {"status": "error", "message": str(exc)}


@router.get("/api/health")
def health_check():
    checks: Dict[str, Any] = {}
    # DB
    try:
        db.execute_query("SELECT 1")
        checks["database"] = "ok"
    except Exception:
        checks["database"] = "error"
    # Zerodha
    try:
        from app.services.zerodha_service import zerodha_service  # pylint: disable=import-outside-toplevel
        checks["zerodha"] = "connected" if zerodha_service.is_connected else "disconnected"
    except Exception:
        checks["zerodha"] = "error"
    return {"status": "healthy" if all(v == "ok" for v in checks.values()) else "degraded",
            "checks": checks}
