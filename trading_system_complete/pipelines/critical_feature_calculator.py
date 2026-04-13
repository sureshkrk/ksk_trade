"""
Critical Feature Calculator
Calculates ALL features needed for profitable trading
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from typing import Dict, Optional
from loguru import logger
import sys

sys.path.insert(0, '..')
from utils.database import db


class CriticalFeatureCalculator:
    """
    Calculates critical missing features
    """
    
    def __init__(self):
        self.db = db
    
    def calculate_sma(self, close_prices: pd.Series, period: int) -> float:
        """Calculate Simple Moving Average"""
        if len(close_prices) < period:
            return None
        return close_prices.tail(period).mean()
    
    def calculate_pivot_points(self, prev_high: float, prev_low: float, prev_close: float) -> Dict:
        """
        Calculate Standard Pivot Points
        """
        pivot = (prev_high + prev_low + prev_close) / 3
        
        r1 = 2 * pivot - prev_low
        r2 = pivot + (prev_high - prev_low)
        r3 = prev_high + 2 * (pivot - prev_low)
        
        s1 = 2 * pivot - prev_high
        s2 = pivot - (prev_high - prev_low)
        s3 = prev_low - 2 * (prev_high - pivot)
        
        return {
            'pivot_point': pivot,
            'resistance_1': r1,
            'resistance_2': r2,
            'resistance_3': r3,
            'support_1': s1,
            'support_2': s2,
            'support_3': s3
        }
    
    def calculate_fibonacci_levels(self, swing_low: float, swing_high: float) -> Dict:
        """Calculate Fibonacci Retracement Levels"""
        diff = swing_high - swing_low
        
        return {
            'fib_0': swing_low,
            'fib_236': swing_low + diff * 0.236,
            'fib_382': swing_low + diff * 0.382,
            'fib_50': swing_low + diff * 0.50,
            'fib_618': swing_low + diff * 0.618,
            'fib_786': swing_low + diff * 0.786,
            'fib_100': swing_high
        }
    
    def calculate_gap_analysis(self, current_open: float, prev_close: float) -> Dict:
        """Calculate gap metrics"""
        gap_percent = ((current_open - prev_close) / prev_close) * 100
        
        if abs(gap_percent) < 0.5:
            gap_type = 'no_gap'
            gap_size = 'none'
        elif gap_percent > 0:
            gap_type = 'gap_up'
            if gap_percent < 0.5:
                gap_size = 'small'
            elif gap_percent < 1.0:
                gap_size = 'medium'
            else:
                gap_size = 'large'
        else:
            gap_type = 'gap_down'
            if abs(gap_percent) < 0.5:
                gap_size = 'small'
            elif abs(gap_percent) < 1.0:
                gap_size = 'medium'
            else:
                gap_size = 'large'
        
        return {
            'previous_day_close': prev_close,
            'gap_percentage': gap_percent,
            'gap_type': gap_type,
            'gap_size': gap_size
        }
    
    def detect_candlestick_patterns(self, candle: Dict) -> Dict:
        """Detect candlestick patterns"""
        open_price = candle['open']
        high_price = candle['high']
        low_price = candle['low']
        close_price = candle['close']
        
        body = abs(close_price - open_price)
        upper_shadow = high_price - max(close_price, open_price)
        lower_shadow = min(close_price, open_price) - low_price
        total_range = high_price - low_price
        
        patterns = {
            'doji_candle': body < (total_range * 0.1),
            'hammer_candle': (lower_shadow > body * 2) and (upper_shadow < body * 0.1) and (close_price > open_price),
            'shooting_star_candle': (upper_shadow > body * 2) and (lower_shadow < body * 0.1) and (close_price < open_price)
        }
        
        return patterns
    
    def calculate_support_resistance_zones(self, historical_data: pd.DataFrame, current_price: float) -> Dict:
        """Calculate multiple support/resistance zones"""
        
        # Find recent swing points
        highs = historical_data['high_price'].rolling(window=5, center=True).max()
        lows = historical_data['low_price'].rolling(window=5, center=True).min()
        
        # Get resistance levels (above current price)
        resistances = sorted(highs[highs > current_price].dropna().unique())[:3]
        
        # Get support levels (below current price)
        supports = sorted(lows[lows < current_price].dropna().unique(), reverse=True)[:3]
        
        result = {}
        
        # Define zones (±0.2% around level)
        for i, level in enumerate(resistances, 1):
            zone_width = level * 0.002
            result[f'resistance_zone_{i}_high'] = level + zone_width
            result[f'resistance_zone_{i}_low'] = level - zone_width
        
        for i, level in enumerate(supports, 1):
            zone_width = level * 0.002
            result[f'support_zone_{i}_high'] = level + zone_width
            result[f'support_zone_{i}_low'] = level - zone_width
        
        # Check if in zone
        in_resistance = any(
            result.get(f'resistance_zone_{i}_low', 0) <= current_price <= result.get(f'resistance_zone_{i}_high', 0)
            for i in range(1, 4)
        )
        
        in_support = any(
            result.get(f'support_zone_{i}_low', 0) <= current_price <= result.get(f'support_zone_{i}_high', 0)
            for i in range(1, 4)
        )
        
        result['in_resistance_zone'] = in_resistance
        result['in_support_zone'] = in_support
        
        return result
    
    def calculate_volume_profile(self, intraday_data: pd.DataFrame) -> Dict:
        """Calculate Volume Profile - POC, VAH, VAL"""
        
        # Group by price levels (round to nearest 5 points)
        intraday_data['price_level'] = (intraday_data['close_price'] / 5).round() * 5
        volume_by_price = intraday_data.groupby('price_level')['volume'].sum().sort_index()
        
        # Point of Control (price with most volume)
        poc = volume_by_price.idxmax() if not volume_by_price.empty else None
        
        # Value Area (70% of total volume)
        total_volume = volume_by_price.sum()
        value_area_volume = total_volume * 0.70
        
        # Find VAH and VAL
        cumsum = 0
        va_prices = []
        for price, vol in volume_by_price.items():
            cumsum += vol
            va_prices.append(price)
            if cumsum >= value_area_volume:
                break
        
        vah = max(va_prices) if va_prices else None
        val = min(va_prices) if va_prices else None
        
        return {
            'point_of_control': poc,
            'value_area_high': vah,
            'value_area_low': val
        }
    
    def calculate_all_critical_features(
        self,
        current_candle: Dict,
        historical_data: pd.DataFrame,
        intraday_data: pd.DataFrame
    ) -> Dict:
        """
        Calculate ALL critical features
        """
        features = {}
        
        current_price = current_candle['close']
        
        # 1. Simple Moving Averages
        close_prices = historical_data['close_price']
        features['sma_8'] = self.calculate_sma(close_prices, 8)
        features['sma_21'] = self.calculate_sma(close_prices, 21)
        
        if features['sma_8'] and features['sma_21']:
            if features['sma_8'] > features['sma_21']:
                features['sma_8_21_crossover'] = 'bullish'
            elif features['sma_8'] < features['sma_21']:
                features['sma_8_21_crossover'] = 'bearish'
            else:
                features['sma_8_21_crossover'] = 'none'
            
            features['price_vs_sma_8'] = ((current_price - features['sma_8']) / features['sma_8']) * 100
            features['price_vs_sma_21'] = ((current_price - features['sma_21']) / features['sma_21']) * 100
        
        # 2. Pivot Points
        if len(historical_data) >= 2:
            prev_day = historical_data.iloc[-2]
            pivot_points = self.calculate_pivot_points(
                prev_day['high_price'],
                prev_day['low_price'],
                prev_day['close_price']
            )
            features.update(pivot_points)
            
            # Determine position relative to pivot
            if current_price > features['resistance_1']:
                features['price_position_vs_pivot'] = 'above_r1'
            elif current_price > features['pivot_point']:
                features['price_position_vs_pivot'] = 'above_pivot'
            elif current_price > features['support_1']:
                features['price_position_vs_pivot'] = 'below_pivot'
            else:
                features['price_position_vs_pivot'] = 'below_s1'
        
        # 3. Fibonacci Levels
        if len(historical_data) >= 20:
            swing_low = historical_data['low_price'].tail(20).min()
            swing_high = historical_data['high_price'].tail(20).max()
            fib_levels = self.calculate_fibonacci_levels(swing_low, swing_high)
            features.update(fib_levels)
        
        # 4. Gap Analysis
        if len(historical_data) >= 2:
            prev_close = historical_data.iloc[-2]['close_price']
            today_open = intraday_data.iloc[0]['open_price'] if not intraday_data.empty else current_candle['open']
            gap_metrics = self.calculate_gap_analysis(today_open, prev_close)
            features.update(gap_metrics)
        
        # 5. Candlestick Patterns
        patterns = self.detect_candlestick_patterns(current_candle)
        features.update(patterns)
        
        # 6. Support/Resistance Zones
        sr_zones = self.calculate_support_resistance_zones(historical_data, current_price)
        features.update(sr_zones)
        
        # 7. Volume Profile
        volume_profile = self.calculate_volume_profile(intraday_data)
        features.update(volume_profile)
        
        # 8. Time-based features
        now = datetime.now()
        market_open = now.replace(hour=9, minute=15, second=0)
        market_close = now.replace(hour=15, minute=30, second=0)
        
        features['minutes_since_market_open'] = (now - market_open).seconds // 60
        features['minutes_to_market_close'] = (market_close - now).seconds // 60
        features['is_first_hour'] = features['minutes_since_market_open'] <= 60
        features['is_last_hour'] = features['minutes_to_market_close'] <= 60
        features['is_lunch_time'] = 12 * 60 + 30 <= features['minutes_since_market_open'] <= 13 * 60 + 30
        
        return features


    def run(self):
        """
        Backfill entry point called by populate_training_data.py (Step 12).
        Delegates to FeatureImputer which handles all 333 columns in batch.
        """
        try:
            import sys, os
            sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
            from pipelines.feature_imputer import FeatureImputer
            imputer = FeatureImputer(db=self.db)
            imputer.backfill_all()
        except Exception as e:
            from loguru import logger
            logger.error(f"CriticalFeatureCalculator.run() failed: {e}")
            raise


# Example usage
if __name__ == "__main__":
    calculator = CriticalFeatureCalculator()
    
    # Get data
    historical_query = "SELECT * FROM nifty_3m_candle ORDER BY candle_time DESC LIMIT 100"
    historical_data = db.read_sql(historical_query)
    
    intraday_query = "SELECT * FROM nifty_3m_candle WHERE DATE(candle_time) = CURRENT_DATE ORDER BY candle_time"
    intraday_data = db.read_sql(intraday_query)
    
    if not historical_data.empty and not intraday_data.empty:
        current_candle = {
            'open': intraday_data.iloc[-1]['open_price'],
            'high': intraday_data.iloc[-1]['high_price'],
            'low': intraday_data.iloc[-1]['low_price'],
            'close': intraday_data.iloc[-1]['close_price']
        }
        
        features = calculator.calculate_all_critical_features(
            current_candle,
            historical_data,
            intraday_data
        )
        
        print("Calculated Critical Features:")
        for key, value in features.items():
            print(f"  {key}: {value}")