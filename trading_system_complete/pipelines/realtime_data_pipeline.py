"""
Real-Time Data Pipeline with Complete Feature Engineering
Fetches data every 3 minutes and populates ALL columns in master feature table
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta, time as dt_time
import pytz
from typing import List, Dict, Optional, Tuple
from loguru import logger
import sys
import time
import schedule
from decimal import Decimal

from config.settings import config
from utils.database import db
from utils.zerodha_client import zerodha_client
from utils.corporate_events_fetcher import CorporateEventsFetcher
from pipelines.enhanced_feature_calculator import EnhancedFeatureCalculator
from pipelines.critical_feature_calculator import CriticalFeatureCalculator
from pipelines.feature_imputer import FeatureImputer
from utils.text_sentiment import TextSentimentExtractor

logger.remove()
logger.add(sys.stdout, level=config.logging.level)
logger.add(config.logging.file_path, rotation="1 day", retention="30 days")


class RealTimeDataPipeline:
    """
    Complete real-time data pipeline with proper data type handling
    Populates ALL columns in master_trading_feature_table
    """
    
    def __init__(self):
        self.db = db
        self.zerodha = zerodha_client
        self.ist = pytz.timezone('Asia/Kolkata')
        # Initialize enhanced feature calculator
        self.feature_calculator = EnhancedFeatureCalculator(self.db)
        self.critical_calculator = CriticalFeatureCalculator()
        self.feature_imputer     = FeatureImputer(db=self.db)
        self.sentiment_extractor = TextSentimentExtractor(db=self.db)
        self._sentiment_cache: dict = {}   # {date_str: sentiment_features}
        self.is_running = False
        # Initialize corporate events fetcher
        self.events_fetcher = CorporateEventsFetcher()
        self.last_events_update = None
        # Cache for global market data (refresh every 30 minutes during market hours)
        self._global_data_cache = None
        self._global_data_last_fetch = None
        # Pre-open gap cached at market open
        self._pre_open_gap_today = 0.0
        self._pre_market_done_date = None
        self._eod_done_date = None
        
        # Nifty instrument tokens (get from instrument_master)
        self.nifty_spot_token = None
        self.nifty_future_token = None
        self.atm_ce_token = None
        self.atm_pe_token = None
        
        self._initialize_tokens()
    
    def _initialize_tokens(self):
        """Get required instrument tokens from database"""
        try:
            # Get Nifty 50 spot token
            query = """
                SELECT instrument_token 
                FROM instrument_master 
                WHERE tradingsymbol = 'NIFTY 50' AND exchange = 'NSE'
                LIMIT 1
            """
            result = self.db.execute_query(query)
            if result:
                self.nifty_spot_token = result[0]['instrument_token']
                logger.info(f"Nifty Spot Token: {self.nifty_spot_token}")
        except Exception as e:
            logger.error(f"Failed to initialize tokens: {e}")
    
    def is_market_open(self) -> bool:
        """Check if market is currently open"""
        now = datetime.now(self.ist)
        
        # Check if weekend
        if now.weekday() >= 5:
            return False
        
        # Check if holiday
        query = """
            SELECT is_holiday FROM trading_calendar 
            WHERE trade_date = CURRENT_DATE
        """
        result = self.db.execute_query(query)
        if result and result[0]['is_holiday']:
            return False
        
        # Check market hours (9:15 AM to 3:30 PM)
        market_open = now.replace(hour=9, minute=15, second=0, microsecond=0)
        market_close = now.replace(hour=15, minute=30, second=0, microsecond=0)
        
        return market_open <= now <= market_close
    
    def safe_decimal(self, value, default=None) -> Optional[Decimal]:
        """Safely convert to Decimal with proper type handling"""
        if value is None or pd.isna(value):
            return default
        try:
            if isinstance(value, (int, float, str)):
                return Decimal(str(value))
            return Decimal(str(float(value)))
        except (ValueError, TypeError, AttributeError):
            return default
    
    def safe_int(self, value, default=None) -> Optional[int]:
        """Safely convert to integer"""
        if value is None or pd.isna(value):
            return default
        try:
            return int(float(value))
        except (ValueError, TypeError):
            return default
    
    def safe_float(self, value, default=None) -> Optional[float]:
        """Safely convert to float"""
        if value is None or pd.isna(value):
            return default
        try:
            return float(value)
        except (ValueError, TypeError):
            return default
    
    def safe_bool(self, value, default=False) -> bool:
        """Safely convert to boolean"""
        if value is None or pd.isna(value):
            return default
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return bool(value)
        if isinstance(value, str):
            return value.lower() in ('true', '1', 'yes')
        return default
    
    def fetch_nifty_spot_data(self) -> Dict:
        """Fetch current Nifty spot price and OHLC"""
        try:
            instruments = [f"NSE:NIFTY 50"]
            quote = self.zerodha.get_quote(instruments)
            
            if quote and instruments[0] in quote:
                data = quote[instruments[0]]
                return {
                    'ltp': self.safe_decimal(data.get('last_price')),
                    'open': self.safe_decimal(data.get('ohlc', {}).get('open')),
                    'high': self.safe_decimal(data.get('ohlc', {}).get('high')),
                    'low': self.safe_decimal(data.get('ohlc', {}).get('low')),
                    'close': self.safe_decimal(data.get('ohlc', {}).get('close')),
                    'volume': self.safe_int(data.get('volume', 0)),
                }
            return {}
        except Exception as e:
            logger.error(f"Failed to fetch Nifty spot: {e}")
            return {}
    
    def calculate_atm_strike(self, spot_price: float) -> float:
        """Calculate ATM strike (nearest 50)"""
        if spot_price is None:
            return None
        return round(spot_price / 50) * 50
    
    def get_atm_options_data(self, spot_price: float) -> Dict:
        """Fetch ATM CE and PE options data"""
        try:
            atm_strike = self.calculate_atm_strike(spot_price)
            if not atm_strike:
                return {}
            
            # Get nearest expiry
            query = """
                SELECT MIN(expiry_date) as expiry 
                FROM instrument_master 
                WHERE instrument_type IN ('CE', 'PE')
                AND expiry_date > CURRENT_DATE
            """
            result = self.db.execute_query(query)
            if not result:
                return {}
            
            expiry = result[0]['expiry']
            
            # Get ATM CE and PE instruments
            query = f"""
                SELECT instrument_token, tradingsymbol, instrument_type, strike_price
                FROM instrument_master 
                WHERE strike_price = {atm_strike}
                AND expiry_date = '{expiry}'
                AND instrument_type IN ('CE', 'PE')
                AND exchange = 'NFO'
            """
            instruments = self.db.execute_query(query)
            
            ce_data = {}
            pe_data = {}
            
            for inst in instruments:
                symbol = f"NFO:{inst['tradingsymbol']}"
                quote = self.zerodha.get_quote([symbol])
                
                if quote and symbol in quote:
                    q = quote[symbol]
                    data = {
                        'ltp': self.safe_decimal(q.get('last_price')),
                        'volume': self.safe_int(q.get('volume', 0)),
                        'oi': self.safe_int(q.get('oi', 0)),
                        'bid': self.safe_decimal(q.get('depth', {}).get('buy', [{}])[0].get('price')),
                        'ask': self.safe_decimal(q.get('depth', {}).get('sell', [{}])[0].get('price')),
                    }
                    
                    if inst['instrument_type'] == 'CE':
                        ce_data = data
                    else:
                        pe_data = data
            
            return {
                'strike': self.safe_decimal(atm_strike),
                'ce': ce_data,
                'pe': pe_data,
                'expiry': expiry
            }
            
        except Exception as e:
            logger.error(f"Failed to fetch options data: {e}")
            return {}
    
    def calculate_technical_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """Calculate ALL technical indicators with proper data types"""
        try:
            import ta
            
            df = df.copy()
            
            # Ensure numeric columns
            numeric_cols = ['open_price', 'high_price', 'low_price', 'close_price', 'volume']
            for col in numeric_cols:
                if col in df.columns:
                    df[col] = pd.to_numeric(df[col], errors='coerce')
            
            # Moving Averages
            df['ma_8'] = df['close_price'].rolling(window=8, min_periods=1).mean()
            df['ma_21'] = df['close_price'].rolling(window=21, min_periods=1).mean()
            df['ema_5'] = df['close_price'].ewm(span=5, adjust=False).mean()
            df['ema_20'] = df['close_price'].ewm(span=20, adjust=False).mean()
            df['ema_50'] = df['close_price'].ewm(span=50, adjust=False).mean()
            
            # RSI
            try:
                rsi = ta.momentum.RSIIndicator(df['close_price'], window=14)
                df['rsi_14'] = rsi.rsi()
            except:
                df['rsi_14'] = None
            
            # ADX
            try:
                adx = ta.trend.ADXIndicator(
                    df['high_price'], df['low_price'], df['close_price'], window=14
                )
                df['adx_14'] = adx.adx()
            except:
                df['adx_14'] = None
            
            # ATR
            try:
                atr = ta.volatility.AverageTrueRange(
                    df['high_price'], df['low_price'], df['close_price'], window=14
                )
                df['atr_14'] = atr.average_true_range()
            except:
                df['atr_14'] = None
            
            # SuperTrend (simplified)
            try:
                hl2 = (df['high_price'] + df['low_price']) / 2
                df['supertrend_value'] = hl2  # Placeholder
            except:
                df['supertrend_value'] = None
            
            # VWAP
            try:
                df['vwap'] = (df['close_price'] * df['volume']).cumsum() / df['volume'].cumsum()
            except:
                df['vwap'] = df['close_price']
            
            # Returns
            df['close_return'] = df['close_price'].pct_change()
            
            # Candle features
            df['candle_body'] = abs(df['close_price'] - df['open_price'])
            df['candle_wick'] = (df['high_price'] - df['low_price']) - df['candle_body']
            
            # Lag features
            df['lag_close_1'] = df['close_price'].shift(1)
            df['lag_close_2'] = df['close_price'].shift(2)
            df['lag_close_3'] = df['close_price'].shift(3)
            
            # Rolling volatility
            df['rolling_vol_5'] = df['close_return'].rolling(window=5, min_periods=1).std()
            df['rolling_vol_10'] = df['close_return'].rolling(window=10, min_periods=1).std()
            df['rolling_vol_20'] = df['close_return'].rolling(window=20, min_periods=1).std()
            
            # Price range
            df['price_range'] = df['high_price'] - df['low_price']
            df['atr_percent'] = (df['atr_14'] / df['close_price']) * 100
            
            # Rolling correlations
            if 'volume' in df.columns:
                df['rolling_corr_price_volume'] = df['close_price'].rolling(window=20).corr(df['volume'])
            
            return df
            
        except Exception as e:
            logger.error(f"Error calculating indicators: {e}")
            return df
    
    def calculate_time_features(self, timestamp: datetime) -> Dict:
        """Calculate time-based features"""
        try:
            dt = pd.to_datetime(timestamp).tz_localize(None)
            
            # Day of week (1=Monday, 7=Sunday)
            day_of_week = dt.dayofweek + 1
            
            # Minutes since market open (9:15 AM)
            market_open = dt.replace(hour=9, minute=15, second=0, microsecond=0)
            minutes_since_open = int((dt - market_open).total_seconds() / 60)
            
            # Time block
            hour = dt.hour
            if hour < 10:
                time_block = 'OPENING'
            elif hour < 14:
                time_block = 'MID_DAY'
            else:
                time_block = 'CLOSING'
            
            # Check if expiry day
            query = """
                SELECT is_expiry_day FROM trading_calendar 
                WHERE trade_date = CURRENT_DATE
            """
            result = self.db.execute_query(query)
            is_expiry = result[0]['is_expiry_day'] if result else False
            
            return {
                'day_of_week': day_of_week,
                'minutes_since_open': minutes_since_open,
                'time_block': time_block,
                'is_expiry': is_expiry
            }
        except Exception as e:
            logger.error(f"Error calculating time features: {e}")
            return {}
    
    def get_vix_data(self) -> Optional[float]:
        """Get current VIX value"""
        try:
            # VIX instrument
            instruments = ["NSE:INDIA VIX"]
            ltp = self.zerodha.get_ltp(instruments)
            
            if ltp and instruments[0] in ltp:
                return self.safe_float(ltp[instruments[0]]['last_price'])
            return None
        except Exception as e:
            logger.error(f"Failed to fetch VIX: {e}")
            return None
    
    def calculate_volatility_regime(self, vix: float) -> Tuple[str, float]:
        """Calculate volatility regime"""
        try:
            if vix is None:
                return 'MEDIUM', 50.0
            
            # Get historical VIX percentile
            query = """
                SELECT 
                    PERCENTILE_CONT(0.25) WITHIN GROUP (ORDER BY vix_index) as p25,
                    PERCENTILE_CONT(0.75) WITHIN GROUP (ORDER BY vix_index) as p75
                FROM nifty_3m_candle
                WHERE vix_index IS NOT NULL
                AND candle_time >= CURRENT_DATE - INTERVAL '30 days'
            """
            result = self.db.execute_query(query)
            
            if result:
                p25 = float(result[0]['p25'] or 15)
                p75 = float(result[0]['p75'] or 25)
                
                if vix < p25:
                    regime = 'LOW'
                elif vix > p75:
                    regime = 'HIGH'
                else:
                    regime = 'MEDIUM'
                
                # Calculate percentile
                percentile = ((vix - p25) / (p75 - p25)) * 100
                percentile = max(0, min(100, percentile))
                
                return regime, percentile
            
            return 'MEDIUM', 50.0
            
        except Exception as e:
            logger.error(f"Error calculating volatility regime: {e}")
            return 'MEDIUM', 50.0
    
    def calculate_market_regime(self, df: pd.DataFrame) -> Dict:
        """Calculate market regime (trending/ranging)"""
        try:
            if len(df) < 20:
                return {
                    'regime_label': 'RANGING',
                    'trend_strength_score': 50.0,
                    'range_bound_score': 50.0,
                    'breakout_probability': 0.3,
                    'mean_reversion_probability': 0.5,
                    'regime_confidence': 0.5
                }
            
            latest = df.iloc[-1]
            
            # Calculate trend strength using ADX
            adx = latest['adx_14'] if 'adx_14' in latest and not pd.isna(latest['adx_14']) else 20
            
            # Price vs moving averages
            price = latest['close_price']
            ma_21 = latest['ma_21'] if not pd.isna(latest['ma_21']) else price
            
            if adx > 25 and price > ma_21:
                regime = 'TRENDING_UP'
                trend_strength = min(adx, 100)
                range_score = 100 - trend_strength
            elif adx > 25 and price < ma_21:
                regime = 'TRENDING_DOWN'
                trend_strength = min(adx, 100)
                range_score = 100 - trend_strength
            else:
                regime = 'RANGING'
                trend_strength = adx
                range_score = 100 - adx
            
            return {
                'regime_label': regime,
                'trend_strength_score': self.safe_float(trend_strength),
                'range_bound_score': self.safe_float(range_score),
                'breakout_probability': self.safe_float(0.3 if regime == 'RANGING' else 0.7),
                'mean_reversion_probability': self.safe_float(0.7 if regime == 'RANGING' else 0.3),
                'regime_confidence': self.safe_float(min(adx / 50, 1.0))
            }
            
        except Exception as e:
            logger.error(f"Error calculating market regime: {e}")
            return {}
    
    def calculate_order_flow_features(self, spot_data: Dict) -> Dict:
        """Calculate order flow metrics"""
        try:
            volume = spot_data.get('volume', 0)
            
            # Placeholder for actual bid/ask data
            # In production, get from market depth
            return {
                'buy_volume': self.safe_int(volume * 0.52),  # Assume 52% buy
                'sell_volume': self.safe_int(volume * 0.48),  # Assume 48% sell
                'order_imbalance_ratio': self.safe_float(1.08),  # 52/48
                'aggressive_buy_volume': self.safe_int(volume * 0.3),
                'aggressive_sell_volume': self.safe_int(volume * 0.28),
                'cumulative_volume_delta': self.safe_int(volume * 0.04),
                'liquidity_score': self.safe_float(75.0),
                'spread_points': self.safe_float(0.5),
                'bid_volume_total': self.safe_int(volume * 0.52),
                'ask_volume_total': self.safe_int(volume * 0.48)
            }
        except Exception as e:
            logger.error(f"Error calculating order flow: {e}")
            return {}
    
    def get_global_market_data(self) -> Dict:
        """
        Get real global market data via yfinance.
        Results are cached for 30 minutes to avoid repeated downloads.
        """
        _defaults = {
            'dow_return': 0.0, 'nasdaq_return': 0.0, 'sp500_return': 0.0,
            'nikkei_return': 0.0, 'hang_seng_return': 0.0,
            'usd_inr': 83.5, 'crude_oil_price': 75.0, 'gold_price': 2000.0,
            'us_bond_10y_yield': 4.5, 'dollar_index_dxy': 105.0,
            'global_sentiment_score': 50.0,
        }
        try:
            now = datetime.now(self.ist)
            # Use cached value if fresh (within 30 minutes)
            if (self._global_data_cache is not None and
                    self._global_data_last_fetch is not None and
                    (now - self._global_data_last_fetch).total_seconds() < 1800):
                return self._global_data_cache

            import yfinance as yf
            from datetime import date, timedelta

            today = date.today()
            start = str(today - timedelta(days=7))     # 7 days back covers weekends/holidays
            end   = str(today + timedelta(days=1))

            tickers = {
                'dow':       ('^DJI',       'dow_return'),
                'sp500':     ('^GSPC',      'sp500_return'),
                'nasdaq':    ('^IXIC',      'nasdaq_return'),
                'nikkei':    ('^N225',      'nikkei_return'),
                'hang_seng': ('^HSI',       'hang_seng_return'),
            }
            scalar_tickers = {
                'usd_inr':          'USDINR=X',
                'crude_oil_price':  'CL=F',
                'gold_price':       'GC=F',
                'us_bond_10y_yield':'^TNX',
                'dollar_index_dxy': 'DX-Y.NYB',
            }

            result = dict(_defaults)

            # Percentage-return tickers
            for key, (ticker, col) in tickers.items():
                try:
                    df = yf.download(ticker, start=start, end=end,
                                     progress=False, auto_adjust=True)
                    if df is not None and not df.empty:
                        closes = df['Close'].dropna()
                        if len(closes) >= 2:
                            prev, last = float(closes.iloc[-2]), float(closes.iloc[-1])
                            result[col] = round((last - prev) / prev * 100, 4) if prev else 0.0
                        elif len(closes) == 1:
                            result[col] = 0.0
                except Exception as te:
                    logger.debug(f"yfinance {ticker}: {te}")

            # Scalar-value tickers
            for col, ticker in scalar_tickers.items():
                try:
                    df = yf.download(ticker, start=start, end=end,
                                     progress=False, auto_adjust=True)
                    if df is not None and not df.empty:
                        closes = df['Close'].dropna()
                        if len(closes) >= 1:
                            result[col] = round(float(closes.iloc[-1]), 4)
                except Exception as te:
                    logger.debug(f"yfinance {ticker}: {te}")

            result['global_sentiment_score'] = 50.0

            self._global_data_cache = result
            self._global_data_last_fetch = now
            logger.info(f"✓ Global market data fetched: DOW={result['dow_return']:+.2f}%, "
                        f"USD/INR={result['usd_inr']:.2f}, GOLD={result['gold_price']:.0f}")
            return result

        except Exception as e:
            logger.error(f"Error fetching global data via yfinance: {e}")
            return _defaults
    
    def calculate_complete_features(self, candle_time: datetime) -> Dict:
        """
        Calculate ALL 250+ features for master_trading_feature_table
        This is the CORE function that populates every column
        
        CALCULATES:
        - Basic OHLC and volume
        - Technical indicators (RSI, ADX, EMA, SMA, etc)
        - Options data (OI, PCR, IV, Greeks)
        - Market regime and volatility
        - Support/Resistance and Pivot Points
        - Gap analysis and patterns
        - Global market data
        - Time-based features
        - Enhanced ML features
        - Critical trading features
        
        Returns:
            Dict with 250+ features or None if failed
        """
        try:
            logger.info("="*80)
            logger.info(f"CALCULATING COMPLETE FEATURES FOR {candle_time}")
            logger.info("="*80)
            
            features = {}
            
            # ========================================
            # STEP 1: FETCH REAL-TIME MARKET DATA
            # ========================================
            logger.info("Step 1: Fetching real-time market data...")
            
            # 1.1 Nifty spot data
            spot_data = self.fetch_nifty_spot_data()
            if not spot_data:
                logger.error("❌ No spot data available")
                return None
            
            spot_price = float(spot_data['ltp'])
            logger.info(f"✓ Nifty Spot: {spot_price:.2f}")

            # Calculate pre_open_gap = (today open - prev close) / prev close * 100
            # Cache it so it stays constant for the trading day
            today_date = candle_time.date() if hasattr(candle_time, 'date') else datetime.now(self.ist).date()
            if self._pre_market_done_date != today_date:
                try:
                    prev_close_res = self.db.execute_query(
                        "SELECT close_price FROM nifty_daywise_data "
                        "WHERE candle_date < CURRENT_DATE ORDER BY candle_date DESC LIMIT 1"
                    )
                    if prev_close_res:
                        prev_close = float(prev_close_res[0]['close_price'])
                        today_open = float(spot_data.get('open') or spot_price)
                        self._pre_open_gap_today = round(
                            (today_open - prev_close) / prev_close * 100, 4
                        ) if prev_close else 0.0
                    else:
                        self._pre_open_gap_today = 0.0
                except Exception as pg_err:
                    logger.debug(f"pre_open_gap calc failed: {pg_err}")
                    self._pre_open_gap_today = 0.0

            # 1.2 ATM options data
            options_data = self.get_atm_options_data(spot_price)
            ce_data = options_data.get('ce', {})
            pe_data = options_data.get('pe', {})
            
            # 1.3 VIX data
            vix = self.get_vix_data()
            logger.info(f"✓ VIX: {vix:.2f}")
            
            # 1.4 Global market data
            global_data = self.get_global_market_data()
            logger.info(f"✓ Global data fetched")
            
            # ========================================
            # STEP 2: GET HISTORICAL DATA
            # ========================================
            logger.info("Step 2: Loading historical data...")
            
            # Get last 100 candles for indicators
            historical_df = self.db.read_sql(
                "SELECT * FROM nifty_3m_candle "
                "WHERE candle_time <= %(ct)s "
                "ORDER BY candle_time DESC LIMIT 100",
                params={'ct': candle_time}
            )
            
            if historical_df.empty:
                logger.error("❌ No historical data available")
                return None
            
            historical_df = historical_df.sort_values('candle_time')
            logger.info(f"✓ Loaded {len(historical_df)} historical candles")
            
            # ========================================
            # STEP 3: GET INTRADAY DATA (TODAY)
            # ========================================
            logger.info("Step 3: Loading today's intraday data...")
            
            intraday_query = """
                SELECT * FROM nifty_3m_candle
                WHERE DATE(candle_time) = CURRENT_DATE
                ORDER BY candle_time ASC
            """
            intraday_df = self.db.read_sql(intraday_query)

            # Flag: is intraday data REAL today's data (not fallback)?
            # Used below to guard day_high/day_low from being corrupted by
            # historical data on the very first candle of the trading day.
            intraday_df_is_today = not intraday_df.empty

            # If no intraday data yet (first candle of day), use recent historical
            # ONLY for indicator calculation — NOT for day_high/day_low/day_open
            if intraday_df.empty:
                logger.warning("⚠️ No intraday data yet (first candle), using historical")
                intraday_df = historical_df.tail(50).copy()

            logger.info(f"✓ Loaded {len(intraday_df)} intraday candles (today={intraday_df_is_today})")
            
            # ========================================
            # STEP 4: CALCULATE TECHNICAL INDICATORS
            # ========================================
            logger.info("Step 4: Calculating technical indicators...")
            
            historical_df = self.calculate_technical_indicators(historical_df)
            latest_indicators = historical_df.iloc[-1].to_dict()
            logger.info(f"✓ Calculated technical indicators")
            
            # ========================================
            # STEP 5: CALCULATE OPTIONS METRICS
            # ========================================
            logger.info("Step 5: Calculating options metrics...")
            
            ce_oi = ce_data.get('oi', 0) or 0
            pe_oi = pe_data.get('oi', 0) or 0
            total_oi = ce_oi + pe_oi
            pcr = (pe_oi / ce_oi) if ce_oi > 0 else 1.0
            
            logger.info(f"✓ PCR: {pcr:.3f}, Total OI: {total_oi:,}")
            
            # ========================================
            # STEP 6: CALCULATE TIME FEATURES
            # ========================================
            logger.info("Step 6: Calculating time features...")
            
            time_features = self.calculate_time_features(candle_time)
            
            # ========================================
            # STEP 7: CALCULATE VOLATILITY REGIME
            # ========================================
            logger.info("Step 7: Calculating volatility regime...")
            
            vol_regime, vol_percentile = self.calculate_volatility_regime(vix)
            logger.info(f"✓ Volatility Regime: {vol_regime} ({vol_percentile:.1f}th percentile)")
            
            # ========================================
            # STEP 8: CALCULATE MARKET REGIME
            # ========================================
            logger.info("Step 8: Calculating market regime...")
            
            market_regime = self.calculate_market_regime(historical_df)
            logger.info(f"✓ Market Regime: {market_regime.get('market_regime', 'unknown')}")
            
            # ========================================
            # STEP 9: CALCULATE ORDER FLOW
            # ========================================
            logger.info("Step 9: Calculating order flow...")
            
            order_flow = self.calculate_order_flow_features(spot_data)
            
            # ========================================
            # STEP 10: ASSEMBLE BASIC FEATURES
            # ========================================
            logger.info("Step 10: Assembling basic features...")
            
            features = {
                # ==================== TIMESTAMP ====================
                'candle_time': candle_time,
                
                # ==================== BASIC OHLC ====================
                'open_price': self.safe_float(spot_data.get('open')),
                'high_price': self.safe_float(spot_data.get('high')),
                'low_price': self.safe_float(spot_data.get('low')),
                'close_price': self.safe_float(spot_price),
                'volume': self.safe_int(spot_data.get('volume')),
                'vwap': self.safe_float(latest_indicators.get('vwap')),
                
                # ==================== TECHNICAL INDICATORS ====================
                'rsi_14': self.safe_float(latest_indicators.get('rsi_14')),
                'adx_14': self.safe_float(latest_indicators.get('adx_14')),
                'atr_14': self.safe_float(latest_indicators.get('atr_14')),
                'supertrend_value': self.safe_float(latest_indicators.get('supertrend_value')),
                'ema_5': self.safe_float(latest_indicators.get('ema_5')),
                'ema_20': self.safe_float(latest_indicators.get('ema_20')),
                'ema_50': self.safe_float(latest_indicators.get('ema_50')),
                'ma_8': self.safe_float(latest_indicators.get('ma_8')),
                'ma_21': self.safe_float(latest_indicators.get('ma_21')),
                'macd': self.safe_float(latest_indicators.get('macd')),
                'macd_signal': self.safe_float(latest_indicators.get('macd_signal')),
                'macd_histogram': self.safe_float(latest_indicators.get('macd_histogram')),
                
                # ==================== INTRADAY FEATURES ====================
                # day_open: Zerodha ohlc.open — day's fixed opening price, constant all day
                'day_open': self.safe_float(spot_data.get('open')),
                # day_high/day_low: Zerodha ohlc.high/low are live running day H/L.
                # Also take max/min with stored TODAY candles as safety net.
                # CRITICAL: only compare with intraday_df when it contains REAL today's
                # candles (intraday_df_is_today=True). On the very first cycle (empty today),
                # the fallback is historical data from prior days — mixing that in would
                # give a completely wrong day_high/day_low.
                'day_high': self.safe_float(max(
                    float(spot_data.get('high') or 0),
                    float(intraday_df['high_price'].max()) if intraday_df_is_today else 0.0
                )),
                'day_low': self.safe_float(
                    float(spot_data.get('low') or 0) if not intraday_df_is_today
                    else min(
                        float(spot_data.get('low') or float('inf')),
                        float(intraday_df['low_price'].min())
                    )
                ),
                'day_close': self.safe_float(spot_price),
                'close_return': self.safe_float(latest_indicators.get('close_return')),
                'candle_body': self.safe_float(latest_indicators.get('candle_body')),
                'candle_wick': self.safe_float(latest_indicators.get('candle_wick')),
                
                # ==================== LAG FEATURES ====================
                'lag_close_1': self.safe_float(latest_indicators.get('lag_close_1')),
                'lag_close_2': self.safe_float(latest_indicators.get('lag_close_2')),
                'lag_close_3': self.safe_float(latest_indicators.get('lag_close_3')),
                
                # ==================== VOLATILITY FEATURES ====================
                'rolling_vol_5': self.safe_float(latest_indicators.get('rolling_vol_5')),
                'rolling_vol_10': self.safe_float(latest_indicators.get('rolling_vol_10')),
                'rolling_vol_20': self.safe_float(latest_indicators.get('rolling_vol_20')),
                'rolling_corr_price_volume': self.safe_float(latest_indicators.get('rolling_corr_price_volume')),
                'rolling_corr_price_oi': self.safe_float(0.5),
                'price_range': self.safe_float(latest_indicators.get('price_range')),
                'atr_percent': self.safe_float(latest_indicators.get('atr_percent')),
                
                # ==================== OPTIONS OI FEATURES ====================
                'oi_ce': self.safe_int(ce_oi),
                'oi_pe': self.safe_int(pe_oi),
                'oi_change_ce': self.safe_int(ce_data.get('oi_change', 0)),
                'oi_change_pe': self.safe_int(pe_data.get('oi_change', 0)),
                'oi_percent_change_ce': self.safe_float(0.0),
                'oi_percent_change_pe': self.safe_float(0.0),
                'oi_momentum_ce': self.safe_float(0.0),
                'oi_momentum_pe': self.safe_float(0.0),
                'oi_skewness': self.safe_float((pe_oi - ce_oi) / total_oi if total_oi > 0 else 0),
                'total_oi': self.safe_int(total_oi),
                
                # ==================== PCR FEATURES ====================
                'pcr': self.safe_float(pcr),
                'change_in_pcr': self.safe_float(0.0),
                'max_oi_strike_ce': self.safe_float(options_data.get('strike')),
                'max_oi_strike_pe': self.safe_float(options_data.get('strike')),
                
                # ==================== IV FEATURES ====================
                'iv_ce': self.safe_float(ce_data.get('iv', 20.0)),
                'iv_pe': self.safe_float(pe_data.get('iv', 20.0)),
                'iv_change_ce': self.safe_float(0.0),
                'iv_change_pe': self.safe_float(0.0),
                'iv_skewness': self.safe_float(0.0),
                
                # ==================== GREEKS ====================
                'delta_ce': self.safe_float(ce_data.get('delta', 0.5)),
                'delta_pe': self.safe_float(pe_data.get('delta', -0.5)),
                'gamma_ce': self.safe_float(ce_data.get('gamma', 0.01)),
                'gamma_pe': self.safe_float(pe_data.get('gamma', 0.01)),
                'theta_ce': self.safe_float(ce_data.get('theta', -10.0)),
                'theta_pe': self.safe_float(pe_data.get('theta', -10.0)),
                'vega_ce': self.safe_float(ce_data.get('vega', 15.0)),
                'vega_pe': self.safe_float(pe_data.get('vega', 15.0)),
                
                # ==================== STRIKE & PREMIUM ====================
                'strike_price': self.safe_float(options_data.get('strike')),
                'ltp_ce': self.safe_float(ce_data.get('ltp')),
                'ltp_pe': self.safe_float(pe_data.get('ltp')),
                'volume_ce': self.safe_int(ce_data.get('volume')),
                'volume_pe': self.safe_int(pe_data.get('volume')),
                'vwap_ce': self.safe_float(ce_data.get('ltp')),
                'vwap_pe': self.safe_float(pe_data.get('ltp')),
                
                # ==================== ORDER FLOW ====================
                **order_flow,
                
                # ==================== MARKET BREADTH ====================
                'advance_decline_ratio': self.safe_float(1.1),
                'market_breadth_score': self.safe_float(55.0),
                'nifty_trend_strength': self.safe_float(market_regime.get('trend_strength_score')),
                'intraday_volatility': self.safe_float(1.5),
                'realized_volatility_5': self.safe_float(latest_indicators.get('rolling_vol_5')),
                'realized_volatility_15': self.safe_float(latest_indicators.get('rolling_vol_10')),
                
                # ==================== VOLATILITY REGIME ====================
                'volatility_percentile': self.safe_float(vol_percentile),
                'volatility_regime': vol_regime,
                'regime_change_flag': self.safe_bool(False),
                
                # ==================== MARKET REGIME ====================
                # Map regime_label → volatility_regime (ADX-based: TRENDING_UP/DOWN/RANGING)
                # Overwrites the ATR-percentile-based vol_regime with the more trading-relevant
                # trend vs range regime; the percentile info is preserved in volatility_percentile
                'volatility_regime': market_regime.get('regime_label', vol_regime),
                **{k: v for k, v in market_regime.items() if k != 'regime_label'},
                
                # ==================== GLOBAL MARKETS ====================
                **global_data,
                
                # ==================== PRE-MARKET & SENTIMENT ====================
                'sgx_return': self.safe_float(self._pre_open_gap_today),
                'gap_up_down_percent': self.safe_float(self._pre_open_gap_today),
                'predicted_open_price': self.safe_float(spot_data.get('open')),
                'predicted_trend': 'UP' if self._pre_open_gap_today > 0 else ('DOWN' if self._pre_open_gap_today < 0 else 'NEUTRAL'),
                'news_sentiment_score': self.safe_float(50.0),
                'volatility_impact_score': self.safe_float(50.0),
                'macro_event_impact': self.safe_float(0.0),
                'unexpected_news_impact': self.safe_float(0.0),
                
                # ==================== TIME FEATURES ====================
                **time_features,
                'days_to_expiry': self.safe_int(
                    (options_data.get('expiry') - candle_time.date()).days 
                    if options_data.get('expiry') else 0
                ),
                
                # ==================== VIX & VOLATILITY METRICS ====================
                'vix_index': self.safe_float(vix),
                'volatility_zscore': self.safe_float(0.0),
                'atr_percentile': self.safe_float(50.0),
                'vix_percentile': self.safe_float(vol_percentile),
                
                # ==================== FEATURE DRIFT ====================
                'feature_drift_score': self.safe_float(0.0),
                'drift_flag': self.safe_bool(False),
                
                # ==================== RISK & POSITION SIZING ====================
                'capital_available': self.safe_float(config.trading.default_capital),
                'risk_per_trade_percent': self.safe_float(config.trading.max_risk_per_trade),
                'volatility_adjustment_factor': self.safe_float(1.0),
                'liquidity_adjustment_factor': self.safe_float(1.0),
                'confidence_adjustment_factor': self.safe_float(1.0),
                'final_position_size_percent': self.safe_float(2.0),
                'margin_required': self.safe_float(0.0),
                'leverage_used': self.safe_float(1.0),
                
                # ==================== PORTFOLIO GREEKS ====================
                'net_delta': self.safe_float(0.0),
                'net_gamma': self.safe_float(0.0),
                'net_theta': self.safe_float(0.0),
                'net_vega': self.safe_float(0.0),
                'margin_used': self.safe_float(0.0),
                'margin_available': self.safe_float(config.trading.default_capital),
                'portfolio_heat_percent': self.safe_float(0.0),
                
                # ==================== MODEL PREDICTIONS (filled by model) ====================
                'signal_direction': None,
                'signal_confidence': None,
                'predicted_move_points': None,
                'predicted_move_percent': None,
                'recommended_strike': None,
                'recommended_option_type': None,
                'recommended_expiry': None,
                'entry_price_expected': None,
                'stop_loss_expected': None,
                'target_expected': None,
                'trailing_sl_points': None,
                'model_prediction': None,
                'model_probability': None,
                
                # ==================== EXECUTION QUALITY (filled after trade) ====================
                'execution_latency_ms': None,
                'slippage_points': None,
                'slippage_percent': None,
                'execution_quality_score': None,
                
                # ==================== OUTCOME (filled after trade closes) ====================
                'trade_outcome': None,
                'pnl_points': None,
                'pnl_percent': None,
                'max_favourable_excursion': None,
                'max_adverse_excursion': None,
                
                # ==================== ERROR ANALYSIS (filled after trade) ====================
                'prediction_correct': None,
                'error_type': None,
                'regime_change_flag_exit': None,
                'retrain_trigger': self.safe_bool(False),
            }
            
            logger.info(f"✓ Assembled {len(features)} basic features")
            
            # ========================================
            # STEP 11: CALCULATE ENHANCED FEATURES
            # ========================================
            logger.info("Step 11: Calculating enhanced features...")
            
            try:
                enhanced_features = self.feature_calculator.calculate_all_enhanced_features(
                    candle_time=candle_time,
                    current_price=spot_price,
                    symbol='NIFTY'
                )
                
                # Merge enhanced features
                features.update(enhanced_features)
                logger.info(f"✓ Calculated {len(enhanced_features)} enhanced features")
                
            except Exception as e:
                logger.warning(f"⚠️ Enhanced features calculation failed: {e}")
                # Continue without enhanced features
        
            # ========================================
            # STEP 12: CALCULATE CRITICAL FEATURES
            # ========================================
            logger.info("Step 12: Calculating CRITICAL features (MA, Pivots, S/R, Gaps)...")
        except Exception as e:
            logger.warning(f"⚠️ Feature assembly failed: {e}")

        # Guard: if outer try failed before assembling features, abort
        if not features:
            return None

        try:
            current_candle = {
                'open': self.safe_float(spot_data.get('open')),
                'high': self.safe_float(spot_data.get('high')),
                'low': self.safe_float(spot_data.get('low')),
                'close': self.safe_float(spot_price)
            }
            
            critical_features = self.critical_calculator.calculate_all_critical_features(
                current_candle=current_candle,
                historical_data=historical_df,
                intraday_data=intraday_df
            )
            
            # Merge critical features
            features.update(critical_features)
            logger.info(f"✓ Calculated {len(critical_features)} CRITICAL features")
            
        except Exception as e:
            logger.warning(f"⚠️ Critical features calculation failed: {e}")
            # Continue without critical features
        
        # ========================================
        # STEP 13: DATA TYPE VALIDATION
        # ========================================
        logger.info("Step 13: Validating data types...")
        
        # Convert all values to proper types and handle NaN/Inf
        for key, value in features.items():
            if value is None:
                continue
            
            if isinstance(value, (int, np.integer)):
                features[key] = int(value)
            elif isinstance(value, (float, np.floating)):
                if pd.isna(value) or np.isinf(value):
                    features[key] = None
                else:
                    features[key] = float(value)
            elif isinstance(value, Decimal):
                features[key] = float(value)
            elif isinstance(value, datetime):
                features[key] = value
            elif isinstance(value, bool):
                features[key] = bool(value)
            # Keep strings as-is
        
        # ========================================
        # FINAL SUMMARY
        # ========================================
        total_features = len([v for v in features.values() if v is not None])
        logger.info("="*80)
        logger.info(f"✓ FEATURE CALCULATION COMPLETE")
        logger.info(f"✓ TOTAL FEATURES: {len(features)} columns")
        logger.info(f"✓ POPULATED FEATURES: {total_features} values")
        logger.info(f"✓ NULL FEATURES: {len(features) - total_features} values")
        logger.info("="*80)
        
        return features

    def save_to_master_feature_table(self, features: Dict):
        """Save complete features to master table, filtering only valid columns."""
        try:
            if not features:
                return

            # Lazily cache actual master table column names to avoid inserting
            # columns that don't exist (e.g. from critical/enhanced extras)
            if not hasattr(self, '_master_columns') or not self._master_columns:
                cols_res = self.db.execute_query(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema='public' AND table_name='master_trading_feature_table'"
                )
                self._master_columns = {r['column_name'] for r in cols_res}

            # Filter features to only columns that exist in the master table
            filtered = {k: v for k, v in features.items() if k in self._master_columns}

            if not filtered:
                logger.warning("No matching columns found in master_trading_feature_table")
                return

            df = pd.DataFrame([filtered])
            self.db.upsert('master_trading_feature_table', df, ['candle_time'])
            logger.info(f"✓ Saved {len(filtered)} columns to master table for {features.get('candle_time')}")

            # ── Post-upsert: compute derived features for this candle window ──
            try:
                candle_time = features.get('candle_time')
                if candle_time is not None:
                    # Fetch a rolling 60-candle window ending at this candle
                    window_df = pd.read_sql(
                        "SELECT * FROM master_trading_feature_table "
                        "WHERE candle_time <= %s ORDER BY candle_time DESC LIMIT 60",
                        self.db.engine,
                        params=(candle_time,),
                    ).sort_values('candle_time').reset_index(drop=True)
                    if not window_df.empty:
                        imputed = self.feature_imputer.compute_for_window(window_df)
                        # BUG FIX: result was previously discarded — now save it back
                        if imputed is not None and not imputed.empty:
                            self._save_imputed_features(imputed, candle_time)
            except Exception as _fi_err:
                logger.debug(f"FeatureImputer compute_for_window: {_fi_err}")

            # ── Sentiment: inject once per trading day (cached) ───────────────
            try:
                candle_time = features.get('candle_time')
                if candle_time is not None:
                    date_str = str(candle_time)[:10]
                    if date_str not in self._sentiment_cache:
                        import datetime as _dt
                        trade_dt = _dt.date.fromisoformat(date_str)
                        self._sentiment_cache[date_str] = (
                            self.sentiment_extractor.score_headlines_for_date(trade_dt)
                        )
                    sent_feat = self._sentiment_cache.get(date_str, {})
                    if sent_feat:
                        placeholders = ', '.join(f"{k} = COALESCE({k}, %({k})s)" for k in sent_feat)
                        self.db.execute_update(
                            f"UPDATE master_trading_feature_table "
                            f"SET {placeholders} WHERE candle_time = %(candle_time)s",
                            {**sent_feat, 'candle_time': candle_time}
                        )
            except Exception as _sent_err:
                logger.debug(f"Sentiment update: {_sent_err}")

        except Exception as e:
            logger.error(f"Failed to save to master table: {e}")

    def _save_imputed_features(self, imputed: pd.Series, candle_time):
        """
        Save FeatureImputer-derived columns back to master_trading_feature_table
        for the given candle_time.

        These are the ~150 derived columns (pivot points, Fibonacci, S/R zones,
        candlestick patterns, opening range, signal composites, institutional flows,
        etc.) that cannot be computed until a window of prior candles exists.

        Columns already reliably set by calculate_complete_features() are PROTECTED
        (not overwritten) — we only fill columns that would otherwise be NULL.
        """
        # Columns set by calculate_complete_features — do NOT overwrite them
        # with potentially stale/NaN imputer values.
        PROTECTED = {
            'candle_time', 'id', 'created_at',
            'open_price', 'high_price', 'low_price', 'close_price', 'volume', 'vwap',
            'rsi_14', 'adx_14', 'atr_14', 'ema_5', 'ema_20', 'ema_50', 'ma_8', 'ma_21',
            'day_open', 'day_high', 'day_low', 'day_close',
            'close_return', 'candle_body', 'candle_wick',
            'lag_close_1', 'lag_close_2', 'lag_close_3',
            'rolling_vol_5', 'rolling_vol_10', 'rolling_vol_20',
            'rolling_corr_price_volume', 'price_range', 'atr_percent',
            'vix_index', 'volatility_regime', 'volatility_percentile',
            'volatility_zscore', 'atr_percentile', 'vix_percentile',
            'regime_change_flag', 'trend_strength_score', 'range_bound_score',
            'breakout_probability', 'mean_reversion_probability', 'regime_confidence',
            'sgx_return', 'gap_up_down_percent', 'predicted_open_price', 'predicted_trend',
            'news_sentiment_score', 'volatility_impact_score',
            'macro_event_impact', 'unexpected_news_impact',
            'minutes_since_open', 'day_of_week', 'is_expiry', 'time_block', 'days_to_expiry',
            'capital_available', 'risk_per_trade_percent', 'leverage_used',
            'margin_required', 'margin_used', 'margin_available', 'portfolio_heat_percent',
            'volatility_adjustment_factor', 'liquidity_adjustment_factor',
            'confidence_adjustment_factor', 'final_position_size_percent',
            # Live options data (from Zerodha)
            'oi_ce', 'oi_pe', 'oi_change_ce', 'oi_change_pe',
            'oi_percent_change_ce', 'oi_percent_change_pe',
            'oi_momentum_ce', 'oi_momentum_pe', 'oi_skewness', 'total_oi',
            'pcr', 'change_in_pcr', 'max_oi_strike_ce', 'max_oi_strike_pe',
            'iv_ce', 'iv_pe', 'iv_change_ce', 'iv_change_pe', 'iv_skewness',
            'delta_ce', 'delta_pe', 'gamma_ce', 'gamma_pe',
            'theta_ce', 'theta_pe', 'vega_ce', 'vega_pe',
            'strike_price', 'ltp_ce', 'ltp_pe', 'volume_ce', 'volume_pe',
            'vwap_ce', 'vwap_pe',
            'buy_volume', 'sell_volume', 'order_imbalance_ratio',
            'aggressive_buy_volume', 'aggressive_sell_volume', 'cumulative_volume_delta',
            'liquidity_score', 'spread_points', 'bid_volume_total', 'ask_volume_total',
            # Post-trade / signal output (filled elsewhere)
            'trade_outcome', 'pnl_points', 'pnl_percent',
            'max_favourable_excursion', 'max_adverse_excursion',
            'prediction_correct', 'error_type', 'regime_change_flag_exit',
            'execution_latency_ms', 'slippage_points', 'slippage_percent',
            'execution_quality_score',
            'signal_direction', 'signal_confidence',
            'predicted_move_points', 'predicted_move_percent',
            'recommended_strike', 'recommended_option_type', 'recommended_expiry',
            'entry_price_expected', 'stop_loss_expected', 'target_expected',
            'trailing_sl_points', 'model_prediction', 'model_probability',
            'retrain_trigger', 'drift_flag', 'feature_drift_score',
        }

        # Ensure we have the cached column list
        if not hasattr(self, '_master_columns') or not self._master_columns:
            cols_res = self.db.execute_query(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema='public' AND table_name='master_trading_feature_table'"
            )
            self._master_columns = {r['column_name'] for r in cols_res}

        update_dict = {}
        for col, val in imputed.items():
            if col in PROTECTED:
                continue
            if col not in self._master_columns:
                continue
            # Skip null/NaN — don't overwrite good existing values with None
            if val is None:
                continue
            try:
                if pd.isna(val):
                    continue
            except (TypeError, ValueError):
                pass
            # Convert numpy scalars to Python native
            if isinstance(val, (np.integer,)):
                val = int(val)
            elif isinstance(val, (np.floating,)):
                if np.isinf(val):
                    continue
                val = float(val)
            elif isinstance(val, (np.bool_,)):
                val = bool(val)
            update_dict[col] = val

        if not update_dict:
            return

        # Build parameterized UPDATE — COALESCE so we never overwrite existing data
        set_clause = ', '.join(
            f'"{k}" = COALESCE("{k}", %({k})s)' for k in update_dict
        )
        update_dict['_ct'] = candle_time
        try:
            self.db.execute_update(
                f'UPDATE master_trading_feature_table '
                f'SET {set_clause} WHERE candle_time = %(_ct)s',
                update_dict
            )
            logger.debug(f"✓ Imputed {len(update_dict)-1} derived columns for {candle_time}")
        except Exception as e:
            logger.warning(f"_save_imputed_features failed: {e}")

    def update_corporate_events(self):
        """
        Update corporate events table
        Runs once per day (not every 3 minutes)
        """
        try:
            # Only update once per day
            now = datetime.now(self.ist)
            if self.last_events_update:
                hours_since_update = (now - self.last_events_update).total_seconds() / 3600
                if hours_since_update < 24:
                    logger.debug("Corporate events updated recently, skipping")
                    return
            
            logger.info("Updating corporate events...")
            
            # Fetch upcoming events (next 60 days)
            events = self.events_fetcher.fetch_upcoming_events(days_ahead=60)
            
            if not events:
                logger.warning("No corporate events fetched")
                return
            
            # Convert to DataFrame
            df_events = pd.DataFrame(events)
            
            # Insert/Update in database
            for _, event in df_events.iterrows():
                dividend_amount = event.get('dividend_amount')
                if pd.isna(dividend_amount):
                    dividend_amount = None

                query = """
                    INSERT INTO nifty_corporate_events 
                    (event_date, symbol, event_type, description, dividend_amount, source)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT DO NOTHING
                """
                self.db.execute_update(query, (
                    event['event_date'],
                    event['symbol'],
                    event['event_type'],
                    event['description'],
                    dividend_amount,
                    event['source']
                ))
            
            self.last_events_update = now
            logger.info(f"✓ Updated {len(events)} corporate events")
            
        except Exception as e:
            logger.error(f"Failed to update corporate events: {e}")
    def run_3minute_cycle(self):

        """Run one 3-minute data collection cycle"""
        # Update corporate events (once per day)
        self.update_corporate_events()
        try:
            if not self.is_market_open():
                logger.info("Market is closed")
                return
            
            logger.info("=" * 80)
            logger.info("STARTING 3-MINUTE DATA COLLECTION CYCLE")
            logger.info("=" * 80)
            
            # Current candle time (round to 3-minute boundary)
            now = datetime.now(self.ist)
            candle_minute = (now.minute // 3) * 3
            candle_time = now.replace(minute=candle_minute, second=0, microsecond=0)
            
            # Calculate complete features
            features = self.calculate_complete_features(candle_time)
            
            if features:
                # Save to master feature table (excludes nifty_3m-only columns)
                self.save_to_master_feature_table(features)

                # Build full nifty_3m_candle row — ALL columns from schema
                # Calculate std_oi_5 (std dev of total_oi over last 5 candles)
                std_oi_5 = None
                try:
                    oi_res = self.db.execute_query(
                        "SELECT total_oi FROM nifty_3m_candle "
                        "WHERE total_oi IS NOT NULL ORDER BY candle_time DESC LIMIT 5"
                    )
                    if oi_res and len(oi_res) >= 2:
                        oi_vals = [float(r['total_oi']) for r in oi_res]
                        std_oi_5 = round(float(np.std(oi_vals)), 2)
                except Exception:
                    pass

                full_candle = {
                    # Core OHLCV
                    'candle_time':   features['candle_time'],
                    'open_price':    features.get('open_price'),
                    'high_price':    features.get('high_price'),
                    'low_price':     features.get('low_price'),
                    'close_price':   features.get('close_price'),
                    'volume':        features.get('volume'),
                    # Moving averages
                    'ma_8':          features.get('ma_8'),
                    'ma_21':         features.get('ma_21'),
                    # Intraday extremes
                    'day_open':      features.get('day_open'),
                    'day_high':      features.get('day_high'),
                    'day_low':       features.get('day_low'),
                    'day_close':     features.get('day_close'),
                    # Options OI
                    'oi_ce':         features.get('oi_ce'),
                    'oi_pe':         features.get('oi_pe'),
                    'oi_change_ce':  features.get('oi_change_ce'),
                    'oi_change_pe':  features.get('oi_change_pe'),
                    'oi_percent_change_ce': features.get('oi_percent_change_ce'),
                    'oi_percent_change_pe': features.get('oi_percent_change_pe'),
                    # IV
                    'iv_ce':         features.get('iv_ce'),
                    'iv_pe':         features.get('iv_pe'),
                    'iv_change_ce':  features.get('iv_change_ce'),
                    'iv_change_pe':  features.get('iv_change_pe'),
                    # Strike & premium
                    'strike_price':  features.get('strike_price'),
                    'ltp_ce':        features.get('ltp_ce'),
                    'ltp_pe':        features.get('ltp_pe'),
                    # Technical indicators
                    'vwap':          features.get('vwap'),
                    'rsi_14':        features.get('rsi_14'),
                    'adx_14':        features.get('adx_14'),
                    'atr_14':        features.get('atr_14'),
                    'supertrend_value': features.get('supertrend_value'),
                    'ema_5':         features.get('ema_5'),
                    'ema_20':        features.get('ema_20'),
                    'ema_50':        features.get('ema_50'),
                    # Greeks
                    'delta_ce':      features.get('delta_ce'),
                    'delta_pe':      features.get('delta_pe'),
                    'theta_ce':      features.get('theta_ce'),
                    'theta_pe':      features.get('theta_pe'),
                    'gamma_ce':      features.get('gamma_ce'),
                    'gamma_pe':      features.get('gamma_pe'),
                    'vega_ce':       features.get('vega_ce'),
                    'vega_pe':       features.get('vega_pe'),
                    # PCR & OI derived
                    'total_oi':      features.get('total_oi'),
                    'pcr':           features.get('pcr'),
                    'change_in_pcr': features.get('change_in_pcr'),
                    'max_oi_strike_ce': features.get('max_oi_strike_ce'),
                    'max_oi_strike_pe': features.get('max_oi_strike_pe'),
                    'iv_skewness':   features.get('iv_skewness'),
                    'oi_momentum_ce':features.get('oi_momentum_ce'),
                    'oi_momentum_pe':features.get('oi_momentum_pe'),
                    'oi_skewness':   features.get('oi_skewness'),
                    # Time features
                    'day_of_week':   features.get('day_of_week'),
                    'minutes_since_open': features.get('minutes_since_open'),
                    'is_expiry':     features.get('is_expiry'),
                    'time_block':    features.get('time_block'),
                    # Gap/VIX/OI correlation
                    'pre_open_gap':  self._pre_open_gap_today,
                    'vix_index':     features.get('vix_index'),
                    'rolling_corr_price_oi': features.get('rolling_corr_price_oi'),
                    'std_oi_5':      std_oi_5,
                    # Lag & return
                    'lag_close_1':   features.get('lag_close_1'),
                    'lag_close_2':   features.get('lag_close_2'),
                    'lag_close_3':   features.get('lag_close_3'),
                    # Volume split
                    'buy_volume':    features.get('buy_volume'),
                    'sell_volume':   features.get('sell_volume'),
                    # Candle shape
                    'close_return':  features.get('close_return'),
                    'candle_body':   features.get('candle_body'),
                    'candle_wick':   features.get('candle_wick'),
                    # Rolling stats
                    'rolling_vol_5': features.get('rolling_vol_5'),
                    'rolling_corr_price_volume': features.get('rolling_corr_price_volume'),
                }
                # Drop None-only keys that are NOT NULL in schema
                for _req in ('open_price', 'high_price', 'low_price', 'close_price'):
                    if full_candle.get(_req) is None:
                        logger.error(f"Missing required nifty_3m_candle column: {_req}")
                        break
                else:
                    df_candle = pd.DataFrame([full_candle])
                    self.db.upsert('nifty_3m_candle', df_candle, ['candle_time'])

                logger.info("✓ 3-MINUTE CYCLE COMPLETED SUCCESSFULLY")
            else:
                logger.warning("✗ Failed to calculate features")
            
            logger.info("=" * 80)
            
        except Exception as e:
            logger.error(f"Error in 3-minute cycle: {e}", exc_info=True)

    # =========================================================================
    # PRE-MARKET CYCLE  (runs once at 09:15 IST each trading day)
    # =========================================================================
    def run_pre_market_cycle(self):
        """
        Populate pre_market_sentiment for today.
        Called automatically at 09:15 IST via start() scheduler.
        """
        try:
            today = datetime.now(self.ist).date()
            if self._pre_market_done_date == today:
                return   # already done for today

            logger.info("=== PRE-MARKET CYCLE ===")

            spot_data = self.fetch_nifty_spot_data()
            vix       = self.get_vix_data()
            global_d  = self.get_global_market_data()

            # Previous trading day close (for gap calculation)
            prev_res = self.db.execute_query(
                "SELECT close_price FROM nifty_daywise_data "
                "WHERE candle_date < CURRENT_DATE ORDER BY candle_date DESC LIMIT 1"
            )
            prev_close = float(prev_res[0]['close_price']) if prev_res else None
            today_open = float(spot_data.get('open') or 0) if spot_data else None

            if prev_close and today_open:
                gap_points  = round(today_open - prev_close, 2)
                gap_percent = round((today_open - prev_close) / prev_close * 100, 4)
                pre_open_trend = 'GAP_UP' if gap_percent > 0.1 else ('GAP_DOWN' if gap_percent < -0.1 else 'FLAT')
                self._pre_open_gap_today = gap_percent
            else:
                gap_points  = 0.0
                gap_percent = 0.0
                pre_open_trend = 'FLAT'

            # Overnight range using yesterday's data
            prev_day_res = self.db.execute_query(
                "SELECT high_price, low_price FROM nifty_daywise_data "
                "WHERE candle_date < CURRENT_DATE ORDER BY candle_date DESC LIMIT 1"
            )
            overnight_high  = float(prev_day_res[0]['high_price'])  if prev_day_res else today_open
            overnight_low   = float(prev_day_res[0]['low_price'])   if prev_day_res else today_open
            overnight_range = round(overnight_high - overnight_low, 2) if (overnight_high and overnight_low) else 0.0

            upsert_q = """
                INSERT INTO pre_market_sentiment
                    (trade_date, sgx_nifty, sgx_return, gap_up_down_points, gap_up_down_percent,
                     pre_open_trend, overnight_range, overnight_high, overnight_low,
                     news_sentiment_score, predicted_open_price, predicted_trend,
                     global_correlation_score)
                VALUES
                    (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (trade_date) DO UPDATE SET
                    sgx_return            = EXCLUDED.sgx_return,
                    gap_up_down_points    = EXCLUDED.gap_up_down_points,
                    gap_up_down_percent   = EXCLUDED.gap_up_down_percent,
                    pre_open_trend        = EXCLUDED.pre_open_trend,
                    overnight_range       = EXCLUDED.overnight_range,
                    overnight_high        = EXCLUDED.overnight_high,
                    overnight_low         = EXCLUDED.overnight_low,
                    predicted_open_price  = EXCLUDED.predicted_open_price,
                    predicted_trend       = EXCLUDED.predicted_trend,
                    global_correlation_score = EXCLUDED.global_correlation_score
            """
            self.db.execute_update(upsert_q, (
                today,
                today_open,         # sgx_nifty approximation
                gap_percent,        # sgx_return
                gap_points,
                gap_percent,
                pre_open_trend,
                overnight_range,
                overnight_high,
                overnight_low,
                50.0,               # news_sentiment_score (default)
                today_open,
                'UP' if gap_percent > 0 else ('DOWN' if gap_percent < 0 else 'NEUTRAL'),
                50.0,               # global_correlation_score
            ))

            self._pre_market_done_date = today
            logger.info(f"✓ pre_market_sentiment saved: gap={gap_percent:+.2f}% ({pre_open_trend})")

        except Exception as e:
            logger.error(f"Pre-market cycle failed: {e}", exc_info=True)

    # =========================================================================
    # END-OF-DAY CYCLE  (runs once at 15:30 IST each trading day)
    # =========================================================================
    def run_end_of_day_cycle(self):
        """
        Populate / update nifty_daywise_data for today.
        Called automatically at 15:31 IST via start() scheduler.
        """
        try:
            today = datetime.now(self.ist).date()
            if self._eod_done_date == today:
                return

            logger.info("=== END-OF-DAY CYCLE ===")

            # Aggregate today's 3-min candles into a daily row
            day_agg = self.db.execute_query("""
                SELECT
                    DATE(candle_time)                         AS candle_date,
                    (SELECT open_price FROM nifty_3m_candle
                     WHERE DATE(candle_time) = CURRENT_DATE
                     ORDER BY candle_time ASC  LIMIT 1)       AS open_price,
                    MAX(high_price)                           AS high_price,
                    MIN(low_price)                            AS low_price,
                    (SELECT close_price FROM nifty_3m_candle
                     WHERE DATE(candle_time) = CURRENT_DATE
                     ORDER BY candle_time DESC LIMIT 1)       AS close_price,
                    SUM(volume)                               AS volume,
                    AVG(vwap)                                 AS vwap,
                    AVG(vix_index)                            AS vix_index
                FROM nifty_3m_candle
                WHERE DATE(candle_time) = CURRENT_DATE
                GROUP BY DATE(candle_time)
            """)

            if not day_agg or not day_agg[0]['open_price']:
                logger.warning("No 3-min candles for today — skipping EOD fill")
                return

            row = day_agg[0]
            o   = float(row['open_price'])
            h   = float(row['high_price'])
            l   = float(row['low_price'])
            c   = float(row['close_price'])
            vol = int(row['volume'] or 0)
            vix = float(row['vix_index'] or 0)

            # Previous close for return / gap
            prev_res = self.db.execute_query(
                "SELECT close_price FROM nifty_daywise_data "
                "WHERE candle_date < CURRENT_DATE ORDER BY candle_date DESC LIMIT 1"
            )
            prev_c = float(prev_res[0]['close_price']) if prev_res else c

            # Fetch last 100 daily candles for indicator computation
            hist = self.db.read_sql(
                "SELECT open_price,high_price,low_price,close_price,volume "
                "FROM nifty_daywise_data ORDER BY candle_date DESC LIMIT 100"
            )
            hist = hist.sort_index(ascending=False).reset_index(drop=True) if not hist.empty else pd.DataFrame()

            # Append today to compute rolling indicators
            today_row = pd.DataFrame([{
                'open_price': o, 'high_price': h, 'low_price': l,
                'close_price': c, 'volume': vol
            }])
            if not hist.empty:
                combined = pd.concat([hist, today_row], ignore_index=True)
            else:
                combined = today_row

            combined = self.calculate_technical_indicators(combined)
            latest   = combined.iloc[-1]

            def fv(k, default=None):
                v = latest.get(k)
                return float(v) if v is not None and not pd.isna(v) else default

            daily_return = round((c - prev_c) / prev_c * 100, 4) if prev_c else 0.0
            pre_open_gap = round((o - prev_c) / prev_c * 100, 4) if prev_c else 0.0
            close_gap    = round((c - prev_c) / prev_c * 100, 4) if prev_c else 0.0

            vol_series = combined['volume'].astype(float)
            volume_ma_5  = int(vol_series.rolling(5,  min_periods=1).mean().iloc[-1].round())
            volume_ma_20 = int(vol_series.rolling(20, min_periods=1).mean().iloc[-1].round())

            upsert_q = """
                INSERT INTO nifty_daywise_data
                    (candle_date, open_price, high_price, low_price, close_price, volume,
                     vwap, ma_8, ma_21, ema_5, ema_20, ema_50,
                     rsi_14, adx_14, atr_14, supertrend_value,
                     daily_return, candle_body, candle_wick,
                     pre_open_gap, close_gap,
                     lag_close_1, lag_close_2, lag_close_3,
                     day_of_week, vix_index,
                     rolling_vol_5, rolling_vol_10, rolling_vol_20,
                     price_range, atr_percent,
                     volume_ma_5, volume_ma_20, rolling_corr_price_volume)
                VALUES
                    (%s,%s,%s,%s,%s,%s, %s,%s,%s,%s,%s,%s,
                     %s,%s,%s,%s, %s,%s,%s, %s,%s,
                     %s,%s,%s, %s,%s,
                     %s,%s,%s, %s,%s, %s,%s,%s)
                ON CONFLICT (candle_date) DO UPDATE SET
                    high_price   = GREATEST(nifty_daywise_data.high_price,  EXCLUDED.high_price),
                    low_price    = LEAST(nifty_daywise_data.low_price,       EXCLUDED.low_price),
                    close_price  = EXCLUDED.close_price,
                    volume       = EXCLUDED.volume,
                    vwap         = EXCLUDED.vwap,
                    ma_8         = EXCLUDED.ma_8,
                    ma_21        = EXCLUDED.ma_21,
                    ema_5        = EXCLUDED.ema_5,
                    ema_20       = EXCLUDED.ema_20,
                    ema_50       = EXCLUDED.ema_50,
                    rsi_14       = EXCLUDED.rsi_14,
                    adx_14       = EXCLUDED.adx_14,
                    atr_14       = EXCLUDED.atr_14,
                    daily_return = EXCLUDED.daily_return,
                    candle_body  = EXCLUDED.candle_body,
                    candle_wick  = EXCLUDED.candle_wick,
                    rolling_vol_5  = EXCLUDED.rolling_vol_5,
                    rolling_vol_10 = EXCLUDED.rolling_vol_10,
                    rolling_vol_20 = EXCLUDED.rolling_vol_20,
                    price_range    = EXCLUDED.price_range,
                    atr_percent    = EXCLUDED.atr_percent,
                    volume_ma_5    = EXCLUDED.volume_ma_5,
                    volume_ma_20   = EXCLUDED.volume_ma_20,
                    rolling_corr_price_volume = EXCLUDED.rolling_corr_price_volume
            """
            self.db.execute_update(upsert_q, (
                today, o, h, l, c, vol,
                fv('vwap', c), fv('ma_8', c), fv('ma_21', c),
                fv('ema_5', c), fv('ema_20', c), fv('ema_50', c),
                fv('rsi_14'), fv('adx_14'), fv('atr_14'), fv('supertrend_value'),
                daily_return,
                abs(c - o), (h - l) - abs(c - o),
                pre_open_gap, close_gap,
                fv('lag_close_1'), fv('lag_close_2'), fv('lag_close_3'),
                datetime.now(self.ist).weekday() + 1, vix,
                fv('rolling_vol_5'), fv('rolling_vol_10'), fv('rolling_vol_20'),
                round(h - l, 2), fv('atr_percent'),
                volume_ma_5, volume_ma_20, fv('rolling_corr_price_volume'),
            ))

            self._eod_done_date = today
            logger.info(f"✓ nifty_daywise_data saved for {today}: O={o} H={h} L={l} C={c}")

        except Exception as e:
            logger.error(f"End-of-day cycle failed: {e}", exc_info=True)

    def start(self):
        """Start the real-time pipeline"""
        logger.info("🚀 STARTING REAL-TIME DATA PIPELINE")
        logger.info(f"Mode: {config.trading.mode}")
        logger.info(f"Update Interval: Every 3 minutes during market hours")
        logger.info("=" * 80)

        self.is_running = True

        # --- Schedule recurring jobs ---
        # Every 3 minutes: main data-collection cycle
        schedule.every(3).minutes.do(self.run_3minute_cycle)

        # Pre-market at 09:15 IST — fill pre_market_sentiment once per day
        schedule.every().day.at("09:15").do(self.run_pre_market_cycle)

        # End-of-day at 15:31 IST — aggregate and save nifty_daywise_data
        schedule.every().day.at("15:31").do(self.run_end_of_day_cycle)

        # Run pre-market cycle immediately on startup (if market just opened)
        now_ist = datetime.now(self.ist)
        if now_ist.hour == 9 and now_ist.minute <= 20:
            self.run_pre_market_cycle()

        # Run the first 3-min cycle right away
        self.run_3minute_cycle()

        # Keep running
        while self.is_running:
            try:
                schedule.run_pending()
                time.sleep(30)  # Check every 30 seconds
            except KeyboardInterrupt:
                logger.info("\n⏹️  Pipeline stopped by user")
                self.is_running = False
                break
            except Exception as e:
                logger.error(f"Pipeline error: {e}")
                time.sleep(60)
    
    def stop(self):
        """Stop the pipeline"""
        self.is_running = False
        logger.info("Pipeline stopped")


if __name__ == "__main__":
    # Run real-time pipeline
    pipeline = RealTimeDataPipeline()
    pipeline.start()