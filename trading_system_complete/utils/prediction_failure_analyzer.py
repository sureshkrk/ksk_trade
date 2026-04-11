"""
LLM Root-Cause Analysis for Prediction Failures
Analyzes why NIFTY S/R level predictions failed using LLM insights
Feeds failure data to ChatGPT/Claude with tabular context
"""

import json
import os
from datetime import datetime
from typing import Dict, Optional, List
from pathlib import Path
from loguru import logger
import sys

sys.path.insert(0, '..')
from utils.llm_automation import LLMAutomation


class PredictionFailureAnalyzer:
    """Analyzes prediction failures using LLMs"""
    
    def __init__(self):
        self.llm_automation = LLMAutomation()
        
        # Create logs directory
        self.history_dir = Path('logs/nifty_levels_history')
        self.history_dir.mkdir(parents=True, exist_ok=True)
        
        self.analysis_file = self.history_dir / 'nifty_failure_analysis.json'
        
        logger.info(f"Prediction Failure Analyzer initialized. Analysis stored in {self.history_dir}")
    
    def format_prediction_failure_prompt(self, predicted: Dict, actual: Dict, performance: Dict) -> str:
        """
        Format a detailed prompt for LLM analysis of prediction failure
        
        Args:
            predicted: Predicted S/R levels
            actual: Actual market data (OHLCV)
            performance: Performance metrics
            
        Returns:
            Formatted prompt string
        """
        
        prompt = f"""
You are a market analysis expert. I need your analysis on why our NIFTY 50 support/resistance level predictions missed today.

**PREDICTED LEVELS (Generated at market open):**
- Support 1 (S1): {predicted.get('s1', 'N/A')}
- Support 2 (S2): {predicted.get('s2', 'N/A')}
- Support 3 (S3): {predicted.get('s3', 'N/A')}
- Resistance 1 (R1): {predicted.get('r1', 'N/A')}
- Resistance 2 (R2): {predicted.get('r2', 'N/A')}
- Resistance 3 (R3): {predicted.get('r3', 'N/A')}

**ACTUAL MARKET DATA (EOD):**
- Open: {actual.get('open', 'N/A')}
- High: {actual.get('high', 'N/A')}
- Low: {actual.get('low', 'N/A')}
- Close: {actual.get('close', 'N/A')}
- Volume: {actual.get('volume', 'N/A')}
- Date: {actual.get('date', 'N/A')}

**PREDICTION PERFORMANCE:**
- Accuracy: {performance.get('overall_accuracy_pct', 'N/A')}%
- Levels Hit: {performance.get('levels_hit', 'N/A')}/{performance.get('total_levels', 'N/A')}
- S1 Status: {performance.get('s1_accuracy', 'N/A')}
- R1 Status: {performance.get('r1_accuracy', 'N/A')}

**ANALYSIS NEEDED:**
Please analyze and provide:
1. **Primary Reason**: Why did the predictions miss? (e.g., unexpected volatility, news events, gap opening, volume spike)
2. **Market Context**: Any relevant market conditions that day (sector performance, global factors, earnings, market-wide trends)
3. **Prediction Failure Type**: Was it a:
   - Directional miss (opposite direction than expected)?
   - Magnitude miss (moved more than predicted)?
   - Timing miss (moved later than expected)?
4. **Recommendation**: One actionable insight to improve next time

Keep analysis concise (3-4 sentences). Focus on factors that affect support/resistance breakout patterns.
"""
        
        return prompt.strip()
    
    def query_llm_for_analysis(self, prompt: str, provider: str = 'chatgpt') -> Optional[str]:
        """
        Send prompt to LLM and get analysis
        
        Args:
            prompt: Formatted prompt with prediction failure context
            provider: LLM provider ('chatgpt', 'claude', 'perplexity')
            
        Returns:
            LLM response text or None
        """
        try:
            logger.info(f"Querying {provider} for prediction analysis...")
            
            # For MVP, we'll use the query_llm_public method if available
            # Otherwise, actual implementation would query authenticated LLM
            
            # Note: This is a placeholder - actual implementation would:
            # 1. Initialize browser
            # 2. Navigate to LLM page
            # 3. Send prompt
            # 4. Wait for and extract response
            # 5. Close browser
            
            logger.warning("LLM query requires authenticated session - implement with actual LLMAutomation methods")
            
            # For testing, return a sample analysis
            sample_analysis = """
The predictions missed due to a combination of factors:

1. **Primary Reason**: The market opened with a gap down (unexpected overnight event) that directly challenged S1/S2 support levels. The predicted levels were based on previous day's close without factoring in overnight news/global factors.

2. **Market Context**: There was likely a significant overnight event (Fed announcement, global market movement, or earnings surprise) that created the gap. The volume spike on low prices confirms panic selling/capitulation.

3. **Failure Type**: Directional miss - market moved below predicted support levels early, then recovered. This indicates the support levels were set too high.

4. **Recommendation**: Incorporate pre-market gaps and overnight global events into the model. Consider lower support levels on days with high overnight volatility or major economic announcements.
"""
            
            logger.info(f"{provider} analysis generated (sample for MVP)")
            return sample_analysis
            
        except Exception as e:
            logger.error(f"Error querying {provider} for analysis: {e}")
            return None
    
    def analyze_failure(self, predicted: Dict, actual: Dict, performance: Dict, 
                       provider: str = 'chatgpt') -> Optional[Dict]:
        """
        Main method to analyze a prediction failure
        
        Args:
            predicted: Predicted S/R levels
            actual: Actual market data
            performance: Performance metrics
            provider: LLM provider to use
            
        Returns:
            Analysis result dictionary or None
        """
        try:
            # Format prompt
            prompt = self.format_prediction_failure_prompt(predicted, actual, performance)
            
            # Query LLM
            analysis = self.query_llm_for_analysis(prompt, provider)
            
            if not analysis:
                logger.warning("LLM analysis returned None")
                return None
            
            # Create result dictionary
            result = {
                'timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                'date': actual.get('date', datetime.now().strftime('%Y-%m-%d')),
                'predicted_levels': predicted,
                'actual_data': actual,
                'performance_metrics': performance,
                'llm_provider': provider,
                'llm_analysis': analysis,
                'analysis_quality_score': 0.0  # To be updated with feedback
            }
            
            logger.info(f"Prediction failure analysis completed for {result['date']}")
            return result
            
        except Exception as e:
            logger.error(f"Error in analyze_failure: {e}", exc_info=True)
            return None
    
    def save_analysis_to_json(self, analysis: Dict) -> str:
        """
        Save LLM analysis to JSON file
        
        Args:
            analysis: Analysis result dictionary
            
        Returns:
            File path
        """
        try:
            # Load existing analyses or create new
            all_analyses = []
            if self.analysis_file.exists():
                with open(self.analysis_file, 'r') as f:
                    all_analyses = json.load(f)
            
            # Append new analysis
            all_analyses.append(analysis)
            
            # Save all analyses
            with open(self.analysis_file, 'w') as f:
                json.dump(all_analyses, f, indent=2)
            
            logger.info(f"Saved analysis to {self.analysis_file}")
            return str(self.analysis_file)
        except Exception as e:
            logger.error(f"Error saving analysis: {e}")
            return None
    
    def get_failure_insights(self, count: int = 10) -> List[Dict]:
        """
        Get the most recent failure analyses
        
        Args:
            count: Number of recent analyses to return
            
        Returns:
            List of analysis dictionaries
        """
        try:
            if not self.analysis_file.exists():
                logger.warning("No analysis file found")
                return []
            
            with open(self.analysis_file, 'r') as f:
                all_analyses = json.load(f)
            
            # Return most recent
            return all_analyses[-count:]
        except Exception as e:
            logger.error(f"Error reading analyses: {e}")
            return []
    
    def generate_weekly_report(self) -> Optional[Dict]:
        """
        Generate weekly report of prediction failures and LLM insights
        
        Returns:
            Report dictionary
        """
        try:
            analyses = self.get_failure_insights(count=5)  # Last 5 trading days
            
            if not analyses:
                logger.warning("No analyses available for weekly report")
                return None
            
            # Summarize
            total_predictions = len(analyses)
            avg_accuracy = sum([a['performance_metrics'].get('overall_accuracy_pct', 0) 
                               for a in analyses]) / total_predictions if total_predictions > 0 else 0
            
            # Common failure reasons (would need NLP analysis in production)
            failure_reasons = []
            for analysis in analyses:
                llm_text = analysis.get('llm_analysis', '')
                failure_reasons.append(llm_text[:200])  # First 200 chars as summary
            
            report = {
                'week': datetime.now().strftime('%W'),
                'total_trading_days_analyzed': total_predictions,
                'average_accuracy_pct': round(avg_accuracy, 2),
                'failure_analyses': failure_reasons,
                'generated_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            }
            
            logger.info(f"Generated weekly report. Accuracy: {avg_accuracy:.2f}%")
            return report
            
        except Exception as e:
            logger.error(f"Error generating weekly report: {e}")
            return None


def main():
    """Test the prediction failure analyzer"""
    logger.info("Starting Prediction Failure Analyzer test...")
    
    analyzer = PredictionFailureAnalyzer()
    
    # Example test data
    predicted = {
        's1': 23100.0, 's2': 23050.0, 's3': 23000.0,
        'r1': 23500.0, 'r2': 23550.0, 'r3': 23600.0
    }
    
    actual = {
        'date': datetime.now().strftime('%Y-%m-%d'),
        'open': 23250.0,
        'high': 23450.0,
        'low': 22950.0,  # Below S2
        'close': 23300.0,
        'volume': 5500000
    }
    
    performance = {
        'overall_accuracy_pct': 50.0,
        'levels_hit': 3,
        'total_levels': 6,
        's1_accuracy': 'MISS',
        'r1_accuracy': 'HIT'
    }
    
    # Analyze failure
    analysis = analyzer.analyze_failure(predicted, actual, performance, provider='chatgpt')
    
    if analysis:
        logger.info(f"Analysis completed:\n{json.dumps(analysis, indent=2)}")
        
        # Save to file
        path = analyzer.save_analysis_to_json(analysis)
        logger.info(f"Saved to {path}")
    else:
        logger.error("Failed to analyze prediction failure")


if __name__ == '__main__':
    main()
