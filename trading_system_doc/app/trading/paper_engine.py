"""
Paper Trading Engine
====================
Simulates NIFTY Futures trading using live prices + signals.
All trades recorded in trade_execution_log (strategy_name = 'PAPER_TRADING').

Rules:
  • 1 lot = 65 units (NIFTY Futures, revised 2025)
  • Max 1 open position at a time
  • SL  = entry ± 1.5 × ATR
  • TGT = entry ± 2.5 × ATR   (R:R ≈ 1.67)
  • Auto square-off at 15:20 IST
  • Trailing SL = 1.2 × ATR behind peak

MVC Role: Domain logic.  Called by Graph nodes and TradingController.
"""

import threading
from datetime import datetime, date, time as dt_time
from typing import List, Dict, Any, Optional
from loguru import logger
import pytz

from app.services.database_service import db
from app.services.notification_service import notify
from config.settings import config

IST           = pytz.timezone("Asia/Kolkata")
SQUAREOFF     = dt_time(15, 20)
LOT_SIZE      = 65
MIN_CONF      = 62
SL_MULT       = 1.5
TG_MULT       = 2.5
TRAIL_MULT    = 1.2
FALLBACK_ATR  = 60.0


class _PaperTradingEngine:

    def __init__(self):
        self._lock           = threading.Lock()
        self.is_active       = False
        self.initial_capital = 500_000.0
        self.capital         = 500_000.0
        self._open: list     = []
        self._closed_today: list = []
        self._squaredoff     = False
        self._last_sq_date   = None
        self.mode            = "PAPER"
        self._load_capital()

    # ── Public API ────────────────────────────────────────────────────────────

    def start(self, mode: str = "PAPER") -> None:
        with self._lock:
            mode = (mode or "PAPER").upper()
            if mode not in ("PAPER", "LIVE"):
                raise ValueError("mode must be PAPER or LIVE")
            if mode == "LIVE":
                from app.services.zerodha_service import zerodha_service  # pylint: disable=import-outside-toplevel
                if not zerodha_service.is_connected:
                    raise RuntimeError("LIVE mode requires Zerodha connection")
            self.mode      = mode
            self.is_active = True
            today = date.today()
            if self._last_sq_date != today:
                self._closed_today = []
                self._squaredoff   = False
            self._last_sq_date = today
        logger.info(f"PaperTradingEngine started (mode={mode})")

    def stop(self) -> None:
        with self._lock:
            self.is_active      = False
            self._squaredoff    = False
            self._last_sq_date  = None

    def set_capital(self, amount: float) -> None:
        with self._lock:
            self.initial_capital = amount
            self.capital         = amount

    def on_tick(self, price: float, signal: Dict[str, Any]) -> None:
        """Main tick handler — called every 3 minutes by the graph."""
        if not self.is_active or not price:
            return
        now = datetime.now(IST)
        with self._lock:
            # EOD auto square-off
            if now.time() >= SQUAREOFF and not self._squaredoff:
                self._square_off_all(price, "EOD_SQUAREOFF")
                self._squaredoff = True
                return

            sig    = (signal.get("signal") or "HOLD").upper()
            conf   = float(signal.get("confidence") or 0)
            atr    = float(signal.get("atr") or FALLBACK_ATR)

            # Check SL / Target for open position
            if self._open:
                self._check_sl_target(price, atr)

            # New trade
            if sig in ("BUY", "SELL") and conf >= MIN_CONF and not self._open:
                self._open_trade(price, sig, atr, conf, signal.get("strategy", ""))

            # Flip trade
            elif sig in ("BUY", "SELL") and self._open:
                existing = self._open[0]["type"]
                if (sig == "BUY" and existing == "SELL") or (sig == "SELL" and existing == "BUY"):
                    if conf >= MIN_CONF:
                        self._square_off_all(price, f"FLIP_{sig}")
                        self._open_trade(price, sig, atr, conf, signal.get("strategy", ""))

    def status(self) -> Dict[str, Any]:
        with self._lock:
            open_pos = list(self._open)
            closed   = list(self._closed_today)
        total_pnl = sum(t.get("pnl", 0) for t in closed)
        wins      = sum(1 for t in closed if t.get("pnl", 0) > 0)
        return {
            "is_active":  self.is_active,
            "mode":       self.mode,
            "capital":    self.capital,
            "open_pos":   open_pos,
            "trades_today": len(closed),
            "pnl_today":  total_pnl,
            "win_rate":   (wins / len(closed) * 100) if closed else 0,
        }

    def closed_trades_today(self) -> list:
        with self._lock:
            return list(self._closed_today)

    # ── Private helpers ───────────────────────────────────────────────────────

    def _load_capital(self) -> None:
        try:
            rows = db.execute_query(
                "SELECT capital FROM paper_trading_capital ORDER BY updated_at DESC LIMIT 1"
            )
            if rows:
                self.initial_capital = float(rows[0]["capital"])
                self.capital         = self.initial_capital
        except Exception:
            pass

    def _open_trade(self, price: float, trade_type: str, atr: float, conf: float, strategy: str) -> None:
        sl  = round(price - atr * SL_MULT, 2) if trade_type == "BUY" else round(price + atr * SL_MULT, 2)
        tgt = round(price + atr * TG_MULT, 2) if trade_type == "BUY" else round(price - atr * TG_MULT, 2)
        pos = {
            "type": trade_type, "entry": price, "qty": LOT_SIZE,
            "sl": sl, "target": tgt, "peak": price,
            "entry_time": datetime.now(IST).isoformat(), "strategy": strategy,
        }
        self._open.append(pos)
        self._log_trade("OPEN", trade_type, price, conf, sl, tgt, strategy)
        notify("trade_alert", signal=trade_type, price=price, confidence=conf, strategy=strategy)

    def _check_sl_target(self, price: float, atr: float) -> None:
        if not self._open:
            return
        pos = self._open[0]
        trade_type = pos["type"]

        # Update trailing SL
        trail = round(atr * TRAIL_MULT, 2)
        if trade_type == "BUY":
            pos["peak"] = max(pos["peak"], price)
            trail_sl = round(pos["peak"] - trail, 2)
            pos["sl"] = max(pos["sl"], trail_sl)
        else:
            pos["peak"] = min(pos["peak"], price)
            trail_sl = round(pos["peak"] + trail, 2)
            pos["sl"] = min(pos["sl"], trail_sl)

        reason: Optional[str] = None
        if trade_type == "BUY":
            if price <= pos["sl"]:
                reason = "SL_HIT"
            elif price >= pos["target"]:
                reason = "TARGET_HIT"
        else:
            if price >= pos["sl"]:
                reason = "SL_HIT"
            elif price <= pos["target"]:
                reason = "TARGET_HIT"

        if reason:
            self._square_off_all(price, reason)

    def _square_off_all(self, price: float, reason: str) -> None:
        for pos in list(self._open):
            mult = 1 if pos["type"] == "BUY" else -1
            pnl  = round(mult * (price - pos["entry"]) * pos["qty"], 2)
            self.capital = round(self.capital + pnl, 2)
            closed = {**pos, "exit": price, "exit_time": datetime.now(IST).isoformat(),
                      "pnl": pnl, "reason": reason}
            self._closed_today.append(closed)
            self._log_trade("CLOSE", pos["type"], price, 0, pos["sl"], pos["target"],
                            pos.get("strategy", ""), pnl=pnl, reason=reason)
        self._open.clear()

    def _log_trade(self, action: str, trade_type: str, price: float,
                   conf: float, sl: float, tgt: float, strategy: str,
                   pnl: float = 0.0, reason: str = "") -> None:
        try:
            db.execute_command(
                """INSERT INTO trade_execution_log
                   (strategy_name, signal_type, entry_price, exit_price, quantity,
                    stop_loss, target_price, confidence_score, trade_status,
                    pnl, execution_mode, trade_date, notes)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,CURRENT_DATE,%s)""",
                (
                    strategy or "PAPER_TRADING",
                    trade_type,
                    price if action == "OPEN" else 0,
                    price if action == "CLOSE" else None,
                    LOT_SIZE,
                    sl, tgt, conf,
                    "OPEN" if action == "OPEN" else reason or "CLOSED",
                    pnl, self.mode, reason,
                ),
            )
        except Exception as exc:
            logger.error(f"_log_trade: {exc}")


# Module-level singleton
paper_engine = _PaperTradingEngine()
