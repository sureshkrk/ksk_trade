"""
Daily NIFTY Automation Scheduler
Runs scheduled tasks at market open and close to fetch S/R levels and capture performance
Uses APScheduler for reliable scheduling

Run: python scripts/daily_nifty_job.py
Or integrate with system cron:
  9:30 AM IST: 0 9 * * MON-FRI /path/to/python scripts/daily_nifty_job.py --fetch-levels
  3:50 PM IST: 50 15 * * MON-FRI /path/to/python scripts/daily_nifty_job.py --capture-actuals
"""

import os
import sys
import time
import argparse
from datetime import datetime, time as dt_time
from pathlib import Path
from loguru import logger
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.nifty_levels_fetcher import NIFTYLevelsFetcher
from utils.market_performance_capturer import MarketPerformanceCapturer
from utils.prediction_failure_analyzer import PredictionFailureAnalyzer

# Auto daily data fill (pre_market_sentiment + fii_dii_data_daily)
try:
    from scripts.auto_daily_data import fill_pre_market_sentiment, fill_fii_dii_data, get_db_connection as _get_daily_db
    HAS_DAILY_DATA = True
except ImportError:
    HAS_DAILY_DATA = False


class NIFTYDailyJob:
    """Daily jobs for NIFTY prediction and performance tracking"""
    
    def __init__(self):
        self.levels_fetcher = NIFTYLevelsFetcher()
        self.perf_capturer = MarketPerformanceCapturer()
        self.failure_analyzer = PredictionFailureAnalyzer()
        self.scheduler = BackgroundScheduler()
        
        logger.info("NIFTY Daily Job Scheduler initialized")
    
    def fetch_levels_job(self):
        """
        Scheduled job to fetch NIFTY S/R levels at market open
        Runs daily at 9:30 AM IST (market open)
        """
        logger.info("=" * 70)
        logger.info("SCHEDULED JOB: Fetching NIFTY S/R levels (Market Open)")
        logger.info("=" * 70)
        
        try:
            # Skip on weekends
            if self.is_market_closed():
                logger.info("Market is closed today, skipping fetch")
                return

            # Auto-fill pre_market_sentiment + fii_dii_data_daily at 9:00 AM
            if HAS_DAILY_DATA:
                try:
                    from datetime import date as _date
                    _conn = _get_daily_db()
                    _conn.autocommit = False
                    fill_pre_market_sentiment(_conn, _date.today())
                    fill_fii_dii_data(_conn, _date.today())
                    _conn.commit()
                    _conn.close()
                    logger.info("✓ pre_market_sentiment + fii_dii_data_daily filled")
                except Exception as _e:
                    logger.warning(f"auto_daily_data fill failed (non-critical): {_e}")

            # Fetch levels
            levels = self.levels_fetcher.fetch_nifty_levels()
            
            if levels:
                # Save to JSON and CSV
                self.levels_fetcher.save_to_json(levels)
                self.levels_fetcher.save_to_csv(levels)
                
                logger.info(f"""
✓ Successfully fetched NIFTY levels for {levels['date']}
  S1: {levels.get('s1')} | S2: {levels.get('s2')} | S3: {levels.get('s3')}
  R1: {levels.get('r1')} | R2: {levels.get('r2')} | R3: {levels.get('r3')}
  Source: {levels.get('source_url')}
                """)
                
                # Send notification
                self.send_notification(
                    title="NIFTY Levels Fetched",
                    message=f"S/R levels for {levels['date']} are ready",
                    severity="info"
                )
            else:
                logger.error("Failed to fetch NIFTY levels")
                self.send_notification(
                    title="NIFTY Fetch Failed",
                    message="Could not fetch S/R levels",
                    severity="error"
                )
        
        except Exception as e:
            logger.error(f"Error in fetch_levels_job: {e}", exc_info=True)
            self.send_notification(
                title="NIFTY Fetch Error",
                message=f"Error: {str(e)}",
                severity="error"
            )
    
    def capture_actuals_job(self):
        """
        Scheduled job to capture market actuals and analyze at market close
        Runs daily at 3:50 PM IST (before market close at 4:00 PM)
        """
        logger.info("=" * 70)
        logger.info("SCHEDULED JOB: Capturing Market Actuals & Performance Analysis")
        logger.info("=" * 70)
        
        try:
            # Skip on weekends
            if self.is_market_closed():
                logger.info("Market is closed today, skipping capture")
                return
            
            # Wait for market to close (if running before 4:00 PM)
            now = datetime.now().time()
            market_close_time = dt_time(16, 0)  # 4:00 PM
            
            if now < market_close_time:
                sleep_seconds = self.seconds_until(market_close_time)
                logger.info(f"Waiting {sleep_seconds} seconds for market close...")
                time.sleep(sleep_seconds)
            
            # Load predicted levels for today
            today = datetime.now().strftime('%Y-%m-%d')
            predicted = self.levels_fetcher.get_latest_levels()
            
            if not predicted:
                logger.warning("No predicted levels found for today, cannot analyze")
                return
            
            # Capture actuals from Zerodha or manual input
            # Note: In production, this would fetch from Zerodha API
            # For now, we provide a manual placeholder
            logger.warning("Zerodha integration required to fetch actual market data")
            logger.info("Placeholder: use /api/nifty/log-actuals to manually log data")
            
            # Send notification
            self.send_notification(
                title="Ready for Actuals Capture",
                message=f"Use API endpoint to log today's market actuals",
                severity="info"
            )
        
        except Exception as e:
            logger.error(f"Error in capture_actuals_job: {e}", exc_info=True)
            self.send_notification(
                title="Capture Actuals Error",
                message=f"Error: {str(e)}",
                severity="error"
            )
    
    def is_market_closed(self) -> bool:
        """
        Check if market is closed (weekends/holidays)
        
        Returns:
            True if market is closed, False if open
        """
        now = datetime.now()
        
        # Check if weekend (Saturday=5, Sunday=6)
        if now.weekday() >= 5:
            return True
        
        # TODO: Add NSE holiday calendar check
        # For now, just check weekdays
        
        return False
    
    def seconds_until(self, target_time: dt_time) -> int:
        """Calculate seconds until target time"""
        now = datetime.now().time()
        target_dt = datetime.combine(datetime.now().date(), target_time)
        now_dt = datetime.combine(datetime.now().date(), now)
        
        if target_dt <= now_dt:
            # Target time is tomorrow
            target_dt = target_dt.replace(day=target_dt.day + 1)
        
        delta = target_dt - now_dt
        return int(delta.total_seconds())
    
    def send_notification(self, title: str, message: str, severity: str = 'info'):
        """
        Send notification (email, Slack, etc.)
        
        Args:
            title: Notification title
            message: Notification message
            severity: 'info', 'warning', 'error'
        """
        timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        log_msg = f"[{severity.upper()}] {title}: {message}"
        
        if severity == 'error':
            logger.error(f"{log_msg} at {timestamp}")
        elif severity == 'warning':
            logger.warning(f"{log_msg} at {timestamp}")
        else:
            logger.info(f"{log_msg} at {timestamp}")
        
        # TODO: Integrate with email_sender or Slack
        # Example: EmailSender().send(title=title, body=message)
    
    def schedule_jobs(self):
        """Configure and start scheduled jobs"""
        
        # Job 1: Fetch S/R levels at 9:30 AM IST (market open)
        # IST is UTC+5:30, so in UTC: 9:30 AM IST = 4:00 AM UTC
        # For local timezone conversion, use local time: 9:30 AM
        self.scheduler.add_job(
            self.fetch_levels_job,
            CronTrigger(
                hour=9,
                minute=30,
                day_of_week='mon-fri'  # Monday to Friday
            ),
            id='fetch_nifty_levels',
            name='Fetch NIFTY S/R Levels',
            replace_existing=True
        )
        logger.info("Scheduled: Fetch NIFTY levels at 9:30 AM IST (Mon-Fri)")
        
        # Job 2: Capture market actuals at 3:50 PM IST (before market close)
        self.scheduler.add_job(
            self.capture_actuals_job,
            CronTrigger(
                hour=15,
                minute=50,
                day_of_week='mon-fri'  # Monday to Friday
            ),
            id='capture_market_actuals',
            name='Capture Market Actuals',
            replace_existing=True
        )
        logger.info("Scheduled: Capture actuals at 3:50 PM IST (Mon-Fri)")
        
        # Note: These times assume the scheduler is running in IST timezone
        # If running in different timezone, adjust accordingly
        
        logger.info("\nScheduled jobs configured:")
        for job in self.scheduler.get_jobs():
            logger.info(f"  - {job.name}: {job.trigger}")
    
    def start(self):
        """Start the scheduler"""
        try:
            self.schedule_jobs()
            self.scheduler.start()
            logger.info("\n" + "=" * 70)
            logger.info("NIFTY Daily Job Scheduler STARTED")
            logger.info("=" * 70)
            logger.info("Scheduler is running. Press Ctrl+C to stop.\n")
            
            # Keep scheduler running
            try:
                while True:
                    time.sleep(1)
            except KeyboardInterrupt:
                logger.info("Stopping scheduler...")
                self.scheduler.shutdown()
                logger.info("Scheduler stopped.")
        
        except Exception as e:
            logger.error(f"Error starting scheduler: {e}", exc_info=True)
    
    def run_job_once(self, job_type: str):
        """Run a specific job once (for manual testing)"""
        logger.info(f"\nRunning {job_type} job once...")
        
        if job_type == 'fetch-levels':
            self.fetch_levels_job()
        elif job_type == 'capture-actuals':
            self.capture_actuals_job()
        else:
            logger.error(f"Unknown job type: {job_type}")


def main():
    """Main entry point"""
    parser = argparse.ArgumentParser(
        description='NIFTY Daily Job Scheduler',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python scripts/daily_nifty_job.py
            - Start the scheduler (runs at scheduled times)
  
  python scripts/daily_nifty_job.py --fetch-levels
            - Run fetch levels job once (for testing)
  
  python scripts/daily_nifty_job.py --capture-actuals
            - Run capture actuals job once (for testing)
        """
    )
    
    parser.add_argument(
        '--fetch-levels',
        action='store_true',
        help='Run fetch levels job once'
    )
    parser.add_argument(
        '--capture-actuals',
        action='store_true',
        help='Run capture actuals job once'
    )
    
    args = parser.parse_args()
    
    # Initialize job scheduler
    job_scheduler = NIFTYDailyJob()
    
    if args.fetch_levels:
        job_scheduler.run_job_once('fetch-levels')
    elif args.capture_actuals:
        job_scheduler.run_job_once('capture-actuals')
    else:
        # Start continuous scheduler
        job_scheduler.start()


if __name__ == '__main__':
    main()
