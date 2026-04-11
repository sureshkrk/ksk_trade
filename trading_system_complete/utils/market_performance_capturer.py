"""
Market Performance Capturer
Captures end-of-day NIFTY market data and compares against predicted S/R levels
Generates accuracy metrics for model feedback
"""

import os
import json
import csv
from datetime import datetime, timedelta
from typing import Dict, Optional, List, Tuple
from pathlib import Path
from loguru import logger
import sys

sys.path.insert(0, '..')
from utils.zerodha_client import ZerodhaClient


class MarketPerformanceCapturer:
    """Captures and analyzes market performance vs predictions"""
    
    def __init__(self):
        self.zerodha = ZerodhaClient()
        
        # Create logs directory
        self.history_dir = Path('logs/nifty_levels_history')
        self.history_dir.mkdir(parents=True, exist_ok=True)
        
        self.performance_file = self.history_dir / 'nifty_performance.csv'
        
        logger.info(f"Market Performance Capturer initialized. Data stored in {self.history_dir}")
    
    def get_nifty_data_zerodha(self) -> Optional[Dict]:
        """
        Fetch today's NIFTY data from Zerodha API
        
        Returns:
            Dictionary with: open, high, low, close, volume, timestamp
        """
        try:
            logger.info("Fetching NIFTY data from Zerodha...")
            
            # Note: Zerodha uses specific instrument tokens for indices
            # NIFTY 50 token is typically 256265 for NSE
            nifty_token = 256265  # NIFTY 50 on NSE
            
            # Fetch 1-day close (EOD data)
            # This requires an active Zerodha session
            # For now, return structure; actual implementation depends on Zerodha API
            
            logger.warning("Zerodha data fetch requires active session and historical data API")
            # This would be implemented with actual Zerodha API calls
            return None
            
        except Exception as e:
            logger.error(f"Error fetching NIFTY data from Zerodha: {e}")
            return None
    
    def load_predicted_levels(self, date: str) -> Optional[Dict]:
        """
        Load predicted S/R levels from today's JSON file
        
        Args:
            date: Date in format 'YYYY-MM-DD'
            
        Returns:
            Dictionary with predicted levels or None
        """
        json_file = self.history_dir / f"nifty_levels_{date}.json"
        
        if not json_file.exists():
            logger.warning(f"No predicted levels found for {date}")
            return None
        
        try:
            with open(json_file, 'r') as f:
                data = json.load(f)
            logger.info(f"Loaded predicted levels from {json_file}")
            return data
        except Exception as e:
            logger.error(f"Error loading predicted levels: {e}")
            return None
    
    def calculate_accuracy(self, predicted: Dict, actual: Dict) -> Dict:
        """
        Compare predicted S/R levels with actual high/low prices
        
        Args:
            predicted: Dict with s1, s2, s3, r1, r2, r3
            actual: Dict with open, high, low, close, volume
            
        Returns:
            Accuracy metrics dictionary
        """
        actual_high = actual.get('high')
        actual_low = actual.get('low')
        
        accuracy = {
            'timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'date': actual.get('date', datetime.now().strftime('%Y-%m-%d')),
            'actual_high': actual_high,
            'actual_low': actual_low,
            'actual_open': actual.get('open'),
            'actual_close': actual.get('close'),
        }
        
        if not actual_high or not actual_low:
            logger.warning("Missing actual high/low data")
            return accuracy
        
        # Support levels accuracy
        support_levels = [predicted.get('s3'), predicted.get('s2'), predicted.get('s1')]
        support_levels = [s for s in support_levels if s is not None]
        
        if support_levels:
            # Check if actual_low was below or at predicted S1 (good prediction)
            s1 = predicted.get('s1')
            if s1:
                if actual_low <= s1:
                    accuracy['s1_status'] = 'HIT'
                    accuracy['s1_accuracy'] = 'GOOD'
                elif actual_low > s1 and actual_low < s1 * 1.01:  # Within 1% above
                    accuracy['s1_accuracy'] = 'PARTIAL'
                    accuracy['s1_miss_pct'] = ((s1 - actual_low) / s1) * 100
                else:
                    accuracy['s1_accuracy'] = 'MISS'
                    accuracy['s1_miss_pct'] = ((actual_low - s1) / s1) * 100
        
        # Resistance levels accuracy
        resistance_levels = [predicted.get('r1'), predicted.get('r2'), predicted.get('r3')]
        resistance_levels = [r for r in resistance_levels if r is not None]
        
        if resistance_levels:
            # Check if actual_high was above or at predicted R1 (good prediction)
            r1 = predicted.get('r1')
            if r1:
                if actual_high >= r1:
                    accuracy['r1_status'] = 'HIT'
                    accuracy['r1_accuracy'] = 'GOOD'
                elif actual_high < r1 and actual_high > r1 * 0.99:  # Within 1% below
                    accuracy['r1_accuracy'] = 'PARTIAL'
                    accuracy['r1_miss_pct'] = ((r1 - actual_high) / r1) * 100
                else:
                    accuracy['r1_accuracy'] = 'MISS'
                    accuracy['r1_miss_pct'] = ((r1 - actual_high) / r1) * 100
        
        # Overall accuracy score (0-100)
        # Check how many predicted levels the price touched/broke
        hit_count = 0
        total_levels = 6
        
        levels_check = [
            ('s1', 's1', actual_low, 'lower'),
            ('s2', 's2', actual_low, 'lower'),
            ('s3', 's3', actual_low, 'lower'),
            ('r1', 'r1', actual_high, 'upper'),
            ('r2', 'r2', actual_high, 'upper'),
            ('r3', 'r3', actual_high, 'upper'),
        ]
        
        for level_name, pred_key, actual_val, direction in levels_check:
            pred_val = predicted.get(pred_key)
            if pred_val is None:
                total_levels -= 1
                continue
            
            if direction == 'lower' and actual_val <= pred_val:
                hit_count += 1
            elif direction == 'upper' and actual_val >= pred_val:
                hit_count += 1
        
        if total_levels > 0:
            accuracy['overall_accuracy_pct'] = (hit_count / total_levels) * 100
            accuracy['levels_hit'] = hit_count
            accuracy['total_levels'] = total_levels
        
        logger.info(f"Accuracy metrics: {accuracy}")
        return accuracy
    
    def save_performance_to_csv(self, performance: Dict) -> str:
        """
        Save performance metrics to CSV
        
        Args:
            performance: Performance metrics dictionary
            
        Returns:
            File path
        """
        try:
            csv_exists = self.performance_file.exists()
            
            with open(self.performance_file, 'a', newline='') as f:
                fieldnames = [
                    'timestamp', 'date', 'actual_high', 'actual_low', 'actual_open', 'actual_close',
                    's1_accuracy', 's1_miss_pct', 'r1_accuracy', 'r1_miss_pct',
                    'overall_accuracy_pct', 'levels_hit', 'total_levels'
                ]
                
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                
                if not csv_exists:
                    writer.writeheader()
                
                row = {k: v for k, v in performance.items() if k in fieldnames}
                writer.writerow(row)
            
            logger.info(f"Saved performance metrics to {self.performance_file}")
            return str(self.performance_file)
        except Exception as e:
            logger.error(f"Error saving performance to CSV: {e}")
            return None
    
    def capture_and_analyze(self, manual_data: Optional[Dict] = None) -> Optional[Dict]:
        """
        Capture end-of-day market data and analyze against predictions
        
        Args:
            manual_data: Optional manual market data dict (for testing)
                         Should have: {open, high, low, close, volume, date}
        
        Returns:
            Performance metrics or None
        """
        try:
            # Get predicted levels for today
            today = datetime.now().strftime('%Y-%m-%d')
            predicted = self.load_predicted_levels(today)
            
            if not predicted:
                logger.warning("No predicted levels available for today")
                return None
            
            # Get actual market data
            if manual_data:
                logger.info("Using manual market data for analysis")
                actual = manual_data
            else:
                # Try to fetch from Zerodha (requires active session)
                actual = self.get_nifty_data_zerodha()
                if not actual:
                    logger.warning("Could not fetch actual market data from Zerodha")
                    return None
            
            # Calculate accuracy
            performance = self.calculate_accuracy(predicted, actual)
            
            # Save performance metrics
            self.save_performance_to_csv(performance)
            
            return performance
            
        except Exception as e:
            logger.error(f"Error in capture_and_analyze: {e}", exc_info=True)
            return None


def main():
    """Test the market performance capturer"""
    logger.info("Starting Market Performance Capturer test...")
    
    capturer = MarketPerformanceCapturer()
    
    # Example: Manual test data (when Zerodha API isn't available)
    test_data = {
        'date': datetime.now().strftime('%Y-%m-%d'),
        'open': 23250.0,
        'high': 23450.0,
        'low': 23100.0,
        'close': 23400.0,
        'volume': 5000000
    }
    
    # This would load predicted levels from today's fetch
    # and compare against the test data
    performance = capturer.capture_and_analyze(manual_data=test_data)
    
    if performance:
        logger.info(f"Performance analysis:\n{json.dumps(performance, indent=2)}")
    else:
        logger.error("Failed to analyze performance")


if __name__ == '__main__':
    main()
