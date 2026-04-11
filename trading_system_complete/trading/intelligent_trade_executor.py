"""
Intelligent Trade Executor
Handles PRE-TRADE, DURING-TRADE, and POST-TRADE analysis
Integrates with LLM for mismatch detection and learning
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from typing import Dict, Optional, Tuple
from loguru import logger
import json
import sys
import time

sys.path.insert(0, '..')
from utils.database import db
from models.intelligent_model_selector import IntelligentModelSelector
from strategies.strategy_generator import StrategyGenerator
from analysis.error_analyzer import ErrorAnalyzer


class IntelligentTradeExecutor:
    """
    Complete trade execution with comprehensive analysis
    """
    
    def __init__(self):
        self.db = db
        self.model_selector = IntelligentModelSelector()
        self.strategy_generator = StrategyGenerator()
        self.error_analyzer = ErrorAnalyzer()
        
        # Active trades monitoring
        self.active_trades = {}
    
    def pre_trade_analysis(self, candle_time: datetime, features: pd.DataFrame) -> Dict:
        """
        STAGE 1: PRE-TRADE ANALYSIS
        Complete analysis BEFORE making trade decision
        """
        logger.info("=" * 80)
        logger.info("PRE-TRADE ANALYSIS STARTING")
        logger.info("=" * 80)
        
        analysis = {
            'analysis_time': datetime.now(),
            'candle_time': candle_time,
            'decision_made': 'HOLD',
            'skip_reason': None
        }
        
        # Extract current market conditions
        nifty_price = features['close_price'].iloc[0]
        gap_type = features['gap_type'].iloc[0] if 'gap_type' in features.columns else 'no_gap'
        gap_percentage = features['gap_percentage'].iloc[0] if 'gap_percentage' in features.columns else 0
        market_regime = features['market_regime'].iloc[0] if 'market_regime' in features.columns else 'unknown'
        time_of_day = self._get_time_of_day()
        
        analysis.update({
            'nifty_price': nifty_price,
            'gap_type': gap_type,
            'gap_percentage': float(gap_percentage),
            'market_regime': market_regime,
            'time_of_day': time_of_day
        })
        
        logger.info(f"Market: {nifty_price:.2f}, Gap: {gap_type} ({gap_percentage:.2f}%), Regime: {market_regime}")
        
        # Check if it's a good time to trade
        trade_checks = self._check_trading_conditions(features, time_of_day, market_regime)
        
        if not trade_checks['can_trade']:
            analysis['decision_made'] = 'SKIP'
            analysis['skip_reason'] = trade_checks['reason']
            logger.warning(f"⚠️ SKIP TRADE: {trade_checks['reason']}")
            self._save_pre_trade_analysis(analysis)
            return analysis
        
        # Get ALL model predictions
        all_predictions = self.model_selector.get_all_model_predictions(features)
        analysis['all_predictions'] = all_predictions
        
        logger.info("Model Predictions:")
        for model, pred in all_predictions.items():
            logger.info(f"  {model}: {pred['prediction']} ({pred['confidence']:.2%})")
        
        # Select best model for current conditions
        best_model_result = self.model_selector.make_final_prediction(features)
        
        analysis.update({
            'selected_model': best_model_result['selected_model'],
            'model_selection_reason': best_model_result['reason'],
            'model_confidence': best_model_result['confidence']
        })
        
        logger.info(f"✓ Selected Model: {best_model_result['selected_model']} (Confidence: {best_model_result['confidence']:.2%})")
        
        # Select best strategy for current conditions
        selected_strategy = self.strategy_generator.recommend_strategy(
            market_regime=market_regime,
            time_of_day=time_of_day
        )
        
        if selected_strategy:
            analysis.update({
                'selected_strategy': selected_strategy['name'],
                'strategy_selection_reason': f"Best for {market_regime} during {time_of_day}",
                'strategy_win_rate': selected_strategy['win_rate']
            })
            logger.info(f"✓ Selected Strategy: {selected_strategy['name']} (Win Rate: {selected_strategy['win_rate']:.2%})")
        else:
            analysis['decision_made'] = 'SKIP'
            analysis['skip_reason'] = 'No suitable strategy found'
            logger.warning("⚠️ No suitable strategy found")
            self._save_pre_trade_analysis(analysis)
            return analysis
        
        # Make final trade decision
        final_signal = best_model_result['prediction']
        final_confidence = best_model_result['confidence']
        
        # Check confidence threshold
        min_confidence = 0.70  # 70% minimum
        if final_confidence < min_confidence:
            analysis['decision_made'] = 'SKIP'
            analysis['skip_reason'] = f'Confidence too low ({final_confidence:.2%} < {min_confidence:.2%})'
            logger.warning(f"⚠️ Confidence too low: {final_confidence:.2%}")
            self._save_pre_trade_analysis(analysis)
            return analysis
        
        # Calculate entry, stop loss, target
        entry_price = nifty_price
        atr = features['atr_14'].iloc[0] if 'atr_14' in features.columns else nifty_price * 0.01
        
        if final_signal == 'BUY':
            stop_loss = entry_price - (2 * atr)
            target = entry_price + (3 * atr)
        else:
            # For HOLD or other signals
            analysis['decision_made'] = 'HOLD'
            self._save_pre_trade_analysis(analysis)
            return analysis
        
        risk_reward = (target - entry_price) / (entry_price - stop_loss)
        
        analysis.update({
            'trade_signal': final_signal,
            'signal_confidence': final_confidence,
            'recommended_entry': entry_price,
            'recommended_stop_loss': stop_loss,
            'recommended_target': target,
            'risk_reward_ratio': risk_reward,
            'decision_made': 'EXECUTE'
        })
        
        # Save complete features snapshot
        analysis['all_features'] = features.to_dict('records')[0]
        
        # Save pre-trade analysis
        analysis_id = self._save_pre_trade_analysis(analysis)
        analysis['pre_trade_analysis_id'] = analysis_id
        
        logger.info("=" * 80)
        logger.info(f"✓ PRE-TRADE ANALYSIS COMPLETE")
        logger.info(f"Decision: {analysis['decision_made']}")
        logger.info(f"Signal: {final_signal} @ {entry_price:.2f}")
        logger.info(f"SL: {stop_loss:.2f}, Target: {target:.2f}, R:R = {risk_reward:.2f}")
        logger.info("=" * 80)
        
        return analysis
    
    def _check_trading_conditions(self, features: pd.DataFrame, time_of_day: str, market_regime: str) -> Dict:
        """Check if conditions are favorable for trading"""
        
        # Check market hours
        now = datetime.now().time()
        if now < datetime.strptime("09:15", "%H:%M").time() or now > datetime.strptime("15:30", "%H:%M").time():
            return {'can_trade': False, 'reason': 'Market closed'}
        
        # Check volatility
        if 'vix_index' in features.columns:
            vix = features['vix_index'].iloc[0]
            if vix > 30:
                return {'can_trade': False, 'reason': f'VIX too high ({vix:.2f})'}
        
        # Check if in support/resistance zone (risky)
        if 'in_resistance_zone' in features.columns and features['in_resistance_zone'].iloc[0]:
            return {'can_trade': False, 'reason': 'Price in resistance zone'}
        
        # Check liquidity
        if 'liquidity_score' in features.columns:
            liquidity = features['liquidity_score'].iloc[0]
            if liquidity < 50:
                return {'can_trade': False, 'reason': f'Low liquidity ({liquidity:.0f})'}
        
        # Check if it's lunch time (low volume)
        if time_of_day == 'lunch':
            return {'can_trade': False, 'reason': 'Lunch time - low volume'}
        
        return {'can_trade': True, 'reason': None}
    
    def _get_time_of_day(self) -> str:
        """Determine current time slot"""
        now = datetime.now().time()
        
        if datetime.strptime("09:15", "%H:%M").time() <= now < datetime.strptime("10:30", "%H:%M").time():
            return 'morning'
        elif datetime.strptime("10:30", "%H:%M").time() <= now < datetime.strptime("12:30", "%H:%M").time():
            return 'midday'
        elif datetime.strptime("12:30", "%H:%M").time() <= now < datetime.strptime("14:00", "%H:%M").time():
            return 'lunch'
        elif datetime.strptime("14:00", "%H:%M").time() <= now <= datetime.strptime("15:30", "%H:%M").time():
            return 'afternoon'
        else:
            return 'closed'
    
    def _save_pre_trade_analysis(self, analysis: Dict) -> int:
        """Save pre-trade analysis to database"""
        
        query = """
            INSERT INTO pre_trade_analysis
            (candle_time, nifty_price, gap_type, gap_percentage, market_regime, time_of_day,
             selected_model, model_selection_reason, model_confidence,
             selected_strategy, strategy_selection_reason, strategy_win_rate,
             trade_signal, signal_confidence, recommended_entry, recommended_stop_loss,
             recommended_target, risk_reward_ratio, decision_made, skip_reason, all_features)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING analysis_id
        """
        
        result = self.db.execute_query(query, (
            analysis.get('candle_time'),
            analysis.get('nifty_price'),
            analysis.get('gap_type'),
            analysis.get('gap_percentage'),
            analysis.get('market_regime'),
            analysis.get('time_of_day'),
            analysis.get('selected_model'),
            analysis.get('model_selection_reason'),
            analysis.get('model_confidence'),
            analysis.get('selected_strategy'),
            analysis.get('strategy_selection_reason'),
            analysis.get('strategy_win_rate'),
            analysis.get('trade_signal'),
            analysis.get('signal_confidence'),
            analysis.get('recommended_entry'),
            analysis.get('recommended_stop_loss'),
            analysis.get('recommended_target'),
            analysis.get('risk_reward_ratio'),
            analysis.get('decision_made'),
            analysis.get('skip_reason'),
            json.dumps(analysis.get('all_features', {}))
        ))
        
        return result[0]['analysis_id'] if result else None
    
    def execute_trade(self, analysis: Dict) -> Optional[int]:
        """
        EXECUTE TRADE based on pre-trade analysis
        """
        if analysis['decision_made'] != 'EXECUTE':
            return None
        
        logger.info("🚀 EXECUTING TRADE...")
        
        # Execute trade (paper or live)
        trade_id = self._place_order(
            signal=analysis['trade_signal'],
            entry=analysis['recommended_entry'],
            stop_loss=analysis['recommended_stop_loss'],
            target=analysis['recommended_target'],
            strategy=analysis['selected_strategy'],
            model=analysis['selected_model'],
            confidence=analysis['signal_confidence']
        )
        
        if trade_id:
            # Start monitoring this trade
            self.active_trades[trade_id] = {
                'pre_trade_analysis_id': analysis.get('pre_trade_analysis_id'),
                'entry_time': datetime.now(),
                'entry_price': analysis['recommended_entry'],
                'stop_loss': analysis['recommended_stop_loss'],
                'target': analysis['recommended_target'],
                'features_at_entry': analysis['all_features']
            }
            
            logger.info(f"✓ Trade executed: ID {trade_id}")
        
        return trade_id
    
    def _place_order(self, signal, entry, stop_loss, target, strategy, model, confidence) -> int:
        """Place actual order (paper or live)"""
        
        # Insert into trade_execution_log
        query = """
            INSERT INTO trade_execution_log
            (trade_time, strategy_name, model_used, trade_direction, 
             entry_price, stop_loss, target_price, confidence_score, trade_status)
            VALUES (CURRENT_TIMESTAMP, %s, %s, %s, %s, %s, %s, %s, 'OPEN')
            RETURNING trade_id
        """
        
        result = self.db.execute_query(query, (
            strategy, model, signal, entry, stop_loss, target, confidence
        ))
        
        return result[0]['trade_id'] if result else None
    
    def monitor_active_trades(self, current_features: pd.DataFrame):
        """
        STAGE 2: DURING-TRADE MONITORING
        Monitor all active trades in real-time
        """
        if not self.active_trades:
            return
        
        logger.info(f"📊 Monitoring {len(self.active_trades)} active trades...")
        
        current_price = current_features['close_price'].iloc[0]
        current_time = datetime.now()
        
        for trade_id, trade_data in list(self.active_trades.items()):
            # Calculate metrics
            entry_price = trade_data['entry_price']
            entry_time = trade_data['entry_time']
            seconds_in_trade = (current_time - entry_time).seconds
            
            current_pnl = current_price - entry_price
            current_pnl_percent = (current_pnl / entry_price) * 100
            
            # Check for unexpected behavior
            market_regime_now = current_features['market_regime'].iloc[0] if 'market_regime' in current_features.columns else 'unknown'
            features_at_entry = trade_data['features_at_entry']
            market_regime_at_entry = features_at_entry.get('market_regime', 'unknown')
            regime_changed = market_regime_now != market_regime_at_entry
            
            # Save monitoring data
            self._save_during_trade_monitoring({
                'trade_id': trade_id,
                'pre_trade_analysis_id': trade_data['pre_trade_analysis_id'],
                'entry_time': entry_time,
                'current_time': current_time,
                'seconds_in_trade': seconds_in_trade,
                'entry_price': entry_price,
                'current_price': current_price,
                'current_pnl': current_pnl,
                'current_pnl_percent': current_pnl_percent,
                'stop_loss': trade_data['stop_loss'],
                'target': trade_data['target'],
                'market_regime_at_entry': market_regime_at_entry,
                'market_regime_now': market_regime_now,
                'regime_changed': regime_changed,
                'current_features': current_features.to_dict('records')[0]
            })
            
            # Check exit conditions
            stop_loss_hit = current_price <= trade_data['stop_loss']
            target_hit = current_price >= trade_data['target']
            time_exit = seconds_in_trade > (60 * 60)  # 60 minutes
            
            if stop_loss_hit or target_hit or time_exit:
                exit_reason = 'stop_loss' if stop_loss_hit else ('target' if target_hit else 'time_exit')
                self._exit_trade(trade_id, current_price, exit_reason)
                del self.active_trades[trade_id]
                logger.info(f"✓ Trade {trade_id} closed: {exit_reason}")
    
    def _save_during_trade_monitoring(self, monitoring_data: Dict):
        """Save during-trade monitoring data"""
        
        query = """
            INSERT INTO during_trade_monitoring
            (trade_id, pre_trade_analysis_id, entry_time, current_time, seconds_in_trade,
             entry_price, current_price, current_pnl, current_pnl_percent,
             stop_loss, target, market_regime_at_entry, market_regime_now, regime_changed,
             current_features)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """
        
        self.db.execute_update(query, (
            monitoring_data['trade_id'],
            monitoring_data['pre_trade_analysis_id'],
            monitoring_data['entry_time'],
            monitoring_data['current_time'],
            monitoring_data['seconds_in_trade'],
            monitoring_data['entry_price'],
            monitoring_data['current_price'],
            monitoring_data['current_pnl'],
            monitoring_data['current_pnl_percent'],
            monitoring_data['stop_loss'],
            monitoring_data['target'],
            monitoring_data['market_regime_at_entry'],
            monitoring_data['market_regime_now'],
            monitoring_data['regime_changed'],
            json.dumps(monitoring_data['current_features'])
        ))
    
    def _exit_trade(self, trade_id: int, exit_price: float, exit_reason: str):
        """Exit trade and update database"""
        
        query = """
            UPDATE trade_execution_log
            SET exit_price = %s,
                exit_time = CURRENT_TIMESTAMP,
                pnl_points = %s - entry_price,
                pnl_percent = ((%s - entry_price) / entry_price) * 100,
                trade_status = 'CLOSED',
                exit_reason = %s
            WHERE trade_id = %s
        """
        
        self.db.execute_update(query, (exit_price, exit_price, exit_price, exit_reason, trade_id))
    
    def post_trade_analysis(self, trade_id: int):
        """
        STAGE 3: POST-TRADE MISMATCH ANALYSIS
        Analyze if prediction matched reality
        """
        logger.info("=" * 80)
        logger.info(f"POST-TRADE ANALYSIS: Trade #{trade_id}")
        logger.info("=" * 80)
        
        # Get trade details
        trade_query = """
            SELECT tel.*, pta.*
            FROM trade_execution_log tel
            JOIN pre_trade_analysis pta ON tel.trade_id = %s
            WHERE tel.trade_id = %s
        """
        
        trade_result = self.db.execute_query(trade_query, (trade_id, trade_id))
        
        if not trade_result:
            logger.error(f"Trade {trade_id} not found")
            return
        
        trade = trade_result[0]
        
        # Determine if prediction matched
        predicted_direction = trade['trade_signal']
        actual_pnl = float(trade['pnl_points'])
        
        if predicted_direction == 'BUY' and actual_pnl > 0:
            outcome_matched = True
            actual_outcome = 'PROFIT'
            mismatch_type = None
        elif predicted_direction == 'BUY' and actual_pnl <= 0:
            outcome_matched = False
            actual_outcome = 'LOSS'
            mismatch_type = 'false_positive'
        else:
            outcome_matched = True
            actual_outcome = 'NEUTRAL'
            mismatch_type = None
        
        if not outcome_matched:
            logger.warning(f"⚠️ MISMATCH DETECTED: Predicted {predicted_direction}, Got {actual_outcome}")
            
            # Detailed mismatch analysis
            mismatch_data = {
                'trade_id': trade_id,
                'pre_trade_analysis_id': trade['analysis_id'],
                'mismatch_type': mismatch_type,
                'predicted_direction': predicted_direction,
                'predicted_confidence': float(trade['signal_confidence']),
                'actual_outcome': actual_outcome,
                'actual_pnl': actual_pnl,
                'outcome_matched': outcome_matched
            }
            
            # Save mismatch
            mismatch_id = self._save_post_trade_mismatch(mismatch_data)
            
            # Analyze with LLM
            logger.info("🤖 Analyzing mismatch with LLM...")
            self.error_analyzer.analyze_error_with_llm(mismatch_id)
            
        else:
            logger.info(f"✓ Prediction MATCHED: {predicted_direction} → {actual_outcome}")
        
        logger.info("=" * 80)
    
    def _save_post_trade_mismatch(self, mismatch_data: Dict) -> int:
        """Save post-trade mismatch analysis"""
        
        query = """
            INSERT INTO post_trade_mismatch_analysis
            (trade_id, pre_trade_analysis_id, mismatch_type, predicted_direction,
             predicted_confidence, actual_outcome, outcome_matched, actual_pnl)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING mismatch_id
        """
        
        result = self.db.execute_query(query, (
            mismatch_data['trade_id'],
            mismatch_data['pre_trade_analysis_id'],
            mismatch_data['mismatch_type'],
            mismatch_data['predicted_direction'],
            mismatch_data['predicted_confidence'],
            mismatch_data['actual_outcome'],
            mismatch_data['outcome_matched'],
            mismatch_data['actual_pnl']
        ))
        
        return result[0]['mismatch_id'] if result else None


if __name__ == "__main__":
    # Test executor
    executor = IntelligentTradeExecutor()
    
    # Get latest features
    query = "SELECT * FROM master_trading_feature_table ORDER BY candle_time DESC LIMIT 1"
    features = db.read_sql(query)
    
    if not features.empty:
        # Run pre-trade analysis
        analysis = executor.pre_trade_analysis(
            candle_time=features['candle_time'].iloc[0],
            features=features
        )
        
        print(f"\nDecision: {analysis['decision_made']}")
        if analysis['decision_made'] == 'EXECUTE':
            print(f"Signal: {analysis['trade_signal']}")
            print(f"Confidence: {analysis['signal_confidence']:.2%}")