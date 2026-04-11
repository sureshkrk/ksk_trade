"""
Historical Data Pipeline
Fetches and populates last 30 trading sessions data
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
import pytz
from typing import List, Dict
from loguru import logger
import sys

from config.settings import config
from utils.database import db
from utils.zerodha_client import zerodha_client

logger.remove()
logger.add(sys.stdout, level=config.logging.level)
logger.add(config.logging.file_path, rotation="1 day", retention="30 days")


class HistoricalDataPipeline:
    """Pipeline to fetch and populate historical trading data"""
    
    def __init__(self):
        self.db = db
        self.zerodha = zerodha_client
        self.ist = pytz.timezone('Asia/Kolkata')
        self.days_to_fetch = config.data.historical_days
    
    def get_trading_days(self, days: int = 30) -> List[datetime]:
        """
        Get list of trading days (excluding weekends and holidays)
        
        Args:
            days: Number of past days to check
            
        Returns:
            List of trading day dates
        """
        try:
            # Get holidays from database
            buffer = days + 30
            query = f"""
                SELECT trade_date 
                FROM trading_calendar 
                WHERE is_holiday = true 
                AND trade_date >= CURRENT_DATE - INTERVAL '{buffer} days'
            """
            holidays_df = self.db.read_sql(query)
            holidays = set(pd.to_datetime(holidays_df['trade_date']).dt.date) if not holidays_df.empty else set()
            
            # Generate date range
            end_date = datetime.now(self.ist).date()
            start_date = end_date - timedelta(days=days + 30)  # Buffer for weekends/holidays
            
            trading_days = []
            current_date = start_date
            
            while current_date <= end_date and len(trading_days) < days:
                # Skip weekends (Saturday=5, Sunday=6)
                if current_date.weekday() < 5 and current_date not in holidays:
                    trading_days.append(current_date)
                current_date += timedelta(days=1)
            
            logger.info(f"Identified {len(trading_days)} trading days")
            return sorted(trading_days)[-days:]  # Return last N trading days
            
        except Exception as e:
            logger.error(f"Failed to get trading days: {e}")
            raise
    
    def populate_instruments(self):
        """Populate instrument master table"""
        try:
            logger.info("Fetching instruments from Zerodha...")
            
            # Fetch instruments from all exchanges
            exchanges = ['NSE', 'NFO', 'BSE']
            all_instruments = []
            
            for exchange in exchanges:
                try:
                    instruments = self.zerodha.get_instruments(exchange)
                    instruments['exchange'] = exchange
                    all_instruments.append(instruments)
                    logger.info(f"Fetched {len(instruments)} instruments from {exchange}")
                except Exception as e:
                    logger.warning(f"Failed to fetch {exchange} instruments: {e}")
            
            if not all_instruments:
                raise Exception("No instruments fetched")
            
            # Combine all instruments
            df = pd.concat(all_instruments, ignore_index=True)
            
            # Prepare for database — map Zerodha field names to DB column names
            df_db = df[['instrument_token', 'exchange_token', 'tradingsymbol', 'name',
                       'last_price', 'expiry', 'strike', 'tick_size', 'lot_size',
                       'instrument_type', 'segment', 'exchange']].copy()

            # Rename to match actual DB column names
            df_db = df_db.rename(columns={
                'expiry': 'expiry_date',
                'strike': 'strike_price',
            })
            # 'symbol' is NOT NULL in DB — use tradingsymbol as its value
            df_db['symbol'] = df_db['tradingsymbol']

            # Convert expiry_date: empty strings → None, otherwise parse to date
            df_db['expiry_date'] = df_db['expiry_date'].apply(
                lambda x: None if (x == '' or pd.isna(x)) else (x if isinstance(x, str) else str(x))
            )

            df_db['is_active'] = True
            df_db['updated_at'] = datetime.now(self.ist)
            
            # Upsert to database
            self.db.upsert('instrument_master', df_db, ['instrument_token'])
            
            logger.info(f"✓ Populated {len(df_db)} instruments")
            
        except Exception as e:
            logger.error(f"Failed to populate instruments: {e}")
            raise
    
    def fetch_nifty_3m_candles(self, trading_days: List[datetime]):
        """
        Fetch 3-minute Nifty candles for historical days
        
        Args:
            trading_days: List of trading days to fetch
        """
        try:
            logger.info("Fetching Nifty 3-minute historical candles...")
            
            # Get Nifty 50 instrument token
            query = """
                SELECT instrument_token 
                FROM instrument_master 
                WHERE tradingsymbol = 'NIFTY 50' 
                AND exchange = 'NSE'
                LIMIT 1
            """
            result = self.db.execute_query(query)
            
            if not result:
                logger.error("Nifty 50 instrument not found")
                return
            
            nifty_token = result[0]['instrument_token']
            
            # Fetch data for each day
            all_candles = []
            
            for day in trading_days:
                try:
                    from_date = datetime.combine(day, datetime.min.time())
                    to_date = datetime.combine(day, datetime.max.time())
                    
                    # Fetch historical data
                    candles = self.zerodha.get_historical_data(
                        instrument_token=nifty_token,
                        from_date=from_date,
                        to_date=to_date,
                        interval="3minute"
                    )
                    
                    if not candles.empty:
                        all_candles.append(candles)
                        logger.info(f"✓ Fetched {len(candles)} candles for {day}")
                    
                except Exception as e:
                    logger.warning(f"Failed to fetch candles for {day}: {e}")
            
            if not all_candles:
                logger.warning("No historical candles fetched")
                return
            
            # Combine all candles
            df = pd.concat(all_candles, ignore_index=True)
            
            # Prepare database format
            df_db = pd.DataFrame({
                'candle_time': pd.to_datetime(df['date']),
                'open_price': df['open'],
                'high_price': df['high'],
                'low_price': df['low'],
                'close_price': df['close'],
                'volume': df['volume'],
            })
            
            # Add technical indicators (basic)
            df_db = self.add_technical_indicators(df_db)
            
            # Upsert to database
            self.db.upsert('nifty_3m_candle', df_db, ['candle_time'])
            
            logger.info(f"✓ Populated {len(df_db)} Nifty 3m candles")
            
        except Exception as e:
            logger.error(f"Failed to fetch Nifty candles: {e}")
            raise
    
    def add_technical_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Add technical indicators to OHLC data
        
        Args:
            df: DataFrame with OHLC data
            
        Returns:
            DataFrame with added technical indicators
        """
        try:
            import ta
            
            # Make a copy
            df = df.copy()
            
            # Moving Averages
            df['ma_8'] = df['close_price'].rolling(window=8).mean()
            df['ma_21'] = df['close_price'].rolling(window=21).mean()
            df['ema_5'] = df['close_price'].ewm(span=5, adjust=False).mean()
            df['ema_20'] = df['close_price'].ewm(span=20, adjust=False).mean()
            df['ema_50'] = df['close_price'].ewm(span=50, adjust=False).mean()
            
            # RSI
            df['rsi_14'] = ta.momentum.RSIIndicator(df['close_price'], window=14).rsi()
            
            # ADX
            adx = ta.trend.ADXIndicator(df['high_price'], df['low_price'], df['close_price'], window=14)
            df['adx_14'] = adx.adx()
            
            # ATR
            df['atr_14'] = ta.volatility.AverageTrueRange(
                df['high_price'], df['low_price'], df['close_price'], window=14
            ).average_true_range()
            
            # VWAP (approximation using close price and volume)
            df['vwap'] = (df['close_price'] * df['volume']).cumsum() / df['volume'].cumsum()
            
            # Returns and features
            df['close_return'] = df['close_price'].pct_change()
            df['candle_body'] = abs(df['close_price'] - df['open_price'])
            df['candle_wick'] = (df['high_price'] - df['low_price']) - df['candle_body']
            
            # Lag features
            df['lag_close_1'] = df['close_price'].shift(1)
            df['lag_close_2'] = df['close_price'].shift(2)
            df['lag_close_3'] = df['close_price'].shift(3)
            
            # Rolling volatility
            df['rolling_vol_5'] = df['close_return'].rolling(window=5).std()
            
            # Time features
            df['day_of_week'] = pd.to_datetime(df['candle_time']).dt.dayofweek + 1
            df['minutes_since_open'] = (
                pd.to_datetime(df['candle_time']).dt.hour * 60 + 
                pd.to_datetime(df['candle_time']).dt.minute - 
                (9 * 60 + 15)  # Market opens at 9:15
            )
            
            # Time blocks
            def get_time_block(row):
                hour = pd.to_datetime(row['candle_time']).hour
                minute = pd.to_datetime(row['candle_time']).minute
                time_val = hour * 60 + minute
                
                if time_val < 10 * 60:  # Before 10:00
                    return 'OPENING'
                elif time_val < 14 * 60:  # 10:00 to 14:00
                    return 'MID_DAY'
                else:  # After 14:00
                    return 'CLOSING'
            
            df['time_block'] = df.apply(get_time_block, axis=1)
            
            return df
            
        except Exception as e:
            logger.error(f"Failed to add technical indicators: {e}")
            return df
    
    def fetch_daywise_data(self, trading_days: List[datetime]):
        """Fetch daily OHLC data for Nifty"""
        try:
            logger.info("Fetching Nifty daily data...")
            
            # Get Nifty 50 instrument token
            query = """
                SELECT instrument_token 
                FROM instrument_master 
                WHERE tradingsymbol = 'NIFTY 50' 
                AND exchange = 'NSE'
                LIMIT 1
            """
            result = self.db.execute_query(query)
            
            if not result:
                logger.error("Nifty 50 instrument not found")
                return
            
            nifty_token = result[0]['instrument_token']
            
            # Fetch daily data
            from_date = min(trading_days)
            to_date = max(trading_days)
            
            daily_data = self.zerodha.get_historical_data(
                instrument_token=nifty_token,
                from_date=from_date,
                to_date=to_date,
                interval="day"
            )
            
            if daily_data.empty:
                logger.warning("No daily data fetched")
                return
            
            # Prepare database format
            df_db = pd.DataFrame({
                'candle_date': pd.to_datetime(daily_data['date']).dt.date,
                'open_price': daily_data['open'],
                'high_price': daily_data['high'],
                'low_price': daily_data['low'],
                'close_price': daily_data['close'],
                'volume': daily_data['volume'],
            })
            
            # Add technical indicators
            df_db = self.add_daily_indicators(df_db)

            # Replace NaN/inf with None so psycopg2 can handle bigint/numeric columns
            df_db = df_db.where(df_db.notna(), other=None)

            # Upsert to database
            self.db.upsert('nifty_daywise_data', df_db, ['candle_date'])
            
            logger.info(f"✓ Populated {len(df_db)} daily candles")
            
        except Exception as e:
            logger.error(f"Failed to fetch daily data: {e}")
            raise
    
    def add_daily_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """Add technical indicators for daily data"""
        try:
            import ta
            
            df = df.copy()
            
            # Moving Averages
            df['ma_8'] = df['close_price'].rolling(window=8).mean()
            df['ma_21'] = df['close_price'].rolling(window=21).mean()
            df['ema_5'] = df['close_price'].ewm(span=5, adjust=False).mean()
            df['ema_20'] = df['close_price'].ewm(span=20, adjust=False).mean()
            df['ema_50'] = df['close_price'].ewm(span=50, adjust=False).mean()
            
            # RSI
            df['rsi_14'] = ta.momentum.RSIIndicator(df['close_price'], window=14).rsi()
            
            # ADX
            adx = ta.trend.ADXIndicator(df['high_price'], df['low_price'], df['close_price'], window=14)
            df['adx_14'] = adx.adx()
            
            # ATR
            df['atr_14'] = ta.volatility.AverageTrueRange(
                df['high_price'], df['low_price'], df['close_price'], window=14
            ).average_true_range()
            
            # Returns and features
            df['daily_return'] = df['close_price'].pct_change()
            df['candle_body'] = abs(df['close_price'] - df['open_price'])
            df['candle_wick'] = (df['high_price'] - df['low_price']) - df['candle_body']
            
            # Gap features
            df['pre_open_gap'] = df['open_price'] - df['close_price'].shift(1)
            df['close_gap'] = df['close_price'] - df['open_price']
            
            # Lag features
            df['lag_close_1'] = df['close_price'].shift(1)
            df['lag_close_2'] = df['close_price'].shift(2)
            df['lag_close_3'] = df['close_price'].shift(3)
            
            # Day of week
            df['day_of_week'] = pd.to_datetime(df['candle_date']).dt.dayofweek + 1
            
            # Rolling volatility
            df['rolling_vol_5'] = df['daily_return'].rolling(window=5).std()
            df['rolling_vol_10'] = df['daily_return'].rolling(window=10).std()
            df['rolling_vol_20'] = df['daily_return'].rolling(window=20).std()
            
            # Price range
            df['price_range'] = df['high_price'] - df['low_price']
            df['atr_percent'] = (df['atr_14'] / df['close_price']) * 100
            
            # Volume moving averages — store as integer (bigint in DB)
            df['volume_ma_5'] = df['volume'].rolling(window=5).mean().fillna(0).round().astype('int64')
            df['volume_ma_20'] = df['volume'].rolling(window=20).mean().fillna(0).round().astype('int64')
            
            # Correlation
            df['rolling_corr_price_volume'] = df['close_price'].rolling(window=20).corr(df['volume'])
            
            return df
            
        except Exception as e:
            logger.error(f"Failed to add daily indicators: {e}")
            return df
    
    def run(self):
        """Run complete historical data pipeline"""
        try:
            logger.info("=" * 80)
            logger.info("STARTING HISTORICAL DATA PIPELINE")
            logger.info("=" * 80)
            
            # Step 1: Populate instruments
            logger.info("\n[1/4] Populating instruments...")
            self.populate_instruments()
            
            # Step 2: Get trading days
            logger.info(f"\n[2/4] Getting last {self.days_to_fetch} trading days...")
            trading_days = self.get_trading_days(self.days_to_fetch)
            logger.info(f"Date range: {trading_days[0]} to {trading_days[-1]}")
            
            # Step 3: Fetch 3-minute candles
            logger.info("\n[3/4] Fetching 3-minute Nifty candles...")
            self.fetch_nifty_3m_candles(trading_days)
            
            # Step 4: Fetch daily data
            logger.info("\n[4/4] Fetching daily Nifty data...")
            self.fetch_daywise_data(trading_days)
            
            logger.info("\n" + "=" * 80)
            logger.info("✓ HISTORICAL DATA PIPELINE COMPLETED SUCCESSFULLY")
            logger.info("=" * 80)
            
        except Exception as e:
            logger.error(f"Historical data pipeline failed: {e}")
            raise


if __name__ == "__main__":
    # Run historical data pipeline
    pipeline = HistoricalDataPipeline()
    pipeline.run()
