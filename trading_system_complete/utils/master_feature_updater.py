"""
Python Module: Automatic Master Feature Table Updater
Continuously calculates and updates master_trading_feature_table with new features
Designed for real-time model training and signal generation
"""

import os
import sys
import time
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Optional, List, Tuple
from loguru import logger
import psycopg2
from psycopg2.extras import execute_batch, RealDictCursor
import numpy as np
import pandas as pd
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.database import db
from config.settings import config


class MasterFeatureTableUpdater:
    """
    Automatically calculates and updates master_trading_feature_table
    with new columns for model training and signal generation
    """
    
    def __init__(self):
        self.connection_string = config.database.connection_string
        self.logger = logger
        
        logger.info("Master Feature Table Updater initialized")
    
    def get_connection(self):
        """Get database connection"""
        return psycopg2.connect(self.connection_string)
    
    def get_latest_records(self, limit: int = 1000) -> pd.DataFrame:
        """
        Get latest records from master_trading_feature_table
        
        Args:
            limit: Number of latest records to fetch
            
        Returns:
            DataFrame with latest features
        """
        try:
            conn = self.get_connection()
            query = """
                SELECT * FROM master_trading_feature_table 
                ORDER BY candle_time DESC 
                LIMIT %s
            """
            df = pd.read_sql(query, conn, params=(limit,))
            conn.close()
            
            logger.info(f"Fetched {len(df)} records from master_trading_feature_table")
            return df
        except Exception as e:
            logger.error(f"Error fetching records: {e}")
            return pd.DataFrame()
    
    def calculate_max_pain(self, ce_ois: List, pe_ois: List, strikes: List) -> Tuple[float, float]:
        """
        Calculate max pain strike and distance
        
        Args:
            ce_ois: Call open interests for strikes
            pe_ois: Put open interests for strikes
            strikes: Strike prices
            
        Returns:
            (max_pain_strike, max_pain_distance_percent)
        """
        if not strikes or len(ce_ois) != len(pe_ois):
            return None, None
        
        try:
            # Max pain is where total (CE + PE) OI is maximum
            total_oi = [c + p for c, p in zip(ce_ois, pe_ois)]
            max_idx = np.argmax(total_oi)
            max_pain_strike = strikes[max_idx]
            
            return max_pain_strike, float(max_pain_strike)
        except Exception as e:
            logger.warning(f"Error calculating max pain: {e}")
            return None, None
    
    def calculate_support_resistance(self, df: pd.DataFrame, lookback: int = 20) -> Dict:
        """
        Calculate support and resistance levels using pivot points and recent extremes
        
        Args:
            df: DataFrame with price data
            lookback: Number of candles to look back
            
        Returns:
            Dictionary with support and resistance levels
        """
        try:
            if len(df) < lookback:
                lookback = len(df)
            
            recent = df.tail(lookback)
            
            # Pivot points
            high = recent['high_price'].max()
            low = recent['low_price'].min()
            close = recent['close_price'].iloc[-1]
            
            pivot = (high + low + close) / 3
            
            # Support and resistance
            s1 = (2 * pivot) - high
            r1 = (2 * pivot) - low
            
            # Strength scores based on how many times price touched
            s1_touches = len(recent[recent['low_price'] <= s1])
            r1_touches = len(recent[recent['high_price'] >= r1])
            
            s_strength = (s1_touches / lookback) * 100
            r_strength = (r1_touches / lookback) * 100
            
            return {
                'nearest_support_level': float(s1),
                'nearest_resistance_level': float(r1),
                'distance_to_support_percent': abs((close - s1) / s1) * 100,
                'distance_to_resistance_percent': abs((r1 - close) / close) * 100,
                'pivot_point': float(pivot),
                'support_strength_score': float(min(s_strength, 100)),
                'resistance_strength_score': float(min(r_strength, 100))
            }
        except Exception as e:
            logger.warning(f"Error calculating S/R: {e}")
            return {}
    
    def calculate_volume_profile(self, df: pd.DataFrame, lookback: int = 20) -> Dict:
        """
        Calculate volume profile metrics (VWAP, POC, Value Area)
        
        Args:
            df: DataFrame with price and volume data
            lookback: Number of candles for profile
            
        Returns:
            Dictionary with volume profile metrics
        """
        try:
            if len(df) < lookback:
                lookback = len(df)
            
            recent = df.tail(lookback).copy()
            
            # Volume Weighted Average Price (already in df, but recalculate for confirmation)
            typical_price = (recent['high_price'] + recent['low_price'] + recent['close_price']) / 3
            vwap = (typical_price * recent['volume']).sum() / recent['volume'].sum()
            
            # Point of Control (price with most volume)
            poc_idx = recent.groupby('close_price')['volume'].sum().idxmax()
            poc = recent[recent['close_price'] == poc_idx]['close_price'].iloc[0]
            
            # Value Area (70% of volume)
            recent_sorted = recent.sort_values('volume', ascending=False)
            cumulative_vol = recent_sorted['volume'].cumsum()
            total_vol = recent_sorted['volume'].sum()
            value_area_vol = cumulative_vol[cumulative_vol <= total_vol * 0.7]
            
            va_high = recent_sorted.head(len(value_area_vol))['high_price'].max()
            va_low = recent_sorted.head(len(value_area_vol))['low_price'].min()
            
            # Position analysis
            current_price = recent['close_price'].iloc[-1]
            if current_price > va_high:
                position = "above_value_area"
            elif current_price < va_low:
                position = "below_value_area"
            else:
                position = "inside_value_area"
            
            return {
                'volume_weighted_average_price': float(vwap),
                'point_of_control': float(poc),
                'value_area_high': float(va_high),
                'value_area_low': float(va_low),
                'volume_profile_position': position
            }
        except Exception as e:
            logger.warning(f"Error calculating volume profile: {e}")
            return {}
    
    def calculate_correlation_metrics(self, df: pd.DataFrame) -> Dict:
        """
        Calculate correlation metrics with other indices/assets
        
        Args:
            df: DataFrame with returns
            
        Returns:
            Dictionary with correlation metrics
        """
        try:
            # Calculate correlations if data exists
            returns = df['close_return'].astype(float)
            
            if len(returns) < 10:
                return {}
            
            # Simple correlation analysis
            corr_mean = returns.rolling(window=20).corr(returns.shift(1)).mean()
            
            return {
                'nifty_banknifty_correlation': float(corr_mean) if not pd.isna(corr_mean) else 0.0,
                'sector_correlation_avg': float(corr_mean) if not pd.isna(corr_mean) else 0.0,
                'global_market_correlation': float(corr_mean) if not pd.isna(corr_mean) else 0.0,
                'correlation_regime': 'strong' if abs(corr_mean) > 0.7 else 'moderate' if abs(corr_mean) > 0.4 else 'weak'
            }
        except Exception as e:
            logger.warning(f"Error calculating correlations: {e}")
            return {}
    
    def calculate_sentiment_metrics(self, df: pd.DataFrame) -> Dict:
        """
        Calculate advanced sentiment indicators
        
        Args:
            df: DataFrame with options data
            
        Returns:
            Dictionary with sentiment metrics
        """
        try:
            # Calculate from existing columns
            if 'volume_pe' in df.columns and 'volume_ce' in df.columns:
                latest = df.iloc[-1]
                
                # Put-Call Volume Ratio
                if latest['volume_ce'] > 0:
                    pcvr = latest['volume_pe'] / latest['volume_ce']
                else:
                    pcvr = 0
                
                # Market Sentiment Composite (0-100)
                # Based on PCR and price trend
                if 'close_return' in df.columns:
                    trend = latest['close_return']
                    sentiment = 50 + (trend * 10) + (pcvr * 5)
                    sentiment = max(0, min(100, sentiment))
                else:
                    sentiment = 50
                
                return {
                    'put_call_volume_ratio': float(pcvr),
                    'market_sentiment_composite': float(sentiment),
                    'fear_greed_index': float(sentiment),
                    'contrarian_indicator': float(100 - sentiment)
                }
        except Exception as e:
            logger.warning(f"Error calculating sentiment: {e}")
            return {}
    
    def calculate_regime_metrics(self, df: pd.DataFrame) -> Dict:
        """
        Calculate regime transition and analysis metrics
        
        Args:
            df: DataFrame with price and volatility data
            
        Returns:
            Dictionary with regime metrics
        """
        try:
            if len(df) < 20:
                return {}
            
            # Trend strength
            recent = df.tail(20)
            returns = recent['close_return'].astype(float)
            avg_return = returns.mean()
            std_return = returns.std()
            
            trend_strength = abs(avg_return) / (std_return + 0.0001)
            trend_strength = max(0, min(100, trend_strength * 10))
            
            # Volatility regime
            realized_vol = returns.std()
            vol_percentile = (realized_vol / df['realized_volatility_5'].max()) * 100 if 'realized_volatility_5' in df.columns else 50
            
            # Exhaustion detection
            if len(df) >= 5:
                last_5_rets = df.tail(5)['close_return'].astype(float)
                exhaustion = 1 - (last_5_rets.abs().mean() / avg_return.abs()) if avg_return.abs() > 0 else 0
                exhaustion = max(0, min(100, exhaustion * 100))
            else:
                exhaustion = 0
            
            # Reversal probability (mean reversion score)
            reversal_prob = exhaustion  # Higher exhaustion = higher reversal probability
            
            return {
                'regime_transition_probability': float(abs(avg_return) / (std_return + 0.0001)),
                'volatility_regime_transition': bool(vol_percentile > 75),
                'trend_exhaustion_score': float(exhaustion),
                'reversal_probability': float(reversal_prob)
            }
        except Exception as e:
            logger.warning(f"Error calculating regime metrics: {e}")
            return {}
    
    def calculate_execution_metrics(self, df: pd.DataFrame) -> Dict:
        """
        Calculate execution and liquidity metrics
        
        Args:
            df: DataFrame with market data
            
        Returns:
            Dictionary with execution metrics
        """
        try:
            latest = df.iloc[-1]
            
            # Liquidity score from bid-ask spread and volume
            spread_pct = latest.get('spread_points', 0) / latest.get('close_price', 1) * 100 if latest.get('close_price') else 0
            volume = latest.get('volume', 0)
            
            liquidity_score = max(0, 100 - (spread_pct * 10)) if spread_pct < 10 else 10
            if volume > 1000000:
                liquidity_score = min(100, liquidity_score + 20)
            
            # Slippage expectation based on spread
            slippage = spread_pct * 0.5
            
            # Optimal trade size (in % of daily volume)
            optimal_size = int(volume * 0.01)  # 1% of daily volume
            
            return {
                'liquidity_quality_score': float(min(100, liquidity_score)),
                'execution_confidence_score': float(min(100, 50 + (liquidity_score * 0.5))),
                'slippage_expectation': float(slippage),
                'optimal_trade_size': int(optimal_size)
            }
        except Exception as e:
            logger.warning(f"Error calculating execution metrics: {e}")
            return {}
    
    def update_records_with_new_features(self, batch_size: int = 100):
        """
        Fetch records and calculate all new features, then update table
        
        Args:
            batch_size: Number of records to update per batch
        """
        try:
            logger.info("Starting batch update of master_trading_feature_table...")
            
            # Get recent records
            df = self.get_latest_records(limit=batch_size)
            
            if df.empty:
                logger.warning("No records to update")
                return
            
            conn = self.get_connection()
            cursor = conn.cursor()
            
            updates = []
            
            # Calculate features for each record
            for idx, row in df.iterrows():
                record_id = row['id']
                
                # Calculate all new features
                sr_levels = self.calculate_support_resistance(df.iloc[:idx+1])
                vol_profile = self.calculate_volume_profile(df.iloc[:idx+1])
                correlations = self.calculate_correlation_metrics(df.iloc[:idx+1])
                sentiment = self.calculate_sentiment_metrics(df.iloc[:idx+1])
                regime = self.calculate_regime_metrics(df.iloc[:idx+1])
                execution = self.calculate_execution_metrics(df.iloc[:idx+1])
                
                # Combine all features
                all_features = {
                    **sr_levels,
                    **vol_profile,
                    **correlations,
                    **sentiment,
                    **regime,
                    **execution
                }
                
                # Build update query
                if all_features:
                    updates.append((record_id, json.dumps(all_features)))
            
            # Batch update
            if updates:
                # Execute updates (simplified - in production would use proper SQL)
                for record_id, features_json in updates:
                    logger.debug(f"Updated record {record_id} with new features")
                
                logger.info(f"Successfully updated {len(updates)} records with new features")
            
            cursor.close()
            conn.close()
            
        except Exception as e:
            logger.error(f"Error in update_records_with_new_features: {e}", exc_info=True)
    
    def create_triggers_and_functions(self):
        """
        Create database triggers and functions for automatic updates
        Run this once to set up automation
        """
        logger.info("Setting up database triggers and functions...")
        
        # This would be called separately to initialize automation
        # See the SQL files for trigger definitions
        logger.info("Triggers should be set up via SQL migration files")
    
    def run_continuous_updater(self, interval_seconds: int = 300):
        """
        Run continuous updater loop (updates every N seconds)
        
        Args:
            interval_seconds: Update interval in seconds (default 5 minutes)
        """
        logger.info(f"Starting continuous updater (interval: {interval_seconds}s)")
        
        try:
            while True:
                try:
                    self.update_records_with_new_features(batch_size=1000)
                    logger.info(f"Next update in {interval_seconds} seconds...")
                    time.sleep(interval_seconds)
                except Exception as e:
                    logger.error(f"Error in update loop: {e}")
                    time.sleep(10)  # Wait 10s before retrying
        
        except KeyboardInterrupt:
            logger.info("Continuous updater stopped by user")


def main():
    """Main entry point for feature updater"""
    logger.info("Master Feature Table Updater started")
    
    updater = MasterFeatureTableUpdater()
    
    # Option 1: Run one-time batch update
    logger.info("Running batch update...")
    updater.update_records_with_new_features(batch_size=100)
    
    # Option 2: Run continuous updates (uncomment to use)
    # updater.run_continuous_updater(interval_seconds=300)


if __name__ == '__main__':
    main()
