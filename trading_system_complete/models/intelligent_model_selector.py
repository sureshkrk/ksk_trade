"""
Intelligent Model Selector
Selects the best model based on:
- Time of day
- Market regime
- Volatility level
- Recent performance
- Historical accuracy in similar conditions
"""

import pandas as pd
import numpy as np
from datetime import datetime, time as dt_time
from typing import Dict, Tuple
from loguru import logger
import joblib
import sys

sys.path.insert(0, '..')
from utils.database import db


class IntelligentModelSelector:
    """
    Dynamically selects the best model for current market conditions
    """
    
    def __init__(self):
        self.db = db
        self.models = {}
        self.load_all_models()
        
        # Time-based preferences (learned from backtests)
        self.time_preferences = {
            'morning': ['xgboost', 'ensemble'],      # 9:15 - 11:00
            'midday': ['lightgbm', 'random_forest'], # 11:00 - 14:00
            'afternoon': ['ensemble', 'xgboost'],    # 14:00 - 15:30
        }
        
        # Market condition preferences
        self.regime_preferences = {
            'trending_up': ['xgboost', 'lstm'],
            'trending_down': ['lightgbm', 'lstm'],
            'ranging': ['random_forest', 'ensemble'],
            'high_volatility': ['ensemble', 'xgboost'],
            'low_volatility': ['lightgbm', 'random_forest']
        }
    
    def load_all_models(self):
        """Load all trained models"""
        logger.info("Loading all models...")
        
        try:
            # Load traditional ML models
            for model_name in ['xgboost', 'lightgbm', 'random_forest', 'ensemble']:
                model_data = joblib.load(f'models/{model_name}_model.pkl')
                self.models[model_name] = {
                    'model': model_data['model'],
                    'scaler': model_data['scaler'],
                    'features': model_data['feature_columns'],
                    'metrics': model_data['metrics']
                }
                logger.info(f"✓ Loaded {model_name}")
            
            # Load LSTM
            from tensorflow import keras
            lstm_model = keras.models.load_model('models/lstm_model.h5')
            lstm_metadata = joblib.load('models/lstm_metadata.pkl')
            
            self.models['lstm'] = {
                'model': lstm_model,
                'scaler': lstm_metadata['scaler'],
                'features': lstm_metadata['feature_columns'],
                'metrics': lstm_metadata['metrics']
            }
            logger.info("✓ Loaded lstm")
            
        except Exception as e:
            logger.error(f"Error loading models: {e}")
            raise
    
    def get_time_of_day(self) -> str:
        """Determine current time segment"""
        now = datetime.now().time()
        
        if dt_time(9, 15) <= now < dt_time(11, 0):
            return 'morning'
        elif dt_time(11, 0) <= now < dt_time(14, 0):
            return 'midday'
        elif dt_time(14, 0) <= now <= dt_time(15, 30):
            return 'afternoon'
        else:
            return 'closed'
    
    def get_market_condition(self, features: pd.DataFrame) -> str:
        """Determine current market condition from features"""
        try:
            # Extract key indicators
            trend_strength = features['trend_strength_score'].values[0]
            volatility_percentile = features['volatility_percentile'].values[0]
            close_price = features['close_price'].values[0]
            ema_20 = features['ema_20'].values[0]
            
            # Determine regime
            if trend_strength > 60:
                if close_price > ema_20:
                    condition = 'trending_up'
                else:
                    condition = 'trending_down'
            else:
                condition = 'ranging'
            
            # Check volatility
            if volatility_percentile > 75:
                condition = 'high_volatility'
            elif volatility_percentile < 25:
                condition = 'low_volatility'
            
            return condition
            
        except Exception as e:
            logger.warning(f"Error determining market condition: {e}")
            return 'ranging'
    
    def get_recent_model_performance(self, days: int = 7) -> Dict:
        """Get recent performance of each model"""
        query = f"""
            SELECT 
                mr.model_type,
                AVG(mpl.accuracy) as avg_accuracy,
                AVG(mpl.win_rate) as avg_win_rate,
                COUNT(*) as predictions_count
            FROM model_performance_log mpl
            JOIN model_registry mr ON mpl.model_id = mr.model_id
            WHERE mpl.prediction_date >= CURRENT_DATE - INTERVAL '{days} days'
            GROUP BY mr.model_type
            ORDER BY avg_accuracy DESC
        """
        
        results = self.db.execute_query(query)
        
        performance = {}
        for row in results:
            performance[row['model_type']] = {
                'accuracy': float(row['avg_accuracy'] or 0),
                'win_rate': float(row['avg_win_rate'] or 0),
                'count': int(row['predictions_count'] or 0)
            }
        
        return performance
    
    def get_model_performance_in_condition(
        self,
        time_of_day: str,
        market_condition: str
    ) -> Dict:
        """Get model performance in specific conditions"""
        query = """
            SELECT 
                mr.model_type,
                AVG(msp.performance_score) as avg_score,
                AVG(msp.win_rate) as win_rate,
                COUNT(*) as sample_count
            FROM model_strategy_performance msp
            JOIN model_registry mr ON msp.model_id = mr.model_id
            WHERE msp.time_of_day = %s
            AND msp.market_condition = %s
            GROUP BY mr.model_type
            ORDER BY avg_score DESC
        """
        
        results = self.db.execute_query(query, (time_of_day, market_condition))
        
        performance = {}
        for row in results:
            performance[row['model_type']] = {
                'score': float(row['avg_score'] or 0),
                'win_rate': float(row['win_rate'] or 0),
                'samples': int(row['sample_count'] or 0)
            }
        
        return performance
    
    def calculate_model_scores(
        self,
        time_of_day: str,
        market_condition: str,
        recent_performance: Dict,
        condition_performance: Dict
    ) -> Dict:
        """Calculate weighted score for each model"""
        scores = {}
        
        for model_name in self.models.keys():
            score = 0
            reasons = []
            
            # 1. Base score from training metrics (weight: 0.2)
            base_accuracy = self.models[model_name]['metrics']['test_accuracy']
            score += base_accuracy * 0.2
            reasons.append(f"Base accuracy: {base_accuracy:.3f}")
            
            # 2. Recent performance (weight: 0.3)
            if model_name in recent_performance:
                recent_acc = recent_performance[model_name]['accuracy']
                score += recent_acc * 0.3
                reasons.append(f"Recent 7d: {recent_acc:.3f}")
            
            # 3. Performance in current conditions (weight: 0.3)
            if model_name in condition_performance:
                condition_score = condition_performance[model_name]['score']
                score += condition_score * 0.3
                reasons.append(f"Condition perf: {condition_score:.3f}")
            
            # 4. Time preference bonus (weight: 0.1)
            if model_name in self.time_preferences.get(time_of_day, []):
                time_bonus = 0.1
                score += time_bonus
                reasons.append(f"Time bonus: +{time_bonus:.3f}")
            
            # 5. Market regime preference bonus (weight: 0.1)
            if model_name in self.regime_preferences.get(market_condition, []):
                regime_bonus = 0.1
                score += regime_bonus
                reasons.append(f"Regime bonus: +{regime_bonus:.3f}")
            
            scores[model_name] = {
                'total_score': score,
                'reasons': reasons
            }
        
        return scores
    
    def select_best_model(
        self,
        features: pd.DataFrame
    ) -> Tuple[str, float, str]:
        """
        Select the best model for current conditions
        
        Returns:
            (model_name, confidence_score, reason)
        """
        # Get current conditions
        time_of_day = self.get_time_of_day()
        market_condition = self.get_market_condition(features)
        
        logger.info(f"Selecting model for: {time_of_day}, {market_condition}")
        
        # Get performance data
        recent_performance = self.get_recent_model_performance(days=7)
        condition_performance = self.get_model_performance_in_condition(
            time_of_day, market_condition
        )
        
        # Calculate scores
        model_scores = self.calculate_model_scores(
            time_of_day,
            market_condition,
            recent_performance,
            condition_performance
        )
        
        # Select best model
        best_model = max(model_scores.items(), key=lambda x: x[1]['total_score'])
        model_name = best_model[0]
        score_data = best_model[1]
        
        confidence = score_data['total_score']
        reason = f"Selected {model_name.upper()} (Score: {confidence:.3f}) - " + \
                 "; ".join(score_data['reasons'][:3])
        
        logger.info(f"✓ {reason}")
        
        return model_name, confidence, reason
    
    def get_all_model_predictions(
        self,
        features: pd.DataFrame
    ) -> Dict:
        """
        Get predictions from ALL models
        Returns dict with each model's prediction and confidence
        """
        predictions = {}
        
        # Prepare features
        feature_cols = self.models['xgboost']['features']
        X = features[feature_cols].values
        
        for model_name in ['xgboost', 'lightgbm', 'random_forest', 'ensemble']:
            try:
                model_data = self.models[model_name]
                X_scaled = model_data['scaler'].transform(X)
                
                pred = model_data['model'].predict(X_scaled)[0]
                proba = model_data['model'].predict_proba(X_scaled)[0]
                
                predictions[model_name] = {
                    'prediction': 'BUY' if pred == 1 else 'HOLD',
                    'confidence': float(max(proba))
                }
            except Exception as e:
                logger.error(f"Error in {model_name} prediction: {e}")
                predictions[model_name] = {
                    'prediction': 'HOLD',
                    'confidence': 0.0
                }
        
        # LSTM prediction
        try:
            X_scaled = self.models['lstm']['scaler'].transform(X)
            X_reshaped = X_scaled.reshape((X_scaled.shape[0], 1, X_scaled.shape[1]))
            
            lstm_proba = self.models['lstm']['model'].predict(X_reshaped, verbose=0)[0][0]
            predictions['lstm'] = {
                'prediction': 'BUY' if lstm_proba > 0.5 else 'HOLD',
                'confidence': float(lstm_proba if lstm_proba > 0.5 else 1 - lstm_proba)
            }
        except Exception as e:
            logger.error(f"Error in LSTM prediction: {e}")
            predictions['lstm'] = {
                'prediction': 'HOLD',
                'confidence': 0.0
            }
        
        return predictions
    
    def make_final_prediction(
        self,
        features: pd.DataFrame
    ) -> Dict:
        """
        Make final prediction using best model
        
        Returns:
            {
                'selected_model': str,
                'prediction': str,
                'confidence': float,
                'reason': str,
                'all_predictions': dict
            }
        """
        # Get all predictions
        all_predictions = self.get_all_model_predictions(features)
        
        # Select best model
        best_model_name, model_confidence, reason = self.select_best_model(features)
        
        # Use best model's prediction
        final_prediction = all_predictions[best_model_name]
        
        return {
            'selected_model': best_model_name,
            'prediction': final_prediction['prediction'],
            'confidence': final_prediction['confidence'],
            'model_selection_confidence': model_confidence,
            'reason': reason,
            'all_predictions': all_predictions
        }


if __name__ == "__main__":
    # Test model selector
    selector = IntelligentModelSelector()
    
    # Create dummy features for testing
    query = "SELECT * FROM master_trading_feature_table ORDER BY candle_time DESC LIMIT 1"
    features = db.read_sql(query)
    
    if not features.empty:
        result = selector.make_final_prediction(features)
        print(f"\n✓ Selected Model: {result['selected_model']}")
        print(f"✓ Prediction: {result['prediction']}")
        print(f"✓ Confidence: {result['confidence']:.2%}")
        print(f"✓ Reason: {result['reason']}")