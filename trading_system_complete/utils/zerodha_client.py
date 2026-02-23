"""
Zerodha KiteConnect API Wrapper
Handles authentication, data fetching, and order execution
"""

from kiteconnect import KiteConnect, KiteTicker
from typing import List, Dict, Optional, Any
import pandas as pd
from datetime import datetime, timedelta
import pytz
from loguru import logger
import sys
import time
from retry import retry

from config.settings import config

# Configure logger
logger.remove()
logger.add(sys.stdout, level=config.logging.level)
logger.add(config.logging.file_path, rotation="1 day", retention="30 days")


class ZerodhaClient:
    """Zerodha KiteConnect API Client"""
    
    def __init__(self):
        self.api_key = config.zerodha.api_key
        self.api_secret = config.zerodha.api_secret
        self.user_id = config.zerodha.user_id
        
        self.kite = KiteConnect(api_key=self.api_key)
        self.access_token = None
        self.ticker = None
        
        self.ist = pytz.timezone('Asia/Kolkata')
    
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
                # Generate access token
                data = self.kite.generate_session(
                    request_token=request_token,
                    api_secret=self.api_secret
                )
                self.access_token = data["access_token"]
                self.kite.set_access_token(self.access_token)
                
                logger.info("Zerodha login successful")
                return "Login successful"
            else:
                # Generate login URL
                login_url = self.kite.login_url()
                logger.info(f"Zerodha login URL: {login_url}")
                return login_url
                
        except Exception as e:
            logger.error(f"Zerodha login failed: {e}")
            raise
    
    def set_access_token(self, access_token: str):
        """Set access token manually"""
        self.access_token = access_token
        self.kite.set_access_token(access_token)
        logger.info("Access token set successfully")
    
    @retry(tries=3, delay=2)
    def get_instruments(self, exchange: str = "NFO") -> pd.DataFrame:
        """
        Get instruments list
        
        Args:
            exchange: Exchange name (NSE, BSE, NFO, BFO, etc.)
            
        Returns:
            DataFrame with instruments
        """
        try:
            instruments = self.kite.instruments(exchange)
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
        """
        Get historical OHLC data
        
        Args:
            instrument_token: Instrument token
            from_date: Start date
            to_date: End date
            interval: Data interval (minute, 3minute, 5minute, 15minute, 30minute, 60minute, day)
            
        Returns:
            DataFrame with OHLC data
        """
        try:
            data = self.kite.historical_data(
                instrument_token=instrument_token,
                from_date=from_date,
                to_date=to_date,
                interval=interval
            )
            
            df = pd.DataFrame(data)
            if not df.empty:
                df['instrument_token'] = instrument_token
                logger.info(f"Fetched {len(df)} candles for token {instrument_token}")
            
            return df
        except Exception as e:
            logger.error(f"Failed to fetch historical data: {e}")
            raise
    
    @retry(tries=3, delay=1)
    def get_quote(self, instruments: List[str]) -> Dict:
        """
        Get real-time quotes
        
        Args:
            instruments: List of instrument symbols (exchange:tradingsymbol)
            
        Returns:
            Dictionary with quote data
        """
        try:
            quotes = self.kite.quote(instruments)
            return quotes
        except Exception as e:
            logger.error(f"Failed to fetch quotes: {e}")
            raise
    
    @retry(tries=3, delay=1)
    def get_ltp(self, instruments: List[str]) -> Dict:
        """Get Last Traded Price"""
        try:
            ltp = self.kite.ltp(instruments)
            return ltp
        except Exception as e:
            logger.error(f"Failed to fetch LTP: {e}")
            raise
    
    @retry(tries=3, delay=1)
    def get_ohlc(self, instruments: List[str]) -> Dict:
        """Get OHLC data for instruments"""
        try:
            ohlc = self.kite.ohlc(instruments)
            return ohlc
        except Exception as e:
            logger.error(f"Failed to fetch OHLC: {e}")
            raise
    
    def get_option_chain(self, underlying: str, expiry: Optional[datetime] = None) -> pd.DataFrame:
        """
        Get option chain for an underlying
        
        Args:
            underlying: Underlying symbol (e.g., 'NIFTY', 'BANKNIFTY')
            expiry: Expiry date (defaults to nearest expiry)
            
        Returns:
            DataFrame with option chain
        """
        try:
            # Get all NFO instruments
            instruments = self.get_instruments("NFO")
            
            # Filter for the underlying
            options = instruments[
                (instruments['name'] == underlying) &
                (instruments['instrument_type'].isin(['CE', 'PE']))
            ].copy()
            
            if expiry:
                options = options[options['expiry'] == expiry]
            else:
                # Get nearest expiry
                options = options[options['expiry'] == options['expiry'].min()]
            
            logger.info(f"Fetched option chain for {underlying}: {len(options)} contracts")
            return options
            
        except Exception as e:
            logger.error(f"Failed to fetch option chain: {e}")
            raise
    
    @retry(tries=3, delay=1)
    def get_margins(self) -> Dict:
        """Get account margins"""
        try:
            margins = self.kite.margins()
            return margins
        except Exception as e:
            logger.error(f"Failed to fetch margins: {e}")
            raise
    
    @retry(tries=3, delay=1)
    def get_positions(self) -> Dict:
        """Get current positions"""
        try:
            positions = self.kite.positions()
            return positions
        except Exception as e:
            logger.error(f"Failed to fetch positions: {e}")
            raise
    
    @retry(tries=3, delay=1)
    def get_holdings(self) -> List[Dict]:
        """Get holdings"""
        try:
            holdings = self.kite.holdings()
            return holdings
        except Exception as e:
            logger.error(f"Failed to fetch holdings: {e}")
            raise
    
    @retry(tries=3, delay=1)
    def get_orders(self) -> List[Dict]:
        """Get all orders"""
        try:
            orders = self.kite.orders()
            return orders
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
        try:
            # Check if paper trading
            if config.trading.mode == "PAPER":
                logger.info(f"PAPER ORDER: {transaction_type} {quantity} {tradingsymbol} @ {price or 'MARKET'}")
                return f"PAPER_{int(time.time())}"
            
            # Place live order
            order_id = self.kite.place_order(
                variety=self.kite.VARIETY_REGULAR,
                exchange=exchange,
                tradingsymbol=tradingsymbol,
                transaction_type=transaction_type,
                quantity=quantity,
                product=product,
                order_type=order_type,
                price=price,
                trigger_price=trigger_price,
                validity=validity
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
        try:
            if config.trading.mode == "PAPER":
                logger.info(f"PAPER MODIFY: Order {order_id}")
                return
            
            self.kite.modify_order(
                variety=self.kite.VARIETY_REGULAR,
                order_id=order_id,
                quantity=quantity,
                price=price,
                trigger_price=trigger_price,
                order_type=order_type
            )
            
            logger.info(f"Order modified: {order_id}")
            
        except Exception as e:
            logger.error(f"Order modification failed: {e}")
            raise
    
    def cancel_order(self, order_id: str):
        """Cancel an order"""
        try:
            if config.trading.mode == "PAPER":
                logger.info(f"PAPER CANCEL: Order {order_id}")
                return
            
            self.kite.cancel_order(
                variety=self.kite.VARIETY_REGULAR,
                order_id=order_id
            )
            
            logger.info(f"Order cancelled: {order_id}")
            
        except Exception as e:
            logger.error(f"Order cancellation failed: {e}")
            raise
    
    def start_websocket(self, tokens: List[int], on_ticks_callback, on_connect_callback=None):
        """
        Start WebSocket for real-time data
        
        Args:
            tokens: List of instrument tokens to subscribe
            on_ticks_callback: Callback function for tick data
            on_connect_callback: Callback function on connection
        """
        try:
            self.ticker = KiteTicker(self.api_key, self.access_token)
            
            def on_ticks(ws, ticks):
                on_ticks_callback(ticks)
            
            def on_connect(ws, response):
                logger.info("WebSocket connected")
                ws.subscribe(tokens)
                ws.set_mode(ws.MODE_FULL, tokens)
                if on_connect_callback:
                    on_connect_callback(ws, response)
            
            def on_close(ws, code, reason):
                logger.warning(f"WebSocket closed: {code} - {reason}")
            
            def on_error(ws, code, reason):
                logger.error(f"WebSocket error: {code} - {reason}")
            
            self.ticker.on_ticks = on_ticks
            self.ticker.on_connect = on_connect
            self.ticker.on_close = on_close
            self.ticker.on_error = on_error
            
            # Start ticker in a separate thread
            self.ticker.connect(threaded=True)
            logger.info("WebSocket started")
            
        except Exception as e:
            logger.error(f"WebSocket start failed: {e}")
            raise
    
    def stop_websocket(self):
        """Stop WebSocket connection"""
        if self.ticker:
            self.ticker.close()
            logger.info("WebSocket stopped")
    
    def get_nifty_index_value(self) -> float:
        """Get current Nifty 50 index value"""
        try:
            # Nifty 50 instrument token
            nifty_token = "NSE:NIFTY 50"
            ltp = self.get_ltp([nifty_token])
            return ltp[nifty_token]['last_price']
        except Exception as e:
            logger.error(f"Failed to fetch Nifty value: {e}")
            raise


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
