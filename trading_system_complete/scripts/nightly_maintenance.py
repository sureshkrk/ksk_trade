"""
Nightly Maintenance Script
Runs automatically every night:
- Retrains models
- Runs backtests
- Analyzes errors with LLM
- Updates strategies
"""

import sys
from datetime import datetime
from loguru import logger

sys.path.insert(0, '..')

from models.multi_model_trainer import MultiModelTrainer
from pipelines.automated_backtester import AutomatedBacktester
from analysis.error_analyzer import ErrorAnalyzer
from strategies.strategy_generator import StrategyGenerator


def main():
    logger.info("="*80)
    logger.info(f"NIGHTLY MAINTENANCE - {datetime.now()}")
    logger.info("="*80)
    
    try:
        # 1. Retrain models with latest data
        logger.info("\n1. RETRAINING MODELS...")
        trainer = MultiModelTrainer()
        X, y = trainer.load_and_prepare_data(days_back=30)
        trainer.train_all_models(X, y)
        trainer.save_all_models()
        logger.info("✓ Models retrained")
        
    except Exception as e:
        logger.error(f"Error retraining models: {e}")
    
    try:
        # 2. Run backtests
        logger.info("\n2. RUNNING BACKTESTS...")
        backtester = AutomatedBacktester()
        backtester.run_nightly_backtest(days_back=30)
        logger.info("✓ Backtests complete")
        
    except Exception as e:
        logger.error(f"Error running backtests: {e}")
    
    try:
        # 3. Analyze errors with LLM
        logger.info("\n3. ANALYZING ERRORS WITH LLM...")
        analyzer = ErrorAnalyzer()
        analyzer.analyze_recent_errors(hours_back=24)
        logger.info("✓ Error analysis complete")
        
    except Exception as e:
        logger.error(f"Error analyzing: {e}")
    
    try:
        # 4. Update strategies
        logger.info("\n4. UPDATING STRATEGIES...")
        generator = StrategyGenerator()
        # Deactivate poor performers
        deactivate_query = """
            UPDATE strategy_library
            SET is_active = FALSE
            WHERE win_rate < 0.55 
            AND strategy_id IN (
                SELECT DISTINCT strategy_id 
                FROM backtest_results 
                WHERE backtest_date >= CURRENT_DATE - INTERVAL '7 days'
            )
        """
        from utils.database import db
        db.execute_update(deactivate_query)
        logger.info("✓ Strategies updated")
        
    except Exception as e:
        logger.error(f"Error updating strategies: {e}")
    
    logger.info("\n" + "="*80)
    logger.info("✓ NIGHTLY MAINTENANCE COMPLETE")
    logger.info("="*80)


if __name__ == "__main__":
    main()