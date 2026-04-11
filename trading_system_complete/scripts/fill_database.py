"""
FILL DATABASE WITH ZERODHA DATA
================================
One-shot script: authenticates with Zerodha and fills the database with:
  1. Instrument master (NSE + NFO instruments)
  2. 30-day historical 3-min NIFTY candles  → nifty_3m_candle
  3. 30-day daily OHLC data                 → nifty_daywise_data
  4. Technical features (calculated in-DB)  → nifty_features

Usage (run from trading_system_complete/):
    python scripts/fill_database.py

If you already have today's access token in .env:
    python scripts/fill_database.py --skip-login
"""

import sys
import os
import argparse
import webbrowser

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

from loguru import logger
logger.remove()
logger.add(sys.stdout, level="INFO", format="<green>{time:HH:mm:ss}</green> | <level>{level}</level> | {message}")

from config.settings import config
from utils.zerodha_client import zerodha_client


# ─── Step 1: Authenticate ──────────────────────────────────────────────────────

def authenticate(skip_login: bool = False):
    """Ensure we have a valid access token. Returns True on success."""

    # Already connected (token in .env from a previous run today)
    if zerodha_client.is_connected:
        logger.info("✓ Already connected to Zerodha (access token found in .env)")
        return True

    if skip_login:
        logger.error("--skip-login set but no valid access token found in .env")
        return False

    if not zerodha_client.is_configured:
        logger.error("Zerodha credentials not configured in .env")
        return False

    # ── OAuth flow ────────────────────────────────────────────────────────────
    login_url = zerodha_client.login_url()

    print("\n" + "=" * 70)
    print("  ZERODHA LOGIN REQUIRED")
    print("=" * 70)
    print()
    print("  1. Opening browser to Zerodha login page...")
    print(f"     {login_url}")
    print()
    print("  2. Login with your Zerodha ID + password + TOTP.")
    print()
    print("  3. You will be redirected to a URL like:")
    print("       http://127.0.0.1:8000/api/zerodha/callback?request_token=XXXX&...")
    print()
    print("  4. If the page shows an error (server not running), that is OK.")
    print("     Just copy the FULL URL from your browser address bar and paste it")
    print("     OR just copy the request_token value (the XXXX part) below.")
    print()
    print("=" * 70)

    try:
        webbrowser.open(login_url)
    except Exception:
        pass  # browser not available — user copies manually

    raw = input("\n  Paste the redirect URL or just the request_token here:\n  > ").strip()

    # Extract request_token from full URL or accept bare token
    request_token = ""
    if "request_token=" in raw:
        import re
        m = re.search(r"request_token=([A-Za-z0-9]+)", raw)
        if m:
            request_token = m.group(1)
    else:
        request_token = raw  # assume bare token was pasted

    if not request_token:
        logger.error("Could not extract request_token from input.")
        return False

    logger.info(f"Exchanging request_token for access_token...")
    try:
        token = zerodha_client.generate_session(request_token)
        if token:
            logger.info(f"✓ Access token acquired and saved to .env")
            return True
        else:
            logger.error("generate_session returned empty token")
            return False
    except Exception as e:
        logger.error(f"Session generation failed: {e}")
        return False


# ─── Step 2: Instruments ───────────────────────────────────────────────────────

def fill_instruments():
    logger.info("─" * 60)
    logger.info("[1/4] Fetching instruments (NSE + NFO)...")
    try:
        from pipelines.historical_data_pipeline import HistoricalDataPipeline
        pipe = HistoricalDataPipeline()
        pipe.populate_instruments()
        logger.info("✓ Instruments populated")
        return True
    except Exception as e:
        logger.error(f"Instruments step failed: {e}")
        return False


# ─── Step 3 + 4: Historical 3m & daily candles ────────────────────────────────

def fill_historical():
    logger.info("─" * 60)
    logger.info("[2/4] Fetching last 30 trading days — 3-min candles...")
    try:
        from pipelines.historical_data_pipeline import HistoricalDataPipeline
        pipe = HistoricalDataPipeline()
        trading_days = pipe.get_trading_days(config.data.historical_days)
        logger.info(f"      Date range: {trading_days[0]}  →  {trading_days[-1]}")
        pipe.fetch_nifty_3m_candles(trading_days)
        logger.info("✓ 3-min candles populated")

        logger.info("[3/4] Fetching daily OHLC data...")
        pipe.fetch_daywise_data(trading_days)
        logger.info("✓ Daily data populated")
        return True
    except Exception as e:
        logger.error(f"Historical data step failed: {e}")
        return False


# ─── Step 5: Features ─────────────────────────────────────────────────────────

def fill_features():
    logger.info("─" * 60)
    logger.info("[4/4] Calculating technical features...")
    try:
        from pipelines.critical_feature_calculator import CriticalFeatureCalculator
        calc = CriticalFeatureCalculator()
        calc.run()
        logger.info("✓ Features calculated")
        return True
    except Exception as e:
        # Features failing is non-fatal — data is still useful
        logger.warning(f"Feature calculation failed (non-fatal): {e}")
        return True


# ─── Row-count summary ─────────────────────────────────────────────────────────

def print_summary():
    logger.info("─" * 60)
    logger.info("DATABASE SUMMARY")
    try:
        from utils.database import db
        tables = {
            "instrument_master":  "SELECT COUNT(*) AS n FROM instrument_master",
            "nifty_3m_candle":    "SELECT COUNT(*) AS n FROM nifty_3m_candle",
            "nifty_daywise_data": "SELECT COUNT(*) AS n FROM nifty_daywise_data",
        }
        for tbl, q in tables.items():
            try:
                r = db.execute_query(q)
                n = r[0]["n"] if r else "?"
                logger.info(f"  {tbl:<25} {n:>8} rows")
            except Exception as e:
                logger.warning(f"  {tbl:<25} ERROR: {e}")
    except Exception as e:
        logger.warning(f"Summary query failed: {e}")


# ─── Main ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Fill trading database from Zerodha")
    parser.add_argument(
        "--skip-login", action="store_true",
        help="Skip OAuth flow if access token is already in .env"
    )
    parser.add_argument(
        "--data-only", action="store_true",
        help="Skip instruments, only fetch candles + features"
    )
    args = parser.parse_args()

    print()
    print("=" * 60)
    print("  TRADING SYSTEM — DATABASE FILL")
    print("  Using Zerodha API key:", config.zerodha.api_key or "NOT SET")
    print("  User ID:              ", config.zerodha.user_id or "NOT SET")
    print("=" * 60)
    print()

    # Step 1: auth
    if not authenticate(skip_login=args.skip_login):
        print("\n❌  Authentication failed. Exiting.")
        sys.exit(1)

    ok = True

    # Step 2: instruments
    if not args.data_only:
        ok = fill_instruments() and ok

    # Step 3+4: historical data
    ok = fill_historical() and ok

    # Step 5: features
    fill_features()

    # Summary
    print_summary()

    print()
    if ok:
        print("=" * 60)
        print("  ✅  ALL DONE — database is ready for model training!")
        print("  Next: go to Dashboard → Train Model on 30 Sessions")
        print("=" * 60)
    else:
        print("=" * 60)
        print("  ⚠️  Completed with some errors (see log above)")
        print("=" * 60)
    print()


if __name__ == "__main__":
    main()
