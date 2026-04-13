"""
FastAPI Endpoints for NIFTY Support/Resistance Prediction Management
Integrate these endpoints into main app.py
"""

from fastapi import APIRouter, HTTPException, Query
from typing import Dict, Optional, List
from datetime import datetime, timedelta
from loguru import logger
import json
import sys
import os
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.nifty_levels_fetcher import NIFTYLevelsFetcher
from utils.market_performance_capturer import MarketPerformanceCapturer
from utils.prediction_failure_analyzer import PredictionFailureAnalyzer

# Create router
router = APIRouter(prefix="/api/nifty", tags=["NIFTY Levels"])

# Initialize modules
levels_fetcher = NIFTYLevelsFetcher()
perf_capturer = MarketPerformanceCapturer()
failure_analyzer = PredictionFailureAnalyzer()


# ============================================================================
# Endpoints: Fetch & Manage Predictions
# ============================================================================

@router.get("/current-levels")
async def get_current_nifty_levels() -> Dict:
    """
    Fetch current NIFTY support/resistance levels for today
    
    Returns today's S1, S2, S3, R1, R2, R3 levels
    Uses web search if not already fetched today
    
    Returns:
        {
            'timestamp': '2026-04-10 09:35:00',
            'date': '2026-04-10',
            's1': 23100.0, 's2': 23050.0, 's3': 23000.0,
            'r1': 23500.0, 'r2': 23550.0, 'r3': 23600.0,
            'source': 'google_search'
        }
    """
    try:
        logger.info("API: Fetching current NIFTY levels...")
        
        # Check if already fetched today
        existing = levels_fetcher.get_latest_levels()
        if existing:
            logger.info("Using cached levels from today")
            return {
                'status': 'success',
                'source': 'cache',
                'data': existing
            }
        
        # Fetch new levels
        levels = levels_fetcher.fetch_nifty_levels()
        if not levels:
            history_files = sorted(
                Path(levels_fetcher.history_dir).glob("nifty_levels_*.json"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            if history_files:
                with open(history_files[0], "r", encoding="utf-8") as f:
                    fallback = json.load(f)
                return {
                    'status': 'stale_data',
                    'source': 'history_fallback',
                    'message': 'Could not fetch fresh levels right now; returning last available levels.',
                    'data': fallback
                }

            return {
                'status': 'no_data',
                'source': 'fetch_failed',
                'message': 'Failed to fetch NIFTY levels from web source and no cached history was found.',
                'data': None
            }
        
        # Save to JSON and CSV
        levels_fetcher.save_to_json(levels)
        levels_fetcher.save_to_csv(levels)
        
        return {
            'status': 'success',
            'source': 'fresh_fetch',
            'data': levels
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching current levels: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/levels/history")
async def get_levels_history(days: int = Query(30, ge=1, le=365)) -> Dict:
    """
    Get historical NIFTY S/R levels for the past N days
    
    Args:
        days: Number of past days to retrieve (default 30, max 365)
        
    Returns:
        List of historical prediction records with accuracy
    """
    try:
        logger.info(f"API: Fetching NIFTY levels history for {days} days")
        
        history_file = levels_fetcher.history_dir / "nifty_levels_history.csv"
        
        if not history_file.exists():
            return {
                'status': 'no_data',
                'message': 'No historical data available',
                'data': []
            }
        
        import csv
        history = []
        cutoff_date = (datetime.now() - timedelta(days=days)).date()
        
        with open(history_file, 'r') as f:
            reader = csv.DictReader(f)
            for row in reader:
                row_date = datetime.strptime(row['date'], '%Y-%m-%d').date()
                if row_date >= cutoff_date:
                    history.append(row)
        
        return {
            'status': 'success',
            'days_requested': days,
            'records_found': len(history),
            'data': history
        }
        
    except Exception as e:
        logger.error(f"Error fetching levels history: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ============================================================================
# Endpoints: Market Performance & Analysis
# ============================================================================

@router.post("/log-actuals")
async def log_market_actuals(data: Dict) -> Dict:
    """
    Log end-of-day market actuals and trigger performance analysis
    
    Args:
        data: Market data dict
        {
            'date': '2026-04-10',
            'open': 23250.0,
            'high': 23450.0,
            'low': 23100.0,
            'close': 23400.0,
            'volume': 5000000
        }
        
    Returns:
        Performance metrics and LLM analysis (if available)
    """
    try:
        logger.info(f"API: Logging market actuals for {data.get('date')}")
        
        # Capture and analyze
        performance = perf_capturer.capture_and_analyze(manual_data=data)
        
        if not performance:
            return {
                'status': 'fail',
                'message': 'Could not capture or analyze market data'
            }
        
        # Trigger LLM analysis if prediction was not very accurate
        accuracy = performance.get('overall_accuracy_pct', 100)
        analysis_result = None
        
        if accuracy < 70:  # Poor prediction accuracy
            logger.info("Accuracy below 70%, triggering LLM analysis...")
            
            # Load predicted levels
            predicted = levels_fetcher.get_latest_levels()
            if predicted:
                analysis_result = failure_analyzer.analyze_failure(
                    predicted=predicted,
                    actual=data,
                    performance=performance,
                    provider='chatgpt'
                )
                
                if analysis_result:
                    failure_analyzer.save_analysis_to_json(analysis_result)
        
        return {
            'status': 'success',
            'performance_metrics': performance,
            'llm_analysis': analysis_result,
            'message': f'Market data logged. Accuracy: {accuracy:.2f}%'
        }
        
    except Exception as e:
        logger.error(f"Error logging actuals: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/performance-report")
async def get_performance_report(days: int = Query(30, ge=1, le=365)) -> Dict:
    """
    Get prediction performance report for past N days
    
    Args:
        days: Number of past days to analyze (default 30, max 365)
        
    Returns:
        Performance statistics and trends
    """
    try:
        logger.info(f"API: Generating performance report for {days} days")
        
        perf_file = perf_capturer.performance_file
        
        if not perf_file.exists():
            return {
                'status': 'no_data',
                'message': 'No performance data available',
                'data': {}
            }
        
        import csv
        records = []
        cutoff_date = (datetime.now() - timedelta(days=days)).date()
        
        with open(perf_file, 'r') as f:
            reader = csv.DictReader(f)
            for row in reader:
                row_date = datetime.strptime(row['date'], '%Y-%m-%d').date()
                if row_date >= cutoff_date:
                    records.append(row)
        
        if not records:
            return {
                'status': 'no_data',
                'message': f'No records found for past {days} days',
                'data': {}
            }
        
        # Calculate statistics
        accuracies = [float(r['overall_accuracy_pct']) for r in records 
                     if r.get('overall_accuracy_pct')]
        
        stats = {
            'total_days': len(records),
            'avg_accuracy_pct': round(sum(accuracies) / len(accuracies), 2) if accuracies else 0,
            'max_accuracy_pct': round(max(accuracies), 2) if accuracies else 0,
            'min_accuracy_pct': round(min(accuracies), 2) if accuracies else 0,
            'days_above_70pct': sum(1 for a in accuracies if a >= 70),
            'days_above_50pct': sum(1 for a in accuracies if a >= 50),
        }
        
        return {
            'status': 'success',
            'days_analyzed': days,
            'statistics': stats,
            'details': records
        }
        
    except Exception as e:
        logger.error(f"Error generating performance report: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/failure-insights")
async def get_failure_insights(count: int = Query(10, ge=1, le=100)) -> Dict:
    """
    Get recent prediction failure analyses from LLM
    
    Args:
        count: Number of recent analyses to return
        
    Returns:
        List of LLM analyses for prediction failures
    """
    try:
        logger.info(f"API: Fetching {count} recent failure insights...")
        
        insights = failure_analyzer.get_failure_insights(count=count)
        
        return {
            'status': 'success',
            'count': len(insights),
            'insights': insights
        }
        
    except Exception as e:
        logger.error(f"Error fetching failure insights: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/weekly-report")
async def get_weekly_report() -> Dict:
    """
    Get weekly summary of prediction performance and LLM insights
    
    Returns:
        Weekly report with accuracy trends and common failure reasons
    """
    try:
        logger.info("API: Generating weekly report...")
        
        report = failure_analyzer.generate_weekly_report()
        
        if not report:
            return {
                'status': 'no_data',
                'message': 'Not enough data for weekly report'
            }
        
        return {
            'status': 'success',
            'report': report
        }
        
    except Exception as e:
        logger.error(f"Error generating weekly report: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ============================================================================
# Endpoints: Statistics & Analytics
# ============================================================================

@router.get("/stats/accuracy-trend")
async def get_accuracy_trend(days: int = Query(30, ge=1, le=365)) -> Dict:
    """
    Get accuracy trend over time
    
    Args:
        days: Number of past days
        
    Returns:
        Daily accuracy percentages for trending
    """
    try:
        perf_file = perf_capturer.performance_file
        
        if not perf_file.exists():
            return {'status': 'no_data', 'data': []}
        
        import csv
        trend = []
        cutoff_date = (datetime.now() - timedelta(days=days)).date()
        
        with open(perf_file, 'r') as f:
            reader = csv.DictReader(f)
            for row in reader:
                row_date = datetime.strptime(row['date'], '%Y-%m-%d').date()
                if row_date >= cutoff_date:
                    trend.append({
                        'date': row['date'],
                        'accuracy': float(row['overall_accuracy_pct'])
                    })
        
        # Sort by date
        trend.sort(key=lambda x: x['date'])
        
        return {
            'status': 'success',
            'data': trend
        }
        
    except Exception as e:
        logger.error(f"Error getting accuracy trend: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/stats/level-breakdown")
async def get_level_breakdown_stats(days: int = Query(30, ge=1, le=365)) -> Dict:
    """
    Get breakdown of accuracy by level (S1, S2, S3, R1, R2, R3)
    
    Args:
        days: Number of past days
        
    Returns:
        Accuracy statistics per support/resistance level
    """
    try:
        perf_file = perf_capturer.performance_file
        
        if not perf_file.exists():
            return {'status': 'no_data', 'data': {}}
        
        import csv
        stats = {
            's1': {'good': 0, 'partial': 0, 'miss': 0},
            'r1': {'good': 0, 'partial': 0, 'miss': 0},
        }
        
        cutoff_date = (datetime.now() - timedelta(days=days)).date()
        
        with open(perf_file, 'r') as f:
            reader = csv.DictReader(f)
            for row in reader:
                row_date = datetime.strptime(row['date'], '%Y-%m-%d').date()
                if row_date >= cutoff_date:
                    if row.get('s1_accuracy'):
                        stats['s1'][row['s1_accuracy'].lower()] += 1
                    if row.get('r1_accuracy'):
                        stats['r1'][row['r1_accuracy'].lower()] += 1
        
        # Convert to percentages
        for level in stats:
            total = sum(stats[level].values())
            if total > 0:
                for status in stats[level]:
                    stats[level][status] = round(
                        (stats[level][status] / total) * 100, 2
                    )
        
        return {
            'status': 'success',
            'data': stats
        }
        
    except Exception as e:
        logger.error(f"Error getting level breakdown: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ============================================================================
# Integration Instructions
# ============================================================================
"""
To integrate these NIFTY endpoints into your main app.py:

1. At the top of app.py, add:
   from routers.nifty_endpoints import router as nifty_router

2. After app initialization, add:
   app.include_router(nifty_router)

3. All endpoints will be available at:
   - GET  /api/nifty/current-levels
   - GET  /api/nifty/levels/history
   - POST /api/nifty/log-actuals
   - GET  /api/nifty/performance-report
   - GET  /api/nifty/failure-insights
   - GET  /api/nifty/weekly-report
   - GET  /api/nifty/stats/accuracy-trend
   - GET  /api/nifty/stats/level-breakdown

4. Database Setup:
   Before first use, run:
   psql -U postgres -d trading_db -f sql/nifty_prediction_schema.sql
"""
