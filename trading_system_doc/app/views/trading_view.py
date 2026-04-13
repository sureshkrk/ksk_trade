"""
Trading View (Router)
=====================
Maps HTTP endpoints to TradingController methods.

MVC Role: View.
Prefix: /api/trading
"""

from fastapi import APIRouter
from app.controllers.trading_controller import trading_controller

router = APIRouter(prefix="/api/trading", tags=["trading"])


# ── Ticker / candles ────────────────────────────────────────────────────────

@router.get("/ticker")
def get_ticker():
    return {"status": "success", **trading_controller.get_ticker()}


@router.get("/candles")
def get_candles(n: int = 100):
    try:
        from app.trading.realtime_engine import realtime_engine  # pylint: disable=import-outside-toplevel
        candles = realtime_engine.get_candles(n)
        return {"status": "success", "candles": candles, "count": len(candles)}
    except Exception as exc:  # pylint: disable=broad-except
        return {"status": "error", "message": str(exc)}


# ── Signal ──────────────────────────────────────────────────────────────────

@router.get("/signal")
def get_signal():
    try:
        from app.trading.realtime_engine import realtime_engine  # pylint: disable=import-outside-toplevel
        from app.trading.signal_engine import multi_signal_engine  # pylint: disable=import-outside-toplevel
        candles = realtime_engine.get_candles(100)
        price = realtime_engine.current_price
        if candles and price:
            sig = multi_signal_engine.generate(candles, price)
        else:
            from app.trading.signal_engine import signal_engine  # pylint: disable=import-outside-toplevel
            sig = signal_engine.get_last() or {"signal": "HOLD", "confidence": 0}
        return {"status": "success", "signal": sig}
    except Exception as exc:
        return {"status": "error", "message": str(exc)}


# ── Paper trading ────────────────────────────────────────────────────────────

@router.post("/paper/start")
def start_paper(mode: str = "PAPER"):
    return trading_controller.start_paper_trading(mode)


@router.post("/paper/stop")
def stop_paper():
    return trading_controller.stop_paper_trading()


@router.get("/paper/status")
def paper_status():
    return trading_controller.get_paper_status()


@router.get("/paper/trades")
def paper_trades():
    return trading_controller.get_paper_trades()


# ── Model ────────────────────────────────────────────────────────────────────

@router.post("/train")
async def train(days: int = 30):
    return await trading_controller.train_model(days)


@router.get("/model/info")
def model_info():
    return trading_controller.get_model_info()


# ── Make trade-ready ─────────────────────────────────────────────────────────

@router.post("/make-trade-ready")
def make_trade_ready(capital: float = 500_000.0):
    return trading_controller.make_trade_ready(capital)


# ── Realtime engine ───────────────────────────────────────────────────────────

@router.post("/realtime-engine/start")
def start_realtime_engine():
    return trading_controller.start_realtime_engine()


@router.post("/realtime-engine/stop")
def stop_realtime_engine():
    return trading_controller.stop_realtime_engine()
