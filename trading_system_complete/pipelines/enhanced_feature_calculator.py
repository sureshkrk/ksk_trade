"""
Enhanced Feature Calculator
Calculates advanced features for master_trading_feature_table
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from typing import Dict, Optional, Tuple
from loguru import logger
from scipy import stats


class EnhancedFeatureCalculator:
    """
    Calculates advanced trading features
    """
    
    def __init__(self, db):
        self.db = db
    
    def calculate_corporate_events_features(
        self, 
        symbol: str, 
        current_date: datetime
    ) -> Dict:
        """Calculate corporate events impact features"""
        try:
            # Get next upcoming event
            query = """
                SELECT 
                    event_date,
                    event_type,
                    (event_date - CURRENT_DATE) as days_until
                FROM nifty_corporate_events
                WHERE symbol = %s
                AND event_date >= CURRENT_DATE
                ORDER BY event_date ASC
                LIMIT 1
            """
            result = self.db.execute_query(query, (symbol,))
            
            if not result:
                return {
                    'days_to_next_corporate_event': None,
                    'upcoming_event_type': None,
                    'event_impact_score': 0.0,
                    'is_results_week': False,
                    'is_dividend_week': False
                }
            
            event = result[0]
            days_until = event['days_until']
            event_type = event['event_type']
            
            # Calculate impact score (events closer = higher impact)
            if days_until <= 7:
                impact_multiplier = {'RESULTS': 80, 'DIVIDEND': 60, 'AGM': 40, 'SPLIT': 70}
                impact_score = impact_multiplier.get(event_type, 50) * (1 - days_until/7)
            else:
                impact_score = 20.0
            
            return {
                'days_to_next_corporate_event': days_until,
                'upcoming_event_type': event_type,
                'event_impact_score': round(impact_score, 2),
                'is_results_week': event_type == 'RESULTS' and days_until <= 7,
                'is_dividend_week': event_type == 'DIVIDEND' and days_until <= 7
            }
            
        except Exception as e:
            logger.error(f"Error calculating corporate events features: {e}")
            return {}
    
    def calculate_max_pain(self, options_data: pd.DataFrame) -> Dict:
        """Calculate max pain strike and related metrics"""
        try:
            if options_data.empty:
                return {}
            
            # Calculate max pain (strike with minimum total pain for option writers)
            strikes = options_data['strike'].unique()
            max_pain_values = []
            
            for strike in strikes:
                call_pain = ((options_data[options_data['strike'] > strike]['oi_ce'] * 
                            (options_data[options_data['strike'] > strike]['strike'] - strike)).sum())
                put_pain = ((options_data[options_data['strike'] < strike]['oi_pe'] * 
                           (strike - options_data[options_data['strike'] < strike]['strike'])).sum())
                total_pain = call_pain + put_pain
                max_pain_values.append((strike, total_pain))
            
            # Strike with minimum pain = max pain
            max_pain_strike = min(max_pain_values, key=lambda x: x[1])[0]
            
            # Get current spot price (approximate from ATM)
            current_price = options_data['strike'].median()
            max_pain_distance = ((max_pain_strike - current_price) / current_price) * 100
            
            # Find max OI strikes
            max_call_oi_strike = options_data.loc[options_data['oi_ce'].idxmax(), 'strike']
            max_put_oi_strike = options_data.loc[options_data['oi_pe'].idxmax(), 'strike']
            
            return {
                'max_pain_strike': float(max_pain_strike),
                'max_pain_distance_percent': float(max_pain_distance),
                'max_call_oi_strike': float(max_call_oi_strike),
                'max_put_oi_strike': float(max_put_oi_strike)
            }
            
        except Exception as e:
            logger.error(f"Error calculating max pain: {e}")
            return {}
    
    def calculate_institutional_activity(self) -> Dict:
        """Calculate FII/DII activity metrics"""
        try:
            # Get latest FII/DII data
            query = """
                SELECT 
                    fii_net_buy_sell,
                    dii_net_buy_sell,
                    fii_index_futures_net,
                    LAG(fii_index_futures_net) OVER (ORDER BY data_date) as prev_fii_futures
                FROM fii_dii_data_daily
                ORDER BY data_date DESC
                LIMIT 2
            """
            result = self.db.execute_query(query)
            
            if not result or len(result) < 2:
                return {}
            
            current = result[0]
            
            # Calculate buying pressure (0-100 scale)
            fii_buy = float(current['fii_net_buy_sell'] or 0)
            dii_buy = float(current['dii_net_buy_sell'] or 0)
            total_activity = abs(fii_buy) + abs(dii_buy)
            
            if total_activity > 0:
                buying_pressure = ((fii_buy + dii_buy) / total_activity) * 50 + 50
            else:
                buying_pressure = 50.0
            
            # FII futures OI change
            fii_futures_oi = int(current['fii_index_futures_net'] or 0)
            prev_fii_futures = int(current['prev_fii_futures'] or 0)
            fii_oi_change = fii_futures_oi - prev_fii_futures
            
            return {
                'fii_index_futures_oi': fii_futures_oi,
                'fii_index_futures_oi_change': fii_oi_change,
                'dii_cash_flow': dii_buy,
                'institutional_buying_pressure': round(buying_pressure, 2)
            }
            
        except Exception as e:
            logger.error(f"Error calculating institutional activity: {e}")
            return {}
    
    def calculate_support_resistance(
        self, 
        historical_data: pd.DataFrame,
        current_price: float
    ) -> Dict:
        """Calculate support and resistance levels"""
        try:
            if len(historical_data) < 20:
                return {}
            
            # Calculate pivot points from yesterday
            yesterday = historical_data.iloc[-1]
            pivot = (yesterday['high_price'] + yesterday['low_price'] + yesterday['close_price']) / 3
            
            # Find recent swing highs and lows
            highs = historical_data['high_price'].rolling(window=5, center=True).max()
            lows = historical_data['low_price'].rolling(window=5, center=True).min()
            
            # Resistance levels (above current price)
            resistances = highs[highs > current_price].dropna().unique()
            nearest_resistance = resistances.min() if len(resistances) > 0 else current_price * 1.02
            
            # Support levels (below current price)
            supports = lows[lows < current_price].dropna().unique()
            nearest_support = supports.max() if len(supports) > 0 else current_price * 0.98
            
            # Distance percentages
            distance_to_resistance = ((nearest_resistance - current_price) / current_price) * 100
            distance_to_support = ((current_price - nearest_support) / current_price) * 100
            
            return {
                'nearest_support_level': float(nearest_support),
                'nearest_resistance_level': float(nearest_resistance),
                'distance_to_support_percent': float(distance_to_support),
                'distance_to_resistance_percent': float(distance_to_resistance),
                'pivot_point': float(pivot)
            }
            
        except Exception as e:
            logger.error(f"Error calculating support/resistance: {e}")
            return {}
    
    def calculate_iv_metrics(self, options_data: pd.DataFrame) -> Dict:
        """Calculate implied volatility metrics"""
        try:
            if options_data.empty or 'iv_ce' not in options_data.columns:
                return {}
            
            # ATM IV (average of CE and PE)
            atm_mask = (options_data['strike'] >= options_data['strike'].median() - 100) & \
                       (options_data['strike'] <= options_data['strike'].median() + 100)
            atm_data = options_data[atm_mask]
            
            atm_iv = (atm_data['iv_ce'].mean() + atm_data['iv_pe'].mean()) / 2
            
            # IV percentile (comparing to historical)
            query = """
                SELECT 
                    PERCENTILE_CONT(0.25) WITHIN GROUP (ORDER BY iv_ce) as iv_p25,
                    PERCENTILE_CONT(0.75) WITHIN GROUP (ORDER BY iv_ce) as iv_p75
                FROM nifty_3m_options
                WHERE iv_ce IS NOT NULL
                AND candle_time >= CURRENT_DATE - INTERVAL '30 days'
            """
            result = self.db.execute_query(query)
            
            if result:
                p25 = float(result[0]['iv_p25'])
                p75 = float(result[0]['iv_p75'])
                iv_percentile = ((atm_iv - p25) / (p75 - p25)) * 100
            else:
                iv_percentile = 50.0
            
            return {
                'iv_percentile_rank': round(iv_percentile, 2),
                'atm_iv_change': 0.0  # Calculate from previous value
            }
            
        except Exception as e:
            logger.error(f"Error calculating IV metrics: {e}")
            return {}
    
    def calculate_all_enhanced_features(
        self,
        candle_time: datetime,
        current_price: float,
        symbol: str = 'NIFTY'
    ) -> Dict:
        """
        Calculate ALL enhanced features
        This is the main method to call
        """
        features = {}
        
        # 1. Corporate events features
        events_features = self.calculate_corporate_events_features(symbol, candle_time)
        features.update(events_features)
        
        # 2. Get options data for calculations
        query = """
            SELECT * FROM nifty_3m_options
            WHERE candle_time = %s
        """
        options_df = self.db.read_sql(query, (candle_time,))
        
        # 3. Max pain and options chain features
        if not options_df.empty:
            max_pain_features = self.calculate_max_pain(options_df)
            features.update(max_pain_features)
            
            iv_features = self.calculate_iv_metrics(options_df)
            features.update(iv_features)
        
        # 4. Institutional activity
        institutional_features = self.calculate_institutional_activity()
        features.update(institutional_features)
        
        # 5. Support/Resistance
        query = """
            SELECT * FROM nifty_3m_candle
            ORDER BY candle_time DESC
            LIMIT 100
        """
        historical_df = self.db.read_sql(query)
        
        if not historical_df.empty:
            sr_features = self.calculate_support_resistance(historical_df, current_price)
            features.update(sr_features)
        
        # 6. Set defaults for features not yet calculated
        default_features = {
            'bid_ask_spread_percent': 0.05,
            'order_book_imbalance': 0.0,
            'smart_money_indicator': 50.0,
            'market_sentiment_composite': 50.0,
            'liquidity_quality_score': 75.0,
            'execution_confidence_score': 80.0,
            'regime_transition_probability': 0.10
        }
        
        for key, value in default_features.items():
            if key not in features:
                features[key] = value
        
        return features