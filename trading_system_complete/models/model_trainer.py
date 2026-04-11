"""
ML Model Trainer
Train trading models using master_trading_feature_table data
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from sklearn.model_selection import train_test_split, TimeSeriesSplit
from sklearn.preprocessing import StandardScaler
from sklearn.ensemble import RandomForestClassifier, GradientBoostingClassifier
import xgboost as xgb
import lightgbm as lgb
import joblib
from loguru import logger
import sys

# Add parent directory to path
sys.path.insert(0, '..')
from utils.database import db


class TradingModelTrainer:
    """
    Train ML models for trading signal generation
    """
    
    def __init__(self):
        self.db = db
        self.scaler = StandardScaler()
        self.model = None
        self.feature_columns = []
        self.target_column = 'trade_outcome'  # 1 = profitable, 0 = loss
    
    def load_training_data(
        self,
        days_back: int = 30,
        min_confidence: float = 0.0
    ) -> pd.DataFrame:
        """
        Load data from master_trading_feature_table
        
        Args:
            days_back: How many days of data to load
            min_confidence: Minimum confidence threshold
            
        Returns:
            DataFrame with features and target
        """
        logger.info(f"Loading training data for last {days_back} days...")
        
        query = f"""
            SELECT *
            FROM master_trading_feature_table
            WHERE candle_time >= CURRENT_DATE - INTERVAL '{days_back} days'
            AND candle_time < CURRENT_DATE
            ORDER BY candle_time ASC
        """
        
        df = self.db.read_sql(query)
        
        if df.empty:
            logger.error("No training data found!")
            return pd.DataFrame()
        
        logger.info(f"Loaded {len(df)} records with {len(df.columns)} features")
        return df
    
    def prepare_features_and_target(self, df: pd.DataFrame) -> tuple:
        """
        Prepare features and create target variable
        
        Target Creation Logic:
        - Look ahead 15-30 minutes
        - If price moves > 0.5% in favorable direction = 1 (profitable)
        - Otherwise = 0 (unprofitable)
        """
        logger.info("Preparing features and target...")
        
        # Create target variable (future returns)
        df = df.sort_values('candle_time')
        
        # Forward-looking returns (next 5 candles = 15 minutes)
        df['future_return'] = df['close_price'].shift(-5) / df['close_price'] - 1
        
        # Binary target: 1 if profitable move (>0.5%), 0 otherwise
        df['target'] = (df['future_return'].abs() > 0.005).astype(int)
        
        # Define feature columns (exclude non-features)
        exclude_cols = [
            'candle_time', 'trade_outcome', 'pnl_points', 'pnl_percent',
            'prediction_correct', 'error_type', 'future_return', 'target',
            'trade_id', 'order_id', 'exit_price', 'entry_price',
            'id',           # auto-increment: leaks temporal order
            'candle_id',    # same issue
        ]
        
        feature_cols = [col for col in df.columns if col not in exclude_cols]
        
        # Select only numeric columns
        numeric_cols = df[feature_cols].select_dtypes(include=[np.number]).columns.tolist()
        
        # Handle missing values
        df[numeric_cols] = df[numeric_cols].fillna(df[numeric_cols].median())
        
        # Remove rows with NaN target
        df = df.dropna(subset=['target'])
        
        logger.info(f"Using {len(numeric_cols)} numeric features")
        logger.info(f"Training samples: {len(df)}")
        logger.info(f"Target distribution: {df['target'].value_counts().to_dict()}")
        
        self.feature_columns = numeric_cols
        
        X = df[numeric_cols]
        y = df['target']
        
        return X, y, df['candle_time']
    
    def train_model(
        self,
        X: pd.DataFrame,
        y: pd.Series,
        model_type: str = 'xgboost'
    ):
        """
        Train ML model
        
        Args:
            X: Feature matrix
            y: Target vector
            model_type: 'xgboost', 'lightgbm', 'random_forest', 'gradient_boost'
        """
        logger.info(f"Training {model_type} model...")
        
        # Time series split (preserve temporal order)
        tscv = TimeSeriesSplit(n_splits=5)
        
        # Scale features
        X_scaled = self.scaler.fit_transform(X)
        
        # Train-test split (last 20% for testing)
        split_idx = int(len(X) * 0.8)
        X_train = X_scaled[:split_idx]
        X_test = X_scaled[split_idx:]
        y_train = y[:split_idx]
        y_test = y[split_idx:]
        
        # Initialize model based on type
        if model_type == 'xgboost':
            # scale_pos_weight balances class imbalance (n_neg / n_pos)
            neg  = int((y == 0).sum())
            pos  = int((y == 1).sum())
            spw  = round(neg / max(pos, 1), 2)
            self.model = xgb.XGBClassifier(
                n_estimators=200,
                max_depth=5,
                learning_rate=0.05,
                subsample=0.8,
                colsample_bytree=0.8,
                random_state=42,
                eval_metric='logloss',
                scale_pos_weight=spw,   # combat class imbalance
            )
            logger.info(f"XGBoost scale_pos_weight={spw} (neg={neg}, pos={pos})")
        elif model_type == 'lightgbm':
            neg  = int((y == 0).sum())
            pos  = int((y == 1).sum())
            self.model = lgb.LGBMClassifier(
                n_estimators=200,
                max_depth=5,
                learning_rate=0.05,
                subsample=0.8,
                random_state=42,
                class_weight='balanced',
            )
        elif model_type == 'random_forest':
            self.model = RandomForestClassifier(
                n_estimators=200,
                max_depth=10,
                min_samples_split=20,
                random_state=42,
                class_weight='balanced',
            )
        elif model_type == 'gradient_boost':
            self.model = GradientBoostingClassifier(
                n_estimators=200,
                max_depth=5,
                learning_rate=0.05,
                random_state=42,
            )
        else:
            raise ValueError(f"Unknown model type: {model_type}")
        
        # Train model
        self.model.fit(X_train, y_train)
        
        # Evaluate
        train_score = self.model.score(X_train, y_train)
        test_score = self.model.score(X_test, y_test)
        
        logger.info(f"Training accuracy: {train_score:.4f}")
        logger.info(f"Testing accuracy: {test_score:.4f}")
        
        # Feature importance
        if hasattr(self.model, 'feature_importances_'):
            feature_importance = pd.DataFrame({
                'feature': self.feature_columns,
                'importance': self.model.feature_importances_
            }).sort_values('importance', ascending=False)
            
            logger.info("Top 10 most important features:")
            for idx, row in feature_importance.head(10).iterrows():
                logger.info(f"  {row['feature']}: {row['importance']:.4f}")
    
    def save_model(self, filepath: str = 'models/trading_model.pkl'):
        """Save trained model"""
        model_data = {
            'model': self.model,
            'scaler': self.scaler,
            'feature_columns': self.feature_columns
        }
        joblib.dump(model_data, filepath)
        logger.info(f"Model saved to {filepath}")
    
    def load_model(self, filepath: str = 'models/trading_model.pkl'):
        """Load trained model"""
        model_data = joblib.load(filepath)
        self.model = model_data['model']
        self.scaler = model_data['scaler']
        self.feature_columns = model_data['feature_columns']
        logger.info(f"Model loaded from {filepath}")
    
    def predict(self, features: pd.DataFrame) -> tuple:
        """
        Make prediction on new data
        
        Returns:
            (prediction, probability)
        """
        if self.model is None:
            raise ValueError("No model loaded!")
        
        # Ensure features match training
        X = features[self.feature_columns]
        X_scaled = self.scaler.transform(X)
        
        prediction = self.model.predict(X_scaled)[0]
        probability = self.model.predict_proba(X_scaled)[0]
        
        return prediction, max(probability)


def main():
    """Main training function"""
    logger.info("=" * 80)
    logger.info("TRADING MODEL TRAINING")
    logger.info("=" * 80)
    
    # Initialize trainer
    trainer = TradingModelTrainer()
    
    # Load data
    df = trainer.load_training_data(days_back=30)
    
    if df.empty:
        logger.error("No data available for training!")
        return
    
    # Prepare features and target
    X, y, timestamps = trainer.prepare_features_and_target(df)
    
    # Train model
    trainer.train_model(X, y, model_type='xgboost')
    
    # Save model
    trainer.save_model('models/trading_model.pkl')
    
    logger.info("=" * 80)
    logger.info("TRAINING COMPLETED!")
    logger.info("=" * 80)


if __name__ == "__main__":
    main()