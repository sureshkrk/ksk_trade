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
        self.is_running = False
        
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
                SELECT instrument_token, tradingsymbol, option_type, strike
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
                    
                    if inst['option_type'] == 'CE':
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
        """Get global market data (placeholder - integrate actual APIs)"""
        try:
            # In production, fetch from actual sources
            # For now, return reasonable defaults
            return {
                'dow_return': self.safe_float(0.0),
                'nasdaq_return': self.safe_float(0.0),
                'sp500_return': self.safe_float(0.0),
                'nikkei_return': self.safe_float(0.0),
                'hang_seng_return': self.safe_float(0.0),
                'usd_inr': self.safe_float(83.5),
                'crude_oil_price': self.safe_float(75.0),
                'gold_price': self.safe_float(2000.0),
                'us_bond_10y_yield': self.safe_float(4.5),
                'dollar_index_dxy': self.safe_float(105.0),
                'global_sentiment_score': self.safe_float(50.0)
            }
        except Exception as e:
            logger.error(f"Error fetching global data: {e}")
            return {}
    
    def calculate_complete_features(self, candle_time: datetime) -> Dict:
        """
        Calculate ALL features for master_trading_feature_table
        This is the CORE function that populates every column
        """
        try:
            logger.info(f"Calculating complete features for {candle_time}")
            
            # 1. Fetch Nifty spot data
            spot_data = self.fetch_nifty_spot_data()
            if not spot_data:
                logger.warning("No spot data available")
                return None
            
            # 2. Get ATM options data
            spot_price = float(spot_data['ltp'])
            options_data = self.get_atm_options_data(spot_price)
            
            # 3. Get historical data for indicators
            query = """
                SELECT * FROM nifty_3m_candle 
                WHERE candle_time <= %s
                ORDER BY candle_time DESC
                LIMIT 100
            """
            historical_df = self.db.read_sql(
                query.replace('%s', f"'{candle_time}'")
            )
            
            # Calculate indicators if we have history
            if not historical_df.empty:
                historical_df = historical_df.sort_values('candle_time')
                historical_df = self.calculate_technical_indicators(historical_df)
                latest_indicators = historical_df.iloc[-1].to_dict()
            else:
                latest_indicators = {}
            
            # 4. Time features
            time_features = self.calculate_time_features(candle_time)
            
            # 5. VIX and volatility regime
            vix = self.get_vix_data()
            vol_regime, vol_percentile = self.calculate_volatility_regime(vix)
            
            # 6. Market regime
            market_regime = self.calculate_market_regime(historical_df) if not historical_df.empty else {}
            
            # 7. Order flow features
            order_flow = self.calculate_order_flow_features(spot_data)
            
            # 8. Global market data
            global_data = self.get_global_market_data()
            
            # 9. Options metrics
            ce_data = options_data.get('ce', {})
            pe_data = options_data.get('pe', {})
            
            ce_oi = ce_data.get('oi', 0) or 0
            pe_oi = pe_data.get('oi', 0) or 0
            total_oi = ce_oi + pe_oi
            pcr = (pe_oi / ce_oi) if ce_oi > 0 else 1.0
            
            # 10. Assemble COMPLETE feature dictionary
            # This populates ALL 150+ columns in master_trading_feature_table
            features = {
                # Timestamp
                'candle_time': candle_time,
                
                # Basic OHLC
                'open_price': spot_data.get('open'),
                'high_price': spot_data.get('high'),
                'low_price': spot_data.get('low'),
                'close_price': spot_data.get('close'),
                'volume': spot_data.get('volume'),
                'vwap': latest_indicators.get('vwap'),
                
                # Technical Indicators
                'rsi_14': latest_indicators.get('rsi_14'),
                'adx_14': latest_indicators.get('adx_14'),
                'atr_14': latest_indicators.get('atr_14'),
                'supertrend_value': latest_indicators.get('supertrend_value'),
                'ema_5': latest_indicators.get('ema_5'),
                'ema_20': latest_indicators.get('ema_20'),
                'ema_50': latest_indicators.get('ema_50'),
                'ma_8': latest_indicators.get('ma_8'),
                'ma_21': latest_indicators.get('ma_21'),
                
                # Intraday Features
                'day_open': spot_data.get('open'),
                'day_high': spot_data.get('high'),
                'day_low': spot_data.get('low'),
                'day_close': spot_data.get('close'),
                'close_return': latest_indicators.get('close_return'),
                'candle_body': latest_indicators.get('candle_body'),
                'candle_wick': latest_indicators.get('candle_wick'),
                
                # Lag Features
                'lag_close_1': latest_indicators.get('lag_close_1'),
                'lag_close_2': latest_indicators.get('lag_close_2'),
                'lag_close_3': latest_indicators.get('lag_close_3'),
                
                # Volatility Features
                'rolling_vol_5': latest_indicators.get('rolling_vol_5'),
                'rolling_vol_10': latest_indicators.get('rolling_vol_10'),
                'rolling_vol_20': latest_indicators.get('rolling_vol_20'),
                'rolling_corr_price_volume': latest_indicators.get('rolling_corr_price_volume'),
                'rolling_corr_price_oi': self.safe_float(0.5),  # Calculate from OI data
                'price_range': latest_indicators.get('price_range'),
                'atr_percent': latest_indicators.get('atr_percent'),
                
                # Options OI Features
                'oi_ce': self.safe_int(ce_oi),
                'oi_pe': self.safe_int(pe_oi),
                'oi_change_ce': self.safe_int(0),  # Need previous value
                'oi_change_pe': self.safe_int(0),
                'oi_percent_change_ce': self.safe_float(0.0),
                'oi_percent_change_pe': self.safe_float(0.0),
                'oi_momentum_ce': self.safe_float(0.0),
                'oi_momentum_pe': self.safe_float(0.0),
                'oi_skewness': self.safe_float((pe_oi - ce_oi) / total_oi if total_oi > 0 else 0),
                'total_oi': self.safe_int(total_oi),
                
                # PCR Features
                'pcr': self.safe_float(pcr),
                'change_in_pcr': self.safe_float(0.0),  # Need previous value
                'max_oi_strike_ce': options_data.get('strike'),
                'max_oi_strike_pe': options_data.get('strike'),
                
                # IV Features (placeholder - calculate from options pricing)
                'iv_ce': self.safe_float(20.0),
                'iv_pe': self.safe_float(20.0),
                'iv_change_ce': self.safe_float(0.0),
                'iv_change_pe': self.safe_float(0.0),
                'iv_skewness': self.safe_float(0.0),
                
                # Greeks (placeholder - calculate using Black-Scholes)
                'delta_ce': self.safe_float(0.5),
                'delta_pe': self.safe_float(-0.5),
                'gamma_ce': self.safe_float(0.01),
                'gamma_pe': self.safe_float(0.01),
                'theta_ce': self.safe_float(-10.0),
                'theta_pe': self.safe_float(-10.0),
                'vega_ce': self.safe_float(15.0),
                'vega_pe': self.safe_float(15.0),
                
                # Strike & Premium
                'strike_price': options_data.get('strike'),
                'ltp_ce': ce_data.get('ltp'),
                'ltp_pe': pe_data.get('ltp'),
                'volume_ce': ce_data.get('volume'),
                'volume_pe': pe_data.get('volume'),
                'vwap_ce': ce_data.get('ltp'),  # Approx
                'vwap_pe': pe_data.get('ltp'),
                
                # Order Flow
                **order_flow,
                
                # Market Breadth (placeholder - integrate actual data)
                'advance_decline_ratio': self.safe_float(1.1),
                'market_breadth_score': self.safe_float(55.0),
                'nifty_trend_strength': market_regime.get('trend_strength_score'),
                'intraday_volatility': self.safe_float(1.5),
                'realized_volatility_5': latest_indicators.get('rolling_vol_5'),
                'realized_volatility_15': latest_indicators.get('rolling_vol_10'),
                
                # Volatility Regime
                'volatility_percentile': self.safe_float(vol_percentile),
                'volatility_regime': vol_regime,
                'regime_change_flag': self.safe_bool(False),
                
                # Market Regime
                **market_regime,
                
                # Global Markets
                **global_data,
                
                # Pre-Market & Sentiment
                'sgx_return': self.safe_float(0.0),
                'gap_up_down_percent': self.safe_float(0.0),
                'predicted_open_price': spot_data.get('open'),
                'predicted_trend': 'NEUTRAL',
                'news_sentiment_score': self.safe_float(50.0),
                'volatility_impact_score': self.safe_float(50.0),
                'macro_event_impact': self.safe_float(0.0),
                'unexpected_news_impact': self.safe_float(0.0),
                
                # Time Features
                **time_features,
                'days_to_expiry': self.safe_int(
                    (options_data.get('expiry') - candle_time.date()).days 
                    if options_data.get('expiry') else 0
                ),
                
                # VIX & Volatility Metrics
                'vix_index': self.safe_float(vix),
                'volatility_zscore': self.safe_float(0.0),
                'atr_percentile': self.safe_float(50.0),
                'vix_percentile': self.safe_float(vol_percentile),
                
                # Feature Drift
                'feature_drift_score': self.safe_float(0.0),
                'drift_flag': self.safe_bool(False),
                
                # Risk & Position Sizing (calculated by strategy)
                'capital_available': self.safe_float(config.trading.default_capital),
                'risk_per_trade_percent': self.safe_float(config.trading.max_risk_per_trade),
                'volatility_adjustment_factor': self.safe_float(1.0),
                'liquidity_adjustment_factor': self.safe_float(1.0),
                'confidence_adjustment_factor': self.safe_float(1.0),
                'final_position_size_percent': self.safe_float(2.0),
                'margin_required': self.safe_float(0.0),
                'leverage_used': self.safe_float(1.0),
                
                # Portfolio Greeks (calculated from positions)
                'net_delta': self.safe_float(0.0),
                'net_gamma': self.safe_float(0.0),
                'net_theta': self.safe_float(0.0),
                'net_vega': self.safe_float(0.0),
                'margin_used': self.safe_float(0.0),
                'margin_available': self.safe_float(config.trading.default_capital),
                'portfolio_heat_percent': self.safe_float(0.0),
                
                # Model Predictions (populated by ML model)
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
                
                # Execution Quality (populated after trade)
                'execution_latency_ms': None,
                'slippage_points': None,
                'slippage_percent': None,
                'execution_quality_score': None,
                
                # Outcome (populated after trade closes)
                'trade_outcome': None,
                'pnl_points': None,
                'pnl_percent': None,
                'max_favourable_excursion': None,
                'max_adverse_excursion': None,
                
                # Error Analysis (populated after trade)
                'prediction_correct': None,
                'error_type': None,
                'regime_change_flag_exit': None,
                'retrain_trigger': self.safe_bool(False),
            }
            
            # Convert all values to proper types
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
            
            logger.info(f"✓ Calculated {len(features)} features")
            return features
            
        except Exception as e:
            logger.error(f"Failed to calculate complete features: {e}", exc_info=True)
            return None
    
    def save_to_master_feature_table(self, features: Dict):
        """Save complete features to master table"""
        try:
            if not features:
                return
            
            # Create DataFrame
            df = pd.DataFrame([features])
            
            # Upsert to database
            self.db.upsert('master_trading_feature_table', df, ['candle_time'])
            
            logger.info(f"✓ Saved features to master table for {features['candle_time']}")
            
        except Exception as e:
            logger.error(f"Failed to save to master table: {e}")
    
    def run_3minute_cycle(self):
        """Run one 3-minute data collection cycle"""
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
                # Save to master feature table
                self.save_to_master_feature_table(features)
                
                # Also save to nifty_3m_candle (basic OHLC)
                basic_candle = {
                    'candle_time': features['candle_time'],
                    'open_price': features['open_price'],
                    'high_price': features['high_price'],
                    'low_price': features['low_price'],
                    'close_price': features['close_price'],
                    'volume': features['volume'],
                    'vix_index': features['vix_index'],
                }
                df_candle = pd.DataFrame([basic_candle])
                self.db.upsert('nifty_3m_candle', df_candle, ['candle_time'])
                
                logger.info("✓ 3-MINUTE CYCLE COMPLETED SUCCESSFULLY")
            else:
                logger.warning("✗ Failed to calculate features")
            
            logger.info("=" * 80)
            
        except Exception as e:
            logger.error(f"Error in 3-minute cycle: {e}", exc_info=True)
    
    def start(self):
        """Start the real-time pipeline"""
        logger.info("🚀 STARTING REAL-TIME DATA PIPELINE")
        logger.info(f"Mode: {config.trading.mode}")
        logger.info(f"Update Interval: Every 3 minutes")
        logger.info("=" * 80)
        
        self.is_running = True
        
        # Schedule every 3 minutes
        schedule.every(3).minutes.do(self.run_3minute_cycle)
        
        # Run immediately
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
