"""
Strategy Generator and Backtester
Generates strategies, backtests them, and recommends best ones
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from typing import Dict, List, Tuple
from loguru import logger
import json
import sys

sys.path.insert(0, '..')
from utils.database import db


class StrategyGenerator:
    """
    Generates trading strategies and backtests them
    """
    
    def __init__(self):
        self.db = db
        self.strategies = self.load_strategies_from_db()
    
    def load_strategies_from_db(self) -> Dict:
        """Load existing strategies from database"""
        query = """
            SELECT * FROM strategy_library
            WHERE is_active = TRUE
            ORDER BY win_rate DESC NULLS LAST
        """
        
        results = self.db.execute_query(query)
        
        strategies = {}
        for row in results:
            strategies[row['strategy_id']] = {
                'name': row['strategy_name'],
                'type': row['strategy_type'],
                'timeframe': row['timeframe'],
                'regime': row['market_regime'],
                'entry_rules': row['entry_rules'],
                'exit_rules': row['exit_rules'],
                'win_rate': float(row['win_rate'] or 0)
            }
        
        logger.info(f"Loaded {len(strategies)} strategies from database")
        return strategies
    
    def generate_new_strategy(
        self,
        strategy_type: str,
        market_regime: str
    ) -> Dict:
        """
        Generate a new strategy based on type and market regime
        """
        strategy_templates = {
            'momentum': {
                'entry_rules': {
                    'rsi_14': {'operator': '>', 'value': 60},
                    'close_price': {'operator': '>', 'value': 'ema_20'},
                    'volume': {'operator': '>', 'value': 'rolling_avg_volume'},
                    'adx_14': {'operator': '>', 'value': 25}
                },
                'exit_rules': {
                    'profit_target': 1.5,  # 1.5% profit
                    'stop_loss': 0.8,       # 0.8% loss
                    'trailing_stop': True,
                    'time_exit': 60         # Exit after 60 minutes
                }
            },
            'mean_reversion': {
                'entry_rules': {
                    'rsi_14': {'operator': '<', 'value': 40},
                    'distance_to_support_percent': {'operator': '<', 'value': 1.0},
                    'adx_14': {'operator': '<', 'value': 25},
                    'bollinger_band_position': {'operator': '==', 'value': 'lower'}
                },
                'exit_rules': {
                    'profit_target': 1.0,
                    'stop_loss': 0.5,
                    'mean_reversion_target': True,
                    'time_exit': 45
                }
            },
            'breakout': {
                'entry_rules': {
                    'close_price': {'operator': '>', 'value': 'nearest_resistance_level'},
                    'volume': {'operator': '>', 'value': 1.5, 'multiplier': 'avg_volume'},
                    'atr_14': {'operator': '>', 'value': 'rolling_avg_atr'}
                },
                'exit_rules': {
                    'profit_target': 2.0,
                    'stop_loss': 1.0,
                    'trailing_stop': True,
                    'time_exit': 90
                }
            },
            'scalping': {
                'entry_rules': {
                    'spread': {'operator': '<', 'value': 0.1},
                    'liquidity_score': {'operator': '>', 'value': 75},
                    'quick_momentum': {'operator': '>', 'value': 0},
                    'execution_confidence_score': {'operator': '>', 'value': 80}
                },
                'exit_rules': {
                    'profit_target': 0.3,
                    'stop_loss': 0.15,
                    'time_exit': 10
                }
            }
        }
        
        template = strategy_templates.get(strategy_type, strategy_templates['momentum'])
        
        strategy = {
            'name': f"{strategy_type.title()}_{market_regime}_{datetime.now().strftime('%Y%m%d')}",
            'type': strategy_type,
            'market_regime': market_regime,
            'entry_rules': template['entry_rules'],
            'exit_rules': template['exit_rules'],
            'timeframe': '3min'
        }
        
        return strategy
    
    def evaluate_entry_conditions(
        self,
        strategy: Dict,
        features: pd.DataFrame
    ) -> Tuple[bool, float]:
        """
        Evaluate if entry conditions are met
        Returns: (should_enter, confidence_score)
        """
        entry_rules = strategy['entry_rules']
        conditions_met = 0
        total_conditions = len(entry_rules)
        
        for feature, rule in entry_rules.items():
            if feature not in features.columns:
                continue
            
            feature_value = features[feature].iloc[0]
            operator = rule['operator']
            threshold = rule['value']
            
            # Handle comparisons with other features
            if isinstance(threshold, str) and threshold in features.columns:
                threshold = features[threshold].iloc[0]
            
            # Evaluate condition
            if operator == '>':
                if feature_value > threshold:
                    conditions_met += 1
            elif operator == '<':
                if feature_value < threshold:
                    conditions_met += 1
            elif operator == '==':
                if feature_value == threshold:
                    conditions_met += 1
            elif operator == '>=':
                if feature_value >= threshold:
                    conditions_met += 1
            elif operator == '<=':
                if feature_value <= threshold:
                    conditions_met += 1
        
        confidence = conditions_met / total_conditions if total_conditions > 0 else 0
        should_enter = confidence >= 0.7  # Need 70% of conditions met
        
        return should_enter, confidence
    
    def backtest_strategy(
        self,
        strategy: Dict,
        start_date: datetime,
        end_date: datetime
    ) -> Dict:
        """
        Backtest a strategy over a date range
        """
        logger.info(f"Backtesting {strategy['name']} from {start_date} to {end_date}")
        
        # Get historical data
        query = f"""
            SELECT *
            FROM master_trading_feature_table
            WHERE candle_time >= '{start_date}'
            AND candle_time <= '{end_date}'
            ORDER BY candle_time ASC
        """
        
        data = self.db.read_sql(query)
        
        if data.empty:
            return {'status': 'no_data'}
        
        trades = []
        current_position = None
        
        for idx, row in data.iterrows():
            features = pd.DataFrame([row])
            
            # Check if we should enter
            if current_position is None:
                should_enter, confidence = self.evaluate_entry_conditions(strategy, features)
                
                if should_enter and confidence >= 0.7:
                    # Enter trade
                    entry_price = row['close_price']
                    current_position = {
                        'entry_time': row['candle_time'],
                        'entry_price': entry_price,
                        'confidence': confidence,
                        'stop_loss': entry_price * (1 - strategy['exit_rules']['stop_loss']/100),
                        'target': entry_price * (1 + strategy['exit_rules']['profit_target']/100)
                    }
            
            # Check if we should exit
            elif current_position is not None:
                current_price = row['close_price']
                entry_price = current_position['entry_price']
                
                # Check stop loss
                if current_price <= current_position['stop_loss']:
                    pnl = ((current_price - entry_price) / entry_price) * 100
                    trades.append({
                        'entry_time': current_position['entry_time'],
                        'exit_time': row['candle_time'],
                        'entry_price': entry_price,
                        'exit_price': current_price,
                        'pnl_percent': pnl,
                        'exit_reason': 'stop_loss'
                    })
                    current_position = None
                
                # Check target
                elif current_price >= current_position['target']:
                    pnl = ((current_price - entry_price) / entry_price) * 100
                    trades.append({
                        'entry_time': current_position['entry_time'],
                        'exit_time': row['candle_time'],
                        'entry_price': entry_price,
                        'exit_price': current_price,
                        'pnl_percent': pnl,
                        'exit_reason': 'target'
                    })
                    current_position = None
                
                # Check time exit
                elif 'time_exit' in strategy['exit_rules']:
                    time_in_trade = (row['candle_time'] - current_position['entry_time']).total_seconds() / 60
                    if time_in_trade >= strategy['exit_rules']['time_exit']:
                        pnl = ((current_price - entry_price) / entry_price) * 100
                        trades.append({
                            'entry_time': current_position['entry_time'],
                            'exit_time': row['candle_time'],
                            'entry_price': entry_price,
                            'exit_price': current_price,
                            'pnl_percent': pnl,
                            'exit_reason': 'time_exit'
                        })
                        current_position = None
        
        # Calculate metrics
        if not trades:
            return {'status': 'no_trades'}
        
        trades_df = pd.DataFrame(trades)
        
        winning_trades = len(trades_df[trades_df['pnl_percent'] > 0])
        losing_trades = len(trades_df[trades_df['pnl_percent'] <= 0])
        total_trades = len(trades_df)
        
        win_rate = winning_trades / total_trades if total_trades > 0 else 0
        avg_profit = trades_df[trades_df['pnl_percent'] > 0]['pnl_percent'].mean() if winning_trades > 0 else 0
        avg_loss = abs(trades_df[trades_df['pnl_percent'] <= 0]['pnl_percent'].mean()) if losing_trades > 0 else 0
        profit_factor = (avg_profit * winning_trades) / (avg_loss * losing_trades) if losing_trades > 0 else 0
        
        total_pnl = trades_df['pnl_percent'].sum()
        
        # Calculate max drawdown
        cumulative_pnl = trades_df['pnl_percent'].cumsum()
        running_max = cumulative_pnl.expanding().max()
        drawdown = running_max - cumulative_pnl
        max_drawdown = drawdown.max()
        
        results = {
            'status': 'success',
            'total_trades': total_trades,
            'winning_trades': winning_trades,
            'losing_trades': losing_trades,
            'win_rate': round(win_rate, 4),
            'avg_profit': round(avg_profit, 2),
            'avg_loss': round(avg_loss, 2),
            'profit_factor': round(profit_factor, 2),
            'total_pnl': round(total_pnl, 2),
            'max_drawdown': round(max_drawdown, 2),
            'trades': trades
        }
        
        logger.info(f"Backtest complete: {total_trades} trades, {win_rate:.2%} win rate, {total_pnl:.2f}% total P&L")
        
        return results
    
    def save_strategy_to_db(self, strategy: Dict, backtest_results: Dict = None):
        """Save strategy to database"""
        query = """
            INSERT INTO strategy_library 
            (strategy_name, strategy_type, timeframe, market_regime, 
             entry_rules, exit_rules, risk_parameters, 
             backtested, backtest_results, win_rate, profit_factor, is_active)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (strategy_name) DO UPDATE
            SET backtest_results = EXCLUDED.backtest_results,
                win_rate = EXCLUDED.win_rate,
                profit_factor = EXCLUDED.profit_factor,
                updated_at = CURRENT_TIMESTAMP
        """
        
        self.db.execute_update(query, (
            strategy['name'],
            strategy['type'],
            strategy['timeframe'],
            strategy['market_regime'],
            json.dumps(strategy['entry_rules']),
            json.dumps(strategy['exit_rules']),
            json.dumps(strategy.get('risk_parameters', {})),
            backtest_results is not None,
            json.dumps(backtest_results) if backtest_results else None,
            backtest_results.get('win_rate') if backtest_results else None,
            backtest_results.get('profit_factor') if backtest_results else None,
            True
        ))
        
        logger.info(f"✓ Strategy saved: {strategy['name']}")
    
    def recommend_strategy(
        self,
        market_regime: str,
        time_of_day: str
    ) -> Dict:
        """
        Recommend best strategy for current conditions
        """
        query = """
            SELECT 
                sl.*,
                AVG(msp.performance_score) as avg_performance
            FROM strategy_library sl
            LEFT JOIN model_strategy_performance msp ON sl.strategy_id = msp.strategy_id
            WHERE sl.is_active = TRUE
            AND sl.market_regime = %s
            AND (msp.time_of_day = %s OR msp.time_of_day IS NULL)
            GROUP BY sl.strategy_id
            ORDER BY sl.win_rate DESC, avg_performance DESC NULLS LAST
            LIMIT 1
        """
        
        result = self.db.execute_query(query, (market_regime, time_of_day))
        
        if not result:
            logger.warning(f"No strategy found for {market_regime}, {time_of_day}")
            return None
        
        strategy_data = result[0]
        
        return {
            'strategy_id': strategy_data['strategy_id'],
            'name': strategy_data['strategy_name'],
            'type': strategy_data['strategy_type'],
            'win_rate': float(strategy_data['win_rate'] or 0),
            'entry_rules': strategy_data['entry_rules'],
            'exit_rules': strategy_data['exit_rules']
        }


def main():
    """Generate and backtest strategies"""
    generator = StrategyGenerator()
    
    # Generate new strategies
    for strategy_type in ['momentum', 'mean_reversion', 'breakout']:
        for regime in ['trending', 'ranging']:
            strategy = generator.generate_new_strategy(strategy_type, regime)
            
            # Backtest
            end_date = datetime.now()
            start_date = end_date - timedelta(days=30)
            
            results = generator.backtest_strategy(strategy, start_date, end_date)
            
            if results['status'] == 'success':
                generator.save_strategy_to_db(strategy, results)
                print(f"\n✓ {strategy['name']}")
                print(f"  Win Rate: {results['win_rate']:.2%}")
                print(f"  Total P&L: {results['total_pnl']:.2f}%")
                print(f"  Profit Factor: {results['profit_factor']:.2f}")


if __name__ == "__main__":
    main()