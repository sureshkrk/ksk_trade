"""
Zerodha Service
===============
Thin wrapper around KiteConnect.  Handles credentials, session generation,
live quotes, historical data, and order placement.

MVC Role: Service layer.  Controllers and Graph nodes call this service;
          they never touch KiteConnect directly.
"""

import os
import re
import time
from datetime import datetime, timedelta
from typing import Optional, Dict, List, Any
import pytz
import pandas as pd
from loguru import logger
from retry import retry

try:
    from kiteconnect import KiteConnect, KiteTicker
except ImportError:
    KiteConnect = None  # type: ignore
    KiteTicker = None   # type: ignore

from config.settings import config

IST = pytz.timezone("Asia/Kolkata")
_ENV_PATH = os.path.join(os.path.dirname(__file__), "..", "..", ".env")


def _write_env_key(key: str, value: str) -> None:
    """Update or append a key=value line in the .env file (in-place)."""
    env_path = os.path.abspath(_ENV_PATH)
    try:
        content = open(env_path, encoding="utf-8").read() if os.path.exists(env_path) else ""
        pattern = rf"^{re.escape(key)}\s*=.*$"
        if re.search(pattern, content, flags=re.MULTILINE):
            content = re.sub(pattern, f"{key}={value}", content, flags=re.MULTILINE)
        else:
            content = content.rstrip("\n") + f"\n{key}={value}\n"
        with open(env_path, "w", encoding="utf-8") as f:
            f.write(content)
    except Exception as exc:  # pylint: disable=broad-except
        logger.error(f"_write_env_key({key}): {exc}")


class ZerodhaService:
    """KiteConnect client — safe to import when credentials are absent."""

    def __init__(self):
        self.ist = IST
        self.ticker: Optional[Any] = None
        self._kite: Optional[Any] = None
        self._reload()

    # ── Private ──────────────────────────────────────────────────────────────

    def _reload(self) -> None:
        """Re-read config and rebuild KiteConnect instance."""
        if KiteConnect is None:
            logger.warning("kiteconnect package not installed")
            return
        try:
            if config.zerodha.is_configured:
                self._kite = KiteConnect(api_key=config.zerodha.api_key)
                if config.zerodha.access_token:
                    self._kite.set_access_token(config.zerodha.access_token)
                    logger.info("ZerodhaService: access token loaded from config")
        except Exception as exc:
            logger.error(f"ZerodhaService._reload: {exc}")

    # ── Properties ───────────────────────────────────────────────────────────

    @property
    def is_configured(self) -> bool:
        return config.zerodha.is_configured

    @property
    def is_connected(self) -> bool:
        if not self._kite or not config.zerodha.access_token:
            return False
        try:
            self._kite.profile()
            return True
        except Exception:
            return False

    # ── Authentication ────────────────────────────────────────────────────────

    def login_url(self) -> Optional[str]:
        if self._kite:
            return self._kite.login_url()
        return None

    def generate_session(self, request_token: str) -> Optional[str]:
        """Exchange request_token for access_token; persist to .env."""
        if not self._kite:
            return None
        try:
            data = self._kite.generate_session(request_token, api_secret=config.zerodha.api_secret)
            access_token = data["access_token"]
            self._kite.set_access_token(access_token)
            _write_env_key("ZERODHA_ACCESS_TOKEN", access_token)
            logger.info(f"ZerodhaService: new access token saved ({access_token[:8]}…)")
            return access_token
        except Exception as exc:
            logger.error(f"generate_session: {exc}")
            return None

    def set_access_token(self, token: str) -> None:
        _write_env_key("ZERODHA_ACCESS_TOKEN", token)
        if self._kite:
            self._kite.set_access_token(token)

    def save_credentials(self, api_key: str, api_secret: str, user_id: str) -> None:
        _write_env_key("ZERODHA_API_KEY", api_key)
        _write_env_key("ZERODHA_API_SECRET", api_secret)
        _write_env_key("ZERODHA_USER_ID", user_id)
        self._reload()

    # ── Profile ───────────────────────────────────────────────────────────────

    def get_profile(self) -> Optional[Dict]:
        if not self._kite:
            return None
        try:
            return self._kite.profile()
        except Exception as exc:
            logger.error(f"get_profile: {exc}")
            return None

    # ── Market data ───────────────────────────────────────────────────────────

    @retry(tries=3, delay=1, backoff=2, logger=None)
    def get_ltp(self, instruments: List[str]) -> Optional[Dict]:
        if not self._kite:
            return None
        try:
            return self._kite.ltp(instruments)
        except Exception as exc:
            logger.error(f"get_ltp: {exc}")
            return None

    @retry(tries=3, delay=1, backoff=2, logger=None)
    def get_ohlc(self, instruments: List[str]) -> Optional[Dict]:
        if not self._kite:
            return None
        try:
            return self._kite.ohlc(instruments)
        except Exception as exc:
            logger.error(f"get_ohlc: {exc}")
            return None

    @retry(tries=3, delay=1, backoff=2, logger=None)
    def get_quote(self, instruments: List[str]) -> Optional[Dict]:
        if not self._kite:
            return None
        try:
            return self._kite.quote(instruments)
        except Exception as exc:
            logger.error(f"get_quote: {exc}")
            return None

    def get_historical_data(
        self,
        instrument_token: int,
        from_date: datetime,
        to_date: datetime,
        interval: str = "3minute",
        continuous: bool = False,
        oi: bool = False,
    ) -> Optional[pd.DataFrame]:
        if not self._kite:
            return None
        try:
            data = self._kite.historical_data(
                instrument_token, from_date, to_date, interval, continuous=continuous, oi=oi
            )
            return pd.DataFrame(data) if data else None
        except Exception as exc:
            logger.error(f"get_historical_data: {exc}")
            return None

    def get_instruments(self, exchange: str = "NSE") -> Optional[pd.DataFrame]:
        if not self._kite:
            return None
        try:
            data = self._kite.instruments(exchange)
            return pd.DataFrame(data)
        except Exception as exc:
            logger.error(f"get_instruments: {exc}")
            return None

    # ── Order placement ───────────────────────────────────────────────────────

    def place_order(
        self,
        tradingsymbol: str,
        exchange: str,
        transaction_type: str,
        quantity: int,
        product: str = "MIS",
        order_type: str = "MARKET",
        price: float = 0.0,
        trigger_price: float = 0.0,
        tag: str = "trading_system",
    ) -> Optional[str]:
        if not self._kite:
            return None
        try:
            order_id = self._kite.place_order(
                variety=self._kite.VARIETY_REGULAR,
                exchange=exchange,
                tradingsymbol=tradingsymbol,
                transaction_type=transaction_type,
                quantity=quantity,
                product=product,
                order_type=order_type,
                price=price if order_type != "MARKET" else None,
                trigger_price=trigger_price if trigger_price else None,
                tag=tag,
            )
            logger.info(f"Order placed: {order_id} {transaction_type} {tradingsymbol}")
            return str(order_id)
        except Exception as exc:
            logger.error(f"place_order: {exc}")
            return None

    def get_orders(self) -> Optional[List[Dict]]:
        if not self._kite:
            return None
        try:
            return self._kite.orders()
        except Exception as exc:
            logger.error(f"get_orders: {exc}")
            return None

    def get_positions(self) -> Optional[Dict]:
        if not self._kite:
            return None
        try:
            return self._kite.positions()
        except Exception as exc:
            logger.error(f"get_positions: {exc}")
            return None

    def cancel_order(self, order_id: str) -> bool:
        if not self._kite:
            return False
        try:
            self._kite.cancel_order(variety=self._kite.VARIETY_REGULAR, order_id=order_id)
            return True
        except Exception as exc:
            logger.error(f"cancel_order {order_id}: {exc}")
            return False


# Module-level singleton
zerodha_service = ZerodhaService()
# Alias used in some legacy imports
zerodha_client = zerodha_service
