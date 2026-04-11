"""
Zerodha KiteConnect API Wrapper
Handles authentication, data fetching, and order execution.

Credential flow
---------------
1.  User enters API Key / Secret / User ID in the UI (Settings → Zerodha).
2.  Credentials are saved to .env via save_credentials().
3.  User opens the KiteConnect login URL (returned by login_url()).
4.  After Zerodha login, user submits the request_token to generate_session().
5.  Access token is stored in .env (ZERODHA_ACCESS_TOKEN) and activated.
6.  realtime_engine, pipelines, and live trading all use this token.
"""

from kiteconnect import KiteConnect, KiteTicker
from typing import List, Dict, Optional, Any
import pandas as pd
from datetime import datetime, timedelta
import pytz
from loguru import logger
import sys
import os
import re
import time
from retry import retry

from config.settings import config

# Configure logger
logger.remove()
logger.add(sys.stdout, level=config.logging.level)
logger.add(config.logging.file_path, rotation="1 day", retention="30 days")

# Path to .env file relative to project root (one level up from utils/)
_ENV_PATH = os.path.join(os.path.dirname(__file__), "..", ".env")


def _write_env_key(key: str, value: str):
    """Update or append a key=value line in the .env file."""
    env_path = os.path.abspath(_ENV_PATH)
    try:
        if os.path.exists(env_path):
            with open(env_path, "r", encoding="utf-8") as f:
                content = f.read()
            pattern = rf"^{re.escape(key)}\s*=.*$"
            if re.search(pattern, content, flags=re.MULTILINE):
                content = re.sub(pattern, f"{key}={value}", content, flags=re.MULTILINE)
            else:
                content = content.rstrip("\n") + f"\n{key}={value}\n"
        else:
            content = f"{key}={value}\n"
        with open(env_path, "w", encoding="utf-8") as f:
            f.write(content)
    except Exception as e:
        logger.error(f"_write_env_key({key}): {e}")


class ZerodhaClient:
    """
    Zerodha KiteConnect API Client.

    Safe to import even when credentials are not yet configured —
    all methods that need authentication check is_connected first and
    return None / raise a clear error instead of crashing.
    """

    def __init__(self):
        self.ist = pytz.timezone("Asia/Kolkata")
        self.ticker: Optional[KiteTicker] = None
        self._kite: Optional[KiteConnect]  = None
        self._reload_from_config()

    # ──────────────────────────────────────────────────────────────────────────
    # Properties
    # ──────────────────────────────────────────────────────────────────────────

    @property
    def is_configured(self) -> bool:
        """API key + secret + user_id are set (not placeholder values)."""
        return config.zerodha.is_configured

    @property
    def is_connected(self) -> bool:
        """An access_token is set and ready to use."""
        return self._kite is not None and bool(self.access_token)

    @property
    def kite(self) -> Optional[KiteConnect]:
        """The underlying KiteConnect instance (None if not configured)."""
        return self._kite

    # ──────────────────────────────────────────────────────────────────────────
    # Credentials management
    # ──────────────────────────────────────────────────────────────────────────

    def _reload_from_config(self):
        """(Re)initialise kite object from current config values."""
        self.api_key    = config.zerodha.api_key    or ""
        self.api_secret = config.zerodha.api_secret or ""
        self.user_id    = config.zerodha.user_id    or ""
        self.access_token: Optional[str] = config.zerodha.access_token

        if self.is_configured:
            try:
                self._kite = KiteConnect(api_key=self.api_key)
                if self.access_token:
                    self._kite.set_access_token(self.access_token)
                    logger.info("ZerodhaClient: configured & access_token loaded from env")
                else:
                    logger.info("ZerodhaClient: configured but no access_token yet")
            except Exception as e:
                logger.warning(f"ZerodhaClient: KiteConnect init error — {e}")
                self._kite = None
        else:
            self._kite = None
            logger.info("ZerodhaClient: not configured — waiting for credentials")

    def save_credentials(
        self,
        api_key: str,
        api_secret: str,
        user_id: str,
        password: str = "",
        totp_secret: str = "",
    ) -> bool:
        """
        Persist credentials to .env and reinitialise the client.

        Returns True on success.
        """
        try:
            _write_env_key("ZERODHA_API_KEY",    api_key.strip())
            _write_env_key("ZERODHA_API_SECRET",  api_secret.strip())
            _write_env_key("ZERODHA_USER_ID",     user_id.strip())
            if password:
                _write_env_key("ZERODHA_PASSWORD",  password.strip())
            if totp_secret:
                _write_env_key("ZERODHA_TOTP_SECRET", totp_secret.strip())

            # Refresh os.environ so pydantic re-reads the values
            os.environ["ZERODHA_API_KEY"]    = api_key.strip()
            os.environ["ZERODHA_API_SECRET"] = api_secret.strip()
            os.environ["ZERODHA_USER_ID"]    = user_id.strip()
            if password:
                os.environ["ZERODHA_PASSWORD"] = password.strip()
            if totp_secret:
                os.environ["ZERODHA_TOTP_SECRET"] = totp_secret.strip()

            # Reload config & kite
            config.zerodha = type(config.zerodha)()
            self._reload_from_config()
            logger.info("ZerodhaClient: credentials saved & reloaded")
            return True
        except Exception as e:
            logger.error(f"ZerodhaClient.save_credentials: {e}")
            return False

    # ──────────────────────────────────────────────────────────────────────────
    # Auth
    # ──────────────────────────────────────────────────────────────────────────

    def login_url(self) -> str:
        """Return the KiteConnect login URL (user must open in browser)."""
        if not self.is_configured:
            return ""
        return self._kite.login_url()

    def generate_session(self, request_token: str) -> Optional[str]:
        """
        Exchange a request_token for an access_token.

        Saves the access_token to .env and activates it.
        Returns the access_token on success, None on failure.
        """
        if not self.is_configured or not self._kite:
            raise RuntimeError("Zerodha not configured — save credentials first")
        data = self._kite.generate_session(
            request_token=request_token,
            api_secret=self.api_secret,
        )
        token = data["access_token"]
        self.set_access_token(token, persist=True)
        return token

    def set_access_token(self, access_token: str, persist: bool = True):
        """Activate an access_token (and optionally save it to .env)."""
        self.access_token = access_token
        if self._kite:
            self._kite.set_access_token(access_token)
        os.environ["ZERODHA_ACCESS_TOKEN"] = access_token
        if persist:
            _write_env_key("ZERODHA_ACCESS_TOKEN", access_token)
        logger.info("ZerodhaClient: access_token set")

    def get_profile(self) -> Optional[Dict]:
        """Fetch user profile — doubles as a connectivity test."""
        if not self.is_connected:
            return None
        try:
            return self._kite.profile()
        except Exception as e:
            logger.error(f"get_profile: {e}")
            return None

    # ──────────────────────────────────────────────────────────────────────────
    # Login wrapper (backwards-compat)
    # ──────────────────────────────────────────────────────────────────────────

    def login(self, request_token: Optional[str] = None) -> str:
        """
        Login to Zerodha
        
        Args:
            request_token: Request token from Zerodha login redirect
            
        Returns:
            Login URL or success message
        """
        try:
            if request_token:
                token = self.generate_session(request_token)
                return "Login successful"
            else:
                return self.login_url()
        except Exception as e:
            logger.error(f"Zerodha login failed: {e}")
            raise
    
    @retry(tries=3, delay=2)
    def get_instruments(self, exchange: str = "NFO") -> pd.DataFrame:
        """Get instruments list"""
        if not self.is_connected:
            raise RuntimeError("Zerodha not connected")
        try:
            instruments = self._kite.instruments(exchange)
            df = pd.DataFrame(instruments)
            logger.info(f"Fetched {len(df)} instruments from {exchange}")
            return df
        except Exception as e:
            logger.error(f"Failed to fetch instruments: {e}")
            raise

    @retry(tries=3, delay=2)
    def get_historical_data(
        self,
        instrument_token: int,
        from_date: datetime,
        to_date: datetime,
        interval: str = "3minute"
    ) -> pd.DataFrame:
        """Get historical OHLC data"""
        if not self.is_connected:
            raise RuntimeError("Zerodha not connected")
        try:
            data = self._kite.historical_data(
                instrument_token=instrument_token,
                from_date=from_date,
                to_date=to_date,
                interval=interval
            )
            df = pd.DataFrame(data)
            if not df.empty:
                df["instrument_token"] = instrument_token
                logger.info(f"Fetched {len(df)} candles for token {instrument_token}")
            return df
        except Exception as e:
            logger.error(f"Failed to fetch historical data: {e}")
            raise

    @retry(tries=3, delay=1)
    def get_quote(self, instruments: List[str]) -> Dict:
        """Get real-time quotes"""
        if not self.is_connected:
            raise RuntimeError("Zerodha not connected")
        try:
            return self._kite.quote(instruments)
        except Exception as e:
            logger.error(f"Failed to fetch quotes: {e}")
            raise
        except Exception as e:
            logger.error(f"Failed to fetch quotes: {e}")
            raise
    
    @retry(tries=3, delay=1)
    def get_ltp(self, instruments: List[str]) -> Dict:
        """Get Last Traded Price"""
        if not self.is_connected:
            raise RuntimeError("Zerodha not connected")
        try:
            return self._kite.ltp(instruments)
        except Exception as e:
            logger.error(f"Failed to fetch LTP: {e}")
            raise

    @retry(tries=3, delay=1)
    def get_ohlc(self, instruments: List[str]) -> Dict:
        """Get OHLC data for instruments"""
        if not self.is_connected:
            raise RuntimeError("Zerodha not connected")
        try:
            return self._kite.ohlc(instruments)
        except Exception as e:
            logger.error(f"Failed to fetch OHLC: {e}")
            raise

    def get_option_chain(self, underlying: str, expiry: Optional[datetime] = None) -> pd.DataFrame:
        """Get option chain for an underlying."""
        instruments = self.get_instruments("NFO")
        options = instruments[
            (instruments["name"] == underlying) &
            (instruments["instrument_type"].isin(["CE", "PE"]))
        ].copy()
        if expiry:
            options = options[options["expiry"] == expiry]
        else:
            options = options[options["expiry"] == options["expiry"].min()]
        logger.info(f"Fetched option chain for {underlying}: {len(options)} contracts")
        return options

    @retry(tries=3, delay=1)
    def get_margins(self) -> Dict:
        """Get account margins"""
        if not self.is_connected:
            raise RuntimeError("Zerodha not connected")
        try:
            return self._kite.margins()
        except Exception as e:
            logger.error(f"Failed to fetch margins: {e}")
            raise

    @retry(tries=3, delay=1)
    def get_positions(self) -> Dict:
        """Get current positions"""
        if not self.is_connected:
            raise RuntimeError("Zerodha not connected")
        try:
            return self._kite.positions()
        except Exception as e:
            logger.error(f"Failed to fetch positions: {e}")
            raise

    @retry(tries=3, delay=1)
    def get_holdings(self) -> List[Dict]:
        """Get holdings"""
        if not self.is_connected:
            raise RuntimeError("Zerodha not connected")
        try:
            return self._kite.holdings()
        except Exception as e:
            logger.error(f"Failed to fetch holdings: {e}")
            raise

    @retry(tries=3, delay=1)
    def get_orders(self) -> List[Dict]:
        """Get all orders"""
        if not self.is_connected:
            raise RuntimeError("Zerodha not connected")
        try:
            return self._kite.orders()
        except Exception as e:
            logger.error(f"Failed to fetch orders: {e}")
            raise
    
    def place_order(
        self,
        tradingsymbol: str,
        exchange: str,
        transaction_type: str,
        quantity: int,
        product: str = "MIS",
        order_type: str = "MARKET",
        price: Optional[float] = None,
        trigger_price: Optional[float] = None,
        validity: str = "DAY"
    ) -> str:
        """
        Place an order
        
        Args:
            tradingsymbol: Trading symbol
            exchange: Exchange (NSE, NFO, etc.)
            transaction_type: BUY or SELL
            quantity: Quantity
            product: Product type (MIS, CNC, NRML)
            order_type: Order type (MARKET, LIMIT, SL, SL-M)
            price: Price for LIMIT orders
            trigger_price: Trigger price for SL orders
            validity: Order validity (DAY, IOC)
            
        Returns:
            Order ID
        """
        if config.trading.mode == "PAPER":
            logger.info(f"PAPER ORDER: {transaction_type} {quantity} {tradingsymbol} @ {price or 'MARKET'}")
            return f"PAPER_{int(time.time())}"
        if not self.is_connected:
            raise RuntimeError("Zerodha not connected — cannot place live order")
        try:
            order_id = self._kite.place_order(
                variety=self._kite.VARIETY_REGULAR,
                exchange=exchange,
                tradingsymbol=tradingsymbol,
                transaction_type=transaction_type,
                quantity=quantity,
                product=product,
                order_type=order_type,
                price=price,
                trigger_price=trigger_price,
                validity=validity,
            )
            logger.info(f"Order placed: {order_id}")
            return order_id
        except Exception as e:
            logger.error(f"Order placement failed: {e}")
            raise

    def modify_order(
        self,
        order_id: str,
        quantity: Optional[int] = None,
        price: Optional[float] = None,
        trigger_price: Optional[float] = None,
        order_type: Optional[str] = None
    ):
        """Modify an existing order"""
        if config.trading.mode == "PAPER":
            logger.info(f"PAPER MODIFY: Order {order_id}")
            return
        if not self.is_connected:
            raise RuntimeError("Zerodha not connected")
        try:
            self._kite.modify_order(
                variety=self._kite.VARIETY_REGULAR,
                order_id=order_id,
                quantity=quantity,
                price=price,
                trigger_price=trigger_price,
                order_type=order_type,
            )
            logger.info(f"Order modified: {order_id}")
        except Exception as e:
            logger.error(f"Order modification failed: {e}")
            raise

    def cancel_order(self, order_id: str):
        """Cancel an order"""
        if config.trading.mode == "PAPER":
            logger.info(f"PAPER CANCEL: Order {order_id}")
            return
        if not self.is_connected:
            raise RuntimeError("Zerodha not connected")
        try:
            self._kite.cancel_order(variety=self._kite.VARIETY_REGULAR, order_id=order_id)
            logger.info(f"Order cancelled: {order_id}")
        except Exception as e:
            logger.error(f"Order cancellation failed: {e}")
            raise

    def start_websocket(self, tokens: List[int], on_ticks_callback, on_connect_callback=None):
        """Start KiteTicker WebSocket for real-time tick data."""
        if not self.is_connected:
            raise RuntimeError("Zerodha not connected — cannot start WebSocket")
        try:
            self.ticker = KiteTicker(self.api_key, self.access_token)

            def on_ticks(ws, ticks):
                on_ticks_callback(ticks)

            def on_connect(ws, response):
                logger.info("KiteTicker WebSocket connected")
                ws.subscribe(tokens)
                ws.set_mode(ws.MODE_FULL, tokens)
                if on_connect_callback:
                    on_connect_callback(ws, response)

            self.ticker.on_ticks   = on_ticks
            self.ticker.on_connect = on_connect
            self.ticker.on_close   = lambda ws, c, r: logger.warning(f"KiteTicker closed: {c} {r}")
            self.ticker.on_error   = lambda ws, c, r: logger.error(f"KiteTicker error: {c} {r}")
            self.ticker.connect(threaded=True)
            logger.info("KiteTicker WebSocket started")
        except Exception as e:
            logger.error(f"WebSocket start failed: {e}")
            raise

    def stop_websocket(self):
        """Stop WebSocket connection"""
        if self.ticker:
            self.ticker.close()
            logger.info("KiteTicker WebSocket stopped")

    def get_nifty_index_value(self) -> Optional[float]:
        """Get current NIFTY 50 index LTP via Kite (returns None if not connected)."""
        if not self.is_connected:
            return None
        try:
            data = self._kite.ltp(["NSE:NIFTY 50"])
            return float(data["NSE:NIFTY 50"]["last_price"])
        except Exception as e:
            logger.error(f"get_nifty_index_value: {e}")
            return None

    def get_nifty_ohlc(self) -> Optional[Dict]:
        """Return OHLC dict for NIFTY 50 (keys: open, high, low, close, last_price, prev_close)."""
        if not self.is_connected:
            return None
        try:
            data = self._kite.ohlc(["NSE:NIFTY 50"])
            d = data.get("NSE:NIFTY 50", {})
            ohlc = d.get("ohlc", {})
            return {
                "open":       float(ohlc.get("open",  0)),
                "high":       float(ohlc.get("high",  0)),
                "low":        float(ohlc.get("low",   0)),
                "close":      float(ohlc.get("close", 0)),
                "last_price": float(d.get("last_price", 0)),
                "prev_close": float(d.get("net_change", 0)),   # approximate
            }
        except Exception as e:
            logger.error(f"get_nifty_ohlc: {e}")
            return None


# Global Zerodha client instance
zerodha_client = ZerodhaClient()


def get_zerodha_client() -> ZerodhaClient:
    """Get Zerodha client instance"""
    return zerodha_client


if __name__ == "__main__":
    # Test Zerodha connection
    print("Testing Zerodha API...")
    
    # Note: You need to login first and get access token
    # Uncomment and use your access token
    # zerodha_client.set_access_token("your_access_token")
    
    # Test functions
    # instruments = zerodha_client.get_instruments("NFO")
    # print(f"Total NFO instruments: {len(instruments)}")
    
    print("✓ Zerodha client initialized")
