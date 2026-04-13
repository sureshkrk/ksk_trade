"""
Realtime Engine
===============
Background-thread price fetcher + 1-minute candle builder.

Data sources (tried in priority order):
  1. Zerodha KiteConnect OHLC  (real-time, authenticated)
  2. NSE /api/allIndices        (real-time, no key)
  3. Yahoo Finance ^NSEI        (~15-min delayed, last resort)

MVC Role: Domain service.  Called by TradingController and Graph nodes.
"""

import threading
import time
import requests
from collections import deque
from datetime import datetime, date
from typing import Dict, Any
import pytz
from loguru import logger

IST          = pytz.timezone("Asia/Kolkata")
MARKET_OPEN  = (9, 15)
MARKET_CLOSE = (15, 30)

_NSE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept":          "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer":         "https://www.nseindia.com/",
    "Connection":      "keep-alive",
}


class _RealtimeEngine:

    def __init__(self):
        self.is_running     = False
        self.current_price  = 0.0
        self.day_high       = 0.0
        self.day_low        = 0.0
        self.prev_close     = 0.0
        self._candles: deque = deque(maxlen=200)
        self._lock          = threading.Lock()
        self._thread        = None
        self._cur_candle    = None
        self._cur_min       = None
        self._nse_sess      = requests.Session()
        self._nse_sess.headers.update(_NSE_HEADERS)

    # ── Public ────────────────────────────────────────────────────────────────

    def start(self) -> None:
        if self.is_running:
            return
        self.is_running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        logger.info("RealtimeEngine started")

    def stop(self) -> None:
        self.is_running = False
        logger.info("RealtimeEngine stopped")

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            change = self.current_price - self.prev_close
            pct    = (change / self.prev_close * 100) if self.prev_close else 0.0
            return {
                "ltp": self.current_price,
                "day_high": self.day_high,
                "day_low":  self.day_low,
                "change":   round(change, 2),
                "change_pct": round(pct, 2),
            }

    def get_candles(self, n: int = 100) -> list:
        with self._lock:
            candles = list(self._candles)
        return candles[-n:]

    # ── Private ───────────────────────────────────────────────────────────────

    def _loop(self) -> None:
        while self.is_running:
            try:
                price = self._fetch_price()
                if price:
                    self._update(price)
            except Exception as exc:
                logger.debug(f"RealtimeEngine tick error: {exc}")
            time.sleep(1)

    def _fetch_price(self) -> float:
        # Source 1: Zerodha
        price = self._from_zerodha()
        if price:
            return price
        # Source 2: NSE
        price = self._from_nse()
        if price:
            return price
        # Source 3: Yahoo
        return self._from_yahoo()

    def _from_zerodha(self) -> float:
        try:
            from app.services.zerodha_service import zerodha_service  # pylint: disable=import-outside-toplevel
            if not zerodha_service.is_connected:
                return 0.0
            data = zerodha_service.get_ltp(["NSE:NIFTY 50"])
            if data:
                return float(data["NSE:NIFTY 50"]["last_price"])
        except Exception:
            pass
        return 0.0

    def _from_nse(self) -> float:
        try:
            r = self._nse_sess.get(
                "https://www.nseindia.com/api/allIndices", timeout=5
            )
            for item in r.json().get("data", []):
                if item.get("index") == "NIFTY 50":
                    return float(item["last"])
        except Exception:
            pass
        return 0.0

    def _from_yahoo(self) -> float:
        try:
            import yfinance as yf  # pylint: disable=import-outside-toplevel
            tick = yf.Ticker("^NSEI")
            hist = tick.history(period="1d", interval="1m")
            if not hist.empty:
                return float(hist["Close"].iloc[-1])
        except Exception:
            pass
        return 0.0

    def _update(self, price: float) -> None:
        now = datetime.now(IST)
        cur_min = now.replace(second=0, microsecond=0)

        with self._lock:
            self.current_price = price
            if price > self.day_high or self.day_high == 0:
                self.day_high = price
            if price < self.day_low or self.day_low == 0:
                self.day_low = price

            # 1-minute candle bookkeeping
            if self._cur_min != cur_min:
                if self._cur_candle:
                    self._candles.append(dict(self._cur_candle))
                self._cur_candle = {
                    "t": cur_min.isoformat(), "o": price, "h": price,
                    "l": price, "c": price, "v": 0,
                }
                self._cur_min = cur_min
            else:
                if self._cur_candle:
                    self._cur_candle["h"] = max(self._cur_candle["h"], price)
                    self._cur_candle["l"] = min(self._cur_candle["l"], price)
                    self._cur_candle["c"] = price


# Module-level singleton
realtime_engine = _RealtimeEngine()
