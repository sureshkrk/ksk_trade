"""
Adaptive Model Trainer
Uses optimal amount of historical data based on availability
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from loguru import logger
import sys

sys.path.insert(0, '..')
from utils.database import db
from models.multi_model_trainer import MultiModelTrainer


class AdaptiveModelTrainer(MultiModelTrainer):
    """
    Extended trainer that adapts to available data
    """
    
    def __init__(self):
        super().__init__()
        self.min_days = 30  # Minimum required
        self.optimal_days = 90  # Optimal for good models
        self.max_days = 180  # Maximum useful (after this, diminishing returns)
    
    def determine_optimal_training_period(self) -> int:
        """
        Determine how many days of data to use
        
        Returns:
            Number of days to use for training
        """
        # Check how much data is available
        query = """
            SELECT 
                MIN(candle_time) as earliest,
                MAX(candle_time) as latest,
                COUNT(*) as total_records,
                COUNT(DISTINCT DATE(candle_time)) as trading_days
            FROM master_trading_feature_table
        """
        
        result = db.execute_query(query)
        
        if not result:
            logger.error("No data available!")
            return self.min_days
        
        data_info = result[0]
        available_days = data_info['trading_days']
        total_records = data_info['total_records']
        
        logger.info(f"Data Available: {available_days} trading days, {total_records:,} records")
        
        # Decision logic
        if available_days < self.min_days:
            logger.warning(f"⚠️ Only {available_days} days available, need at least {self.min_days}")
            return available_days
        
        elif available_days < self.optimal_days:
            logger.info(f"Using all {available_days} days (less than optimal {self.optimal_days})")
            return available_days
        
        elif available_days <= self.max_days:
            logger.info(f"✓ Using {available_days} days (optimal range)")
            return available_days
        
        else:
            # Cap at max_days to avoid very old data
            logger.info(f"Using recent {self.max_days} days (have {available_days} total)")
            return self.max_days
    
    def load_and_prepare_data_adaptive(self) -> tuple:
        """
        Load data with adaptive time period
        """
        days_to_use = self.determine_optimal_training_period()
        
        logger.info("="*80)
        logger.info(f"TRAINING WITH {days_to_use} DAYS OF DATA")
        logger.info("="*80)
        
        # Use the parent class method but with our calculated days
        return self.load_and_prepare_data(days_back=days_to_use)
    
    def train_all_models_adaptive(self):
        """
        Train all models with optimal data
        """
        # Load data
        X, y = self.load_and_prepare_data_adaptive()
        
        if len(X) < 100:
            logger.error(f"❌ Insufficient data: {len(X)} samples (need 100+)")
            return
        
        # Log data statistics
        logger.info(f"Training Samples: {len(X):,}")
        logger.info(f"Features: {X.shape[1]}")
        logger.info(f"Positive Class: {sum(y)} ({sum(y)/len(y)*100:.1f}%)")
        logger.info(f"Negative Class: {len(y)-sum(y)} ({(len(y)-sum(y))/len(y)*100:.1f}%)")
        
        # Train models
        self.train_all_models(X, y)
        
        # Save models
        self.save_all_models()


def main():
    """Main training function"""
    logger.info("="*80)
    logger.info("ADAPTIVE MODEL TRAINING")
    logger.info("="*80)
    
    trainer = AdaptiveModelTrainer()
    trainer.train_all_models_adaptive()
    
    logger.info("="*80)
    logger.info("✓ TRAINING COMPLETE")
    logger.info("="*80)


if __name__ == "__main__":
    main()