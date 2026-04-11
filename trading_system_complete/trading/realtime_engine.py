"""
Real-Time Market Data Engine
=============================
Fetches NIFTY 50 live price every ~1 second during market hours.

Data sources — tried in priority order:
  1. Zerodha KiteConnect LTP  (real-time, authenticated, PRIMARY)
  2. NSE India public API     (real-time, no auth, SECONDARY)
  3. Yahoo Finance ^NSEI      (~15-min delayed, last resort)

Builds 1-minute OHLCV candles in memory.
Thread-safe singleton — import `realtime_engine` directly:
    from trading.realtime_engine import realtime_engine
    realtime_engine.start()
    snap = realtime_engine.snapshot()
"""

import threading
import time
import sys
import os
import requests
from collections import deque
from datetime import datetime, date
import pytz
from loguru import logger

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

IST = pytz.timezone("Asia/Kolkata")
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
    "Accept-Encoding": "gzip, deflate, br",
    "Referer":         "https://www.nseindia.com/",
    "Connection":      "keep-alive",
}


class _RealtimeEngine:
    """
    Background-thread price fetcher + 1-min candle builder.

    Data sources (tried in order):
      1. Zerodha KiteConnect OHLC API — real-time when access_token is set
      2. NSE /api/allIndices           — real-time, no API key
      3. Yahoo Finance ^NSEI           — ~15-min delayed last-resort
    """

    def __init__(self):
        self.is_running    = False
        self.current_price = 0.0
        self.prev_close    = 0.0
        self.day_open      = 0.0
        self.day_high      = 0.0
        self.day_low       = 0.0
        self.last_update: datetime | None = None
        self.data_source   = "NONE"       # tracks which source last succeeded

        self.ticks      = deque(maxlen=7200)
        self.candles_1m = deque(maxlen=500)
        self._cur_candle: dict | None = None

        self._sess = requests.Session()
        self._sess.headers.update(_NSE_HEADERS)
        self._nse_ready   = False
        self._nse_warm_ts = 0.0
        self._fail_streak = 0

        self._lock = threading.Lock()

    # ── Public API ───────────────────────────────────────────────────────────

    def start(self):
        """Start background fetch thread (idempotent)."""
        if self.is_running:
            return
        self.is_running = True
        t = threading.Thread(target=self._run, daemon=True, name="RealtimeEngine")
        t.start()
        logger.info("RealtimeEngine: started")

    def stop(self):
        self.is_running = False
        logger.info("RealtimeEngine: stopped")

    def snapshot(self) -> dict:
        with self._lock:
            p    = self.current_price
            prev = self.prev_close or p
            chg  = round(p - prev, 2) if prev else 0.0
            pct  = round(chg / prev * 100, 2) if prev else 0.0
            return {
                "price":        round(p, 2),
                "prev_close":   round(prev, 2),
                "change":       chg,
                "change_pct":   pct,
                "day_open":     round(self.day_open, 2),
                "day_high":     round(self.day_high, 2),
                "day_low":      round(self.day_low, 2),
                "is_market":    self._market_open(),
                "data_source":  self.data_source,
                "updated_at":   self.last_update.isoformat() if self.last_update else None,
                "n_candles_1m": len(self.candles_1m),
            }

    def get_candles(self, n: int = 100) -> list:
        with self._lock:
            src = list(self.candles_1m)[-n:]
        return [
            {"t": c["time"].isoformat(), "o": c["open"],
             "h": c["high"],            "l": c["low"],
             "c": c["close"],           "v": c.get("volume", 0)}
            for c in src
        ]

    def get_close_series(self, n: int = 60) -> list:
        with self._lock:
            candles = list(self.candles_1m)[-n:]
        return [c["close"] for c in candles]

    # ── Internal helpers ─────────────────────────────────────────────────────

    @staticmethod
    def _market_open() -> bool:
        now = datetime.now(IST)
        if now.weekday() >= 5:
            return False
        t = (now.hour, now.minute)
        return MARKET_OPEN <= t < MARKET_CLOSE

    # ── Source 1: Zerodha ────────────────────────────────────────────────────

    def _fetch_zerodha(self) -> float | None:
        """
        Primary source: Zerodha KiteConnect OHLC API.
        Returns LTP and also refreshes day OHLC data.
        """
        try:
            from utils.zerodha_client import zerodha_client
            if not zerodha_client.is_connected:
                return None
            data = zerodha_client.get_nifty_ohlc()
            if data and data.get("last_price", 0) > 0:
                ltp = float(data["last_price"])
                with self._lock:
                    if data.get("open",  0) > 0: self.day_open  = float(data["open"])
                    if data.get("high",  0) > 0: self.day_high  = float(data["high"])
                    if data.get("low",   0) > 0: self.day_low   = float(data["low"])
                    if data.get("close", 0) > 0: self.prev_close = float(data["close"])
                self.data_source = "ZERODHA"
                return ltp
        except Exception as e:
            logger.debug(f"Zerodha fetch error: {e}")
        return None

    # ── Source 2: NSE public API ─────────────────────────────────────────────

    def _warm_nse(self):
        now = time.monotonic()
        if not self._nse_ready or (now - self._nse_warm_ts) > 300:
            try:
                self._sess.get("https://www.nseindia.com", timeout=6)
                self._nse_ready   = True
                self._nse_warm_ts = now
            except Exception:
                pass

    def _fetch_nse(self) -> float | None:
        try:
            self._warm_nse()
            r = self._sess.get("https://www.nseindia.com/api/allIndices", timeout=4)
            if r.status_code == 200:
                for row in r.json().get("data", []):
                    if row.get("indexSymbol") == "NIFTY 50":
                        ltp = float(row.get("last") or 0)
                        if ltp > 0:
                            with self._lock:
                                self.prev_close = float(row.get("previousClose") or ltp)
                                self.day_open   = float(row.get("open")          or ltp)
                                self.day_high   = float(row.get("dayHigh")       or ltp)
                                self.day_low    = float(row.get("dayLow")        or ltp)
                            self.data_source = "NSE"
                            return ltp
        except Exception as e:
            logger.debug(f"NSE fetch error: {e}")
        return None

    # ── Source 3: Yahoo Finance ──────────────────────────────────────────────

    def _fetch_yahoo(self) -> float | None:
        try:
            import yfinance as yf
            info = yf.Ticker("^NSEI").info
            p = info.get("regularMarketPrice") or info.get("previousClose")
            if p:
                self.data_source = "YAHOO"
                return float(p)
        except Exception:
            pass
        return None

    # ── Composite fetch (priority order) ────────────────────────────────────

    def _fetch(self) -> float | None:
        p = self._fetch_zerodha()
        if p is None:
            p = self._fetch_nse()
        if p is None:
            p = self._fetch_yahoo()
        return p

    # ── Tick & candle building ────────────────────────────────────────────────

    def _on_tick(self, price: float):
        now = datetime.now(IST)
        with self._lock:
            self.current_price = price
            self.last_update   = now
            self.ticks.append({"p": round(price, 2), "ts": now.isoformat()})
            self._build_candle(price, now)

    def _build_candle(self, price: float, now: datetime):
        slot = now.replace(second=0, microsecond=0)
        c = self._cur_candle
        if c is None or c["time"] != slot:
            if c is not None:
                self.candles_1m.append(dict(c))
            self._cur_candle = {
                "time": slot, "open": price,
                "high": price, "low":  price, "close": price, "volume": 0,
            }
        else:
            c["high"]  = max(c["high"],  price)
            c["low"]   = min(c["low"],   price)
            c["close"] = price

    def _run(self):
        while self.is_running:
            t0 = time.monotonic()
            try:
                in_mkt   = self._market_open()
                interval = 1.5 if in_mkt else 60.0

                price = self._fetch()
                if price and price > 0:
                    self._on_tick(price)
                    self._fail_streak = 0
                else:
                    self._fail_streak += 1
                    if self._fail_streak >= 5:
                        self._nse_ready = False

                elapsed   = time.monotonic() - t0
                sleep_for = max(0.05, interval - elapsed)
                time.sleep(sleep_for)

            except Exception as e:
                logger.error(f"RealtimeEngine._run: {e}")
                time.sleep(5)


# ── Public singleton ──────────────────────────────────────────────────────────
realtime_engine = _RealtimeEngine()
