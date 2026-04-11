"""
Error Analysis System
Analyzes prediction errors and learns from mistakes using LLM
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from typing import Dict, List
from loguru import logger
import json
import sys
import os

sys.path.insert(0, '..')
from utils.database import db
from utils.llm_automation import LLMAutomation


class ErrorAnalyzer:
    """
    Analyzes prediction errors and generates insights
    """
    
    def __init__(self):
        self.db = db
        self.llm = LLMAutomation()
        self.llm_enabled = os.getenv('ENABLE_LLM_ANALYSIS', 'true').lower() == 'true'
    
    def log_prediction_error(
        self,
        prediction_time: datetime,
        model_id: int,
        strategy_id: int,
        predicted_direction: str,
        predicted_confidence: float,
        actual_outcome: str,
        actual_pnl: float,
        features_snapshot: Dict
    ):
        """Log a prediction error to database"""
        
        # Calculate error metrics
        error_magnitude = abs(actual_pnl)
        
        # Classify error type
        if predicted_direction == 'BUY' and actual_outcome == 'LOSS':
            error_type = 'false_positive'
        elif predicted_direction == 'HOLD' and actual_outcome == 'PROFIT':
            error_type = 'false_negative'
        else:
            error_type = 'magnitude_error'
        
        # Get market conditions
        market_regime = features_snapshot.get('market_regime', 'unknown')
        volatility_regime = features_snapshot.get('volatility_regime', 'unknown')
        nifty_price = features_snapshot.get('close_price', 0)
        vix_level = features_snapshot.get('vix_index', 0)
        pcr_ratio = features_snapshot.get('pcr', 0)
        
        # Insert error
        query = """
            INSERT INTO prediction_errors
            (prediction_time, model_id, strategy_id, 
             predicted_direction, predicted_confidence,
             actual_outcome, actual_pnl, error_magnitude, error_type,
             market_regime, volatility_regime, nifty_price, vix_level, pcr_ratio,
             features_snapshot, llm_analyzed)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, FALSE)
            RETURNING error_id
        """
        
        result = self.db.execute_query(query, (
            prediction_time,
            model_id,
            strategy_id,
            predicted_direction,
            predicted_confidence,
            actual_outcome,
            actual_pnl,
            error_magnitude,
            error_type,
            market_regime,
            volatility_regime,
            nifty_price,
            vix_level,
            pcr_ratio,
            json.dumps(features_snapshot)
        ))
        
        error_id = result[0]['error_id'] if result else None
        logger.info(f"✓ Logged prediction error #{error_id}")
        
        return error_id
    
    def generate_error_analysis_prompt(self, error_data: Dict) -> str:
        """Generate prompt for LLM analysis"""
        
        prompt = f"""You are an expert trading system analyst. Your task is to analyze a prediction error and provide actionable insights.

**IMPORTANT INSTRUCTIONS:**
- Use ONLY the data provided below
- Do NOT use your internal knowledge about markets
- Do NOT make assumptions about events not mentioned
- Base your analysis solely on the given metrics
- Current date and time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} IST

**PREDICTION ERROR DETAILS:**

Date & Time: {error_data['prediction_time']}
Model Used: {error_data['model_type']}
Strategy: {error_data['strategy_name']}

PREDICTION:
- Direction: {error_data['predicted_direction']}
- Confidence: {error_data['predicted_confidence']:.2%}

ACTUAL OUTCOME:
- Result: {error_data['actual_outcome']}
- P&L: {error_data['actual_pnl']:.2f}%
- Error Type: {error_data['error_type']}

MARKET CONDITIONS:
- Market Regime: {error_data['market_regime']}
- Volatility: {error_data['volatility_regime']}
- Nifty Price: {error_data['nifty_price']:.2f}
- VIX Level: {error_data['vix_level']:.2f}
- PCR Ratio: {error_data['pcr_ratio']:.3f}

KEY FEATURES AT PREDICTION TIME:
- RSI(14): {error_data.get('rsi_14', 'N/A')}
- Trend Strength: {error_data.get('trend_strength_score', 'N/A')}
- Volume vs Avg: {error_data.get('volume_ratio', 'N/A')}
- Distance to Support: {error_data.get('distance_to_support_percent', 'N/A')}%

**ANALYSIS REQUIRED:**

1. Why did this prediction fail? (50 words max)

2. What pattern or signal was misread? (30 words max)

3. What should the model learn from this? (50 words max)

4. Specific recommendation for improvement: (40 words max)

Keep total response under 200 words. Be specific and actionable.
"""
        
        return prompt
    
    def analyze_error_with_llm(self, error_id: int) -> Dict:
        """Analyze error using LLM"""
        
        if not self.llm_enabled:
            logger.info(f"LLM analysis disabled, skipping error #{error_id}")
            return {}
        
        # Get error details
        query = """
            SELECT 
                pe.*,
                mr.model_type,
                sl.strategy_name
            FROM prediction_errors pe
            JOIN model_registry mr ON pe.model_id = mr.model_id
            LEFT JOIN strategy_library sl ON pe.strategy_id = sl.strategy_id
            WHERE pe.error_id = %s
        """
        
        result = self.db.execute_query(query, (error_id,))
        
        if not result:
            logger.error(f"Error #{error_id} not found")
            return {}
        
        error_data = result[0]
        
        # Parse features snapshot
        features = json.loads(error_data['features_snapshot']) if error_data['features_snapshot'] else {}
        error_data.update(features)
        
        # Generate prompt
        prompt = self.generate_error_analysis_prompt(error_data)
        
        logger.info(f"Analyzing error #{error_id} with LLM...")
        
        # Query LLM
        primary_provider = 'chatgpt'  # Can get from config
        response = self.llm.query_llm(prompt, provider=primary_provider)
        
        if not response:
            logger.error("Failed to get LLM response")
            return {}
        
        # Save to database
        self.llm.save_llm_insight(prompt, response, primary_provider, 'error_analysis')
        
        # Update error record
        update_query = """
            UPDATE prediction_errors
            SET llm_analyzed = TRUE,
                llm_analysis_result = %s,
                llm_analyzed_at = CURRENT_TIMESTAMP
            WHERE error_id = %s
        """
        
        self.db.execute_update(update_query, (response, error_id))
        
        # Extract insights
        insights = self.extract_insights_from_response(response)
        
        logger.info(f"✓ Error #{error_id} analyzed")
        
        return {
            'error_id': error_id,
            'llm_response': response,
            'insights': insights
        }
    
    def extract_insights_from_response(self, response: str) -> Dict:
        """Extract structured insights from LLM response"""
        
        insights = {
            'failure_reason': '',
            'misread_signal': '',
            'learning_point': '',
            'recommendation': ''
        }
        
        # Simple extraction (can be improved with better parsing)
        lines = response.split('\n')
        
        current_section = None
        for line in lines:
            line = line.strip()
            
            if 'why did' in line.lower() or 'fail' in line.lower():
                current_section = 'failure_reason'
            elif 'pattern' in line.lower() or 'signal' in line.lower():
                current_section = 'misread_signal'
            elif 'learn' in line.lower():
                current_section = 'learning_point'
            elif 'recommend' in line.lower():
                current_section = 'recommendation'
            elif current_section and line:
                insights[current_section] += line + ' '
        
        # Clean up
        for key in insights:
            insights[key] = insights[key].strip()[:500]  # Limit length
        
        return insights
    
    def analyze_recent_errors(self, hours_back: int = 24):
        """Analyze all unanalyzed errors from last N hours"""
        
        query = f"""
            SELECT error_id
            FROM prediction_errors
            WHERE llm_analyzed = FALSE
            AND prediction_time >= NOW() - INTERVAL '{hours_back} hours'
            ORDER BY prediction_time DESC
            LIMIT 10
        """
        
        errors = self.db.execute_query(query)
        
        if not errors:
            logger.info("No unanalyzed errors found")
            return
        
        logger.info(f"Analyzing {len(errors)} errors...")
        
        for error in errors:
            try:
                self.analyze_error_with_llm(error['error_id'])
                time.sleep(5)  # Rate limiting
            except Exception as e:
                logger.error(f"Error analyzing #{error['error_id']}: {e}")
    
    def generate_learning_summary(self, days_back: int = 7) -> str:
        """Generate learning summary from analyzed errors"""
        
        query = f"""
            SELECT 
                COUNT(*) as total_errors,
                error_type,
                AVG(error_magnitude) as avg_magnitude,
                llm_analysis_result
            FROM prediction_errors
            WHERE llm_analyzed = TRUE
            AND prediction_time >= CURRENT_DATE - INTERVAL '{days_back} days'
            GROUP BY error_type, llm_analysis_result
            ORDER BY COUNT(*) DESC
        """
        
        results = self.db.execute_query(query)
        
        if not results:
            return "No errors analyzed in the specified period."
        
        summary = f"**Learning Summary (Last {days_back} Days)**\n\n"
        
        for row in results:
            summary += f"Error Type: {row['error_type']}\n"
            summary += f"Count: {row['total_errors']}\n"
            summary += f"Avg Magnitude: {row['avg_magnitude']:.2f}%\n"
            summary += f"Analysis: {row['llm_analysis_result'][:200]}...\n\n"
        
        return summary
    
    def save_learning_to_system(self, insights: Dict):
        """Save learning insights to system memory"""
        
        query = """
            INSERT INTO system_learning_log
            (learning_date, learning_type, source, description, details)
            VALUES (CURRENT_DATE, %s, %s, %s, %s)
        """
        
        self.db.execute_update(query, (
            'error_pattern',
            'llm_analysis',
            insights.get('learning_point', 'Learning from error analysis'),
            json.dumps(insights)
        ))
        
        logger.info("✓ Saved learning to system memory")


def main():
    """Test error analyzer"""
    analyzer = ErrorAnalyzer()
    
    # Analyze recent errors
    analyzer.analyze_recent_errors(hours_back=24)
    
    # Generate summary
    summary = analyzer.generate_learning_summary(days_back=7)
    print("\n" + "="*80)
    print(summary)
    print("="*80)


if __name__ == "__main__":
    main()