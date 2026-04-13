"""
Historical Data Pipeline
========================
Backfills nifty_3m_candle, nifty_daywise_data, instrument_master,
and trading_calendar from Zerodha historical API.

MVC Role: Pipeline (domain service, called by PipelineController).
"""

from datetime import datetime, timedelta
from typing import Optional
import pytz
import pandas as pd
from loguru import logger

from app.services.database_service import db
from app.services.zerodha_service import zerodha_service

IST = pytz.timezone("Asia/Kolkata")


class HistoricalPipeline:

    def __init__(self):
        self.db      = db
        self.zerodha = zerodha_service

    def fetch_all(self, days: int = 30) -> int:
        """Orchestrate full historical backfill. Returns total rows inserted."""
        logger.info(f"Historical backfill: last {days} days")
        total = 0
        total += self._fetch_nifty_3m(days)
        total += self._fetch_daywise(days)
        logger.info(f"Historical backfill complete: {total} rows")
        return total

    def _get_nifty_token(self) -> Optional[int]:
        rows = self.db.execute_query(
            "SELECT instrument_token FROM instrument_master "
            "WHERE tradingsymbol = 'NIFTY 50' AND exchange = 'NSE' LIMIT 1"
        )
        return int(rows[0]["instrument_token"]) if rows else None

    def _fetch_nifty_3m(self, days: int) -> int:
        token = self._get_nifty_token()
        if not token:
            logger.warning("No NIFTY 50 instrument token found")
            return 0
        to_date   = datetime.now(IST)
        from_date = to_date - timedelta(days=days)
        df = self.zerodha.get_historical_data(token, from_date, to_date, interval="3minute")
        if df is None or df.empty:
            logger.warning("No 3-min historical data from Zerodha")
            return 0
        count = 0
        for _, row in df.iterrows():
            try:
                self.db.execute_command(
                    """INSERT INTO nifty_3m_candle (candle_time, open, high, low, close, volume)
                       VALUES (%s, %s, %s, %s, %s, %s)
                       ON CONFLICT (candle_time) DO NOTHING""",
                    (row["date"], float(row["open"]), float(row["high"]),
                     float(row["low"]), float(row["close"]), int(row["volume"])),
                )
                count += 1
            except Exception as exc:
                logger.debug(f"3m insert skip: {exc}")
        logger.info(f"3m candles inserted: {count}")
        return count

    def _fetch_daywise(self, days: int) -> int:
        token = self._get_nifty_token()
        if not token:
            return 0
        to_date   = datetime.now(IST)
        from_date = to_date - timedelta(days=days)
        df = self.zerodha.get_historical_data(token, from_date, to_date, interval="day")
        if df is None or df.empty:
            return 0
        count = 0
        for _, row in df.iterrows():
            try:
                self.db.execute_command(
                    """INSERT INTO nifty_daywise_data (trade_date, open_price, high_price, low_price, close_price, volume)
                       VALUES (%s, %s, %s, %s, %s, %s)
                       ON CONFLICT (trade_date) DO NOTHING""",
                    (row["date"].date(), float(row["open"]), float(row["high"]),
                     float(row["low"]), float(row["close"]), int(row["volume"])),
                )
                count += 1
            except Exception as exc:
                logger.debug(f"daywise insert skip: {exc}")
        logger.info(f"Daywise rows inserted: {count}")
        return count

    def refresh_instruments(self, exchange: str = "NSE") -> int:
        df = self.zerodha.get_instruments(exchange)
        if df is None or df.empty:
            return 0
        count = 0
        for _, row in df.iterrows():
            try:
                self.db.execute_command(
                    """INSERT INTO instrument_master
                       (instrument_token, tradingsymbol, name, exchange, instrument_type, lot_size)
                       VALUES (%s, %s, %s, %s, %s, %s)
                       ON CONFLICT (instrument_token) DO NOTHING""",
                    (int(row["instrument_token"]), str(row["tradingsymbol"]),
                     str(row.get("name", "")), exchange,
                     str(row.get("instrument_type", "")), int(row.get("lot_size", 1))),
                )
                count += 1
            except Exception as exc:
                logger.debug(f"instrument insert skip: {exc}")
        return count


# Module-level singleton
historical_pipeline = HistoricalPipeline()
