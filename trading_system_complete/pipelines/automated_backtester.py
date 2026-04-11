"""
Automated Backtester
Runs nightly backtests and updates best time/strategy combinations
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from typing import Dict, List
from loguru import logger
import json
import sys

sys.path.insert(0, '..')
from utils.database import db
from strategies.strategy_generator import StrategyGenerator


class AutomatedBacktester:
    """
    Automatically backtests all strategies and updates recommendations
    """
    
    def __init__(self):
        self.db = db
        self.strategy_generator = StrategyGenerator()
    
    def run_nightly_backtest(self, days_back: int = 30):
        """
        Run comprehensive backtest on all strategies
        Updates best_time_strategy_tracker table
        """
        logger.info("="*80)
        logger.info("NIGHTLY BACKTEST STARTING")
        logger.info("="*80)
        
        # Get all active strategies
        strategies = self._get_active_strategies()
        
        if not strategies:
            logger.warning("No active strategies found")
            return
        
        # Define time slots
        time_slots = [
            ('09:15:00', '10:00:00', '09:15-10:00'),
            ('10:00:00', '11:00:00', '10:00-11:00'),
            ('11:00:00', '12:00:00', '11:00-12:00'),
            ('12:00:00', '13:00:00', '12:00-13:00'),
            ('13:00:00', '14:00:00', '13:00-14:00'),
            ('14:00:00', '15:00:00', '14:00-15:00'),
            ('15:00:00', '15:30:00', '15:00-15:30')
        ]
        
        # Market conditions
        market_conditions = ['trending_up', 'trending_down', 'ranging', 'high_volatility']
        
        # Backtest each strategy in each time slot and condition
        for strategy in strategies:
            for condition in market_conditions:
                for start_time, end_time, slot_name in time_slots:
                    results = self._backtest_strategy_in_timeslot(
                        strategy,
                        condition,
                        start_time,
                        end_time,
                        days_back
                    )
                    
                    if results['total_trades'] > 0:
                        self._save_backtest_results(
                            strategy,
                            condition,
                            slot_name,
                            results
                        )
        
        # Update recommendations
        self._update_recommendations()
        
        logger.info("="*80)
        logger.info("✓ NIGHTLY BACKTEST COMPLETE")
        logger.info("="*80)
    
    def _get_active_strategies(self) -> List[Dict]:
        """Get all active strategies"""
        query = """
            SELECT strategy_id, strategy_name, strategy_type, 
                   entry_rules, exit_rules
            FROM strategy_library
            WHERE is_active = TRUE
        """
        return self.db.execute_query(query)
    
    def _backtest_strategy_in_timeslot(
        self,
        strategy: Dict,
        market_condition: str,
        start_time: str,
        end_time: str,
        days_back: int
    ) -> Dict:
        """Backtest strategy in specific time slot"""
        
        # Get trades that happened in this time slot and condition
        query = f"""
            SELECT 
                tel.*,
                mft.market_regime,
                DATE_PART('hour', tel.trade_time) as hour,
                DATE_PART('minute', tel.trade_time) as minute
            FROM trade_execution_log tel
            JOIN master_trading_feature_table mft 
                ON DATE_TRUNC('minute', tel.trade_time) = mft.candle_time
            WHERE tel.strategy_name = %s
            AND mft.market_regime = %s
            AND tel.trade_time >= CURRENT_DATE - INTERVAL '{days_back} days'
            AND TIME(tel.trade_time) BETWEEN %s AND %s
        """
        
        trades = self.db.execute_query(query, (
            strategy['strategy_name'],
            market_condition,
            start_time,
            end_time
        ))
        
        if not trades:
            return {'total_trades': 0}
        
        df = pd.DataFrame(trades)
        
        total_trades = len(df)
        wins = len(df[df['pnl_points'] > 0])
        losses = total_trades - wins
        win_rate = wins / total_trades if total_trades > 0 else 0
        avg_pnl = df['pnl_points'].mean()
        
        return {
            'total_trades': total_trades,
            'wins': wins,
            'losses': losses,
            'win_rate': win_rate,
            'avg_pnl': float(avg_pnl)
        }
    
    def _save_backtest_results(
        self,
        strategy: Dict,
        market_condition: str,
        time_slot: str,
        results: Dict
    ):
        """Save backtest results"""
        
        query = """
            INSERT INTO best_time_strategy_tracker
            (evaluation_date, time_slot, trades_in_slot, wins_in_slot,
             avg_pnl_in_slot, win_rate_in_slot, market_condition,
             best_strategy, best_strategy_win_rate, best_strategy_avg_pnl,
             sample_size, last_backtest_date)
            VALUES (CURRENT_DATE, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, CURRENT_DATE)
            ON CONFLICT (time_slot, market_condition, best_strategy, evaluation_date) 
            DO UPDATE SET
                trades_in_slot = EXCLUDED.trades_in_slot,
                wins_in_slot = EXCLUDED.wins_in_slot,
                avg_pnl_in_slot = EXCLUDED.avg_pnl_in_slot,
                win_rate_in_slot = EXCLUDED.win_rate_in_slot,
                updated_at = CURRENT_TIMESTAMP
        """
        
        self.db.execute_update(query, (
            time_slot,
            results['total_trades'],
            results['wins'],
            results['avg_pnl'],
            results['win_rate'],
            market_condition,
            strategy['strategy_name'],
            results['win_rate'],
            results['avg_pnl'],
            results['total_trades']
        ))
    
    def _update_recommendations(self):
        """Update which time slots are recommended"""
        
        # Mark time slots with win rate > 65% as recommended
        query = """
            UPDATE best_time_strategy_tracker
            SET is_recommended_time = CASE 
                WHEN win_rate_in_slot > 0.65 AND trades_in_slot >= 5 THEN TRUE
                ELSE FALSE
            END,
            risk_level = CASE
                WHEN win_rate_in_slot > 0.70 THEN 'low'
                WHEN win_rate_in_slot > 0.60 THEN 'medium'
                ELSE 'high'
            END
            WHERE evaluation_date = CURRENT_DATE
        """
        
        self.db.execute_update(query)
        
        logger.info("✓ Recommendations updated")


if __name__ == "__main__":
    backtester = AutomatedBacktester()
    backtester.run_nightly_backtest(days_back=30)