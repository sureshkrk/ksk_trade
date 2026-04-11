"""
Training Configuration
Controls how models are trained
"""

class TrainingConfig:
    """Training parameters"""
    
    # Data parameters
    MIN_TRAINING_DAYS = 30      # Minimum days needed
    OPTIMAL_TRAINING_DAYS = 90  # Optimal for good models
    MAX_TRAINING_DAYS = 180     # Cap to avoid very old data
    
    # Minimum samples
    MIN_SAMPLES = 500           # Minimum total samples
    MIN_POSITIVE_SAMPLES = 100  # Minimum profitable trades
    
    # Model parameters
    TEST_SIZE = 0.2            # 20% for testing
    VALIDATION_SIZE = 0.1      # 10% for validation
    
    # Feature selection
    MAX_FEATURES = None        # Use all features (or set limit)
    FEATURE_IMPORTANCE_THRESHOLD = 0.001  # Drop features below this
    
    # Training schedule
    RETRAIN_FREQUENCY = 'weekly'  # 'daily', 'weekly', 'monthly'
    RETRAIN_MIN_NEW_DATA = 100    # Min new samples before retraining
    
    # Model selection
    ENABLE_XGBOOST = True
    ENABLE_LIGHTGBM = True
    ENABLE_RANDOM_FOREST = True
    ENABLE_LSTM = True
    ENABLE_ENSEMBLE = True
    
    # Performance thresholds
    MIN_ACCURACY = 0.60        # Minimum acceptable accuracy
    MIN_PRECISION = 0.65       # Minimum precision (avoid false positives)
    MIN_RECALL = 0.55          # Minimum recall (catch opportunities)


# Global config instance
training_config = TrainingConfig()