"""
AUTO DAILY DATA FETCHER
=======================
Automatically fills 2 daily manual tables by scraping NSE and Yahoo Finance.
Run this every morning at 9:00 AM (or it's called automatically by daily_nifty_job.py).

Tables filled:
    1. pre_market_sentiment  — SGX Nifty, global cues, gap up/down (from Yahoo Finance)
    2. fii_dii_data_daily    — FII/DII buy/sell data (from NSE India)

Usage:
    python scripts/auto_daily_data.py              # Run for today
    python scripts/auto_daily_data.py --date 2025-01-15  # Run for specific date
    python scripts/auto_daily_data.py --backfill 30      # Fill last 30 trading days
"""

import sys
import os
import time
import argparse
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import psycopg2
import requests
from dotenv import load_dotenv
from loguru import logger

load_dotenv()

# ─── Optional: yfinance for SGX Nifty / global indices
try:
    import yfinance as yf
    HAS_YFINANCE = True
except ImportError:
    HAS_YFINANCE = False
    logger.warning("yfinance not installed. Install with: pip install yfinance")


def get_db_connection():
    return psycopg2.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=os.getenv("DB_PORT", "5432"),
        dbname=os.getenv("DB_NAME", "trading_db"),
        user=os.getenv("DB_USER", "postgres"),
        password=os.getenv("DB_PASSWORD", ""),
    )


def is_trading_day(conn, trade_date: date) -> bool:
    """Check if given date is a trading day in our calendar."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT is_trading_day FROM trading_calendar WHERE trade_date = %s",
            (trade_date,)
        )
        row = cur.fetchone()
        if row is None:
            # If not in calendar, assume weekdays are trading days
            return trade_date.weekday() < 5
        return row[0]


# ─── PART 1: pre_market_sentiment ─────────────────────────────────────────

def fetch_nifty_previous_close() -> float | None:
    """Fetch previous close of NIFTY 50 from Yahoo Finance (^NSEI)."""
    if not HAS_YFINANCE:
        return None
    try:
        ticker = yf.Ticker("^NSEI")
        hist = ticker.history(period="5d")
        if not hist.empty:
            return float(hist["Close"].iloc[-1])
    except Exception as e:
        logger.warning(f"Yahoo Finance NIFTY fetch failed: {e}")
    return None


def fetch_sgx_nifty() -> dict:
    """
    Approximate SGX Nifty from Yahoo Finance.
    Uses NIFTY50 futures (NIFTY50.NS proxy) or the spot index.
    Returns dict with sgx_nifty, previous_close, gap info.
    """
    result = {"sgx_nifty": None, "previous_close": None, "gap_points": 0.0, "gap_pct": 0.0}

    if not HAS_YFINANCE:
        return result

    try:
        # Get NIFTY 50 spot — last 5 days to calculate gap
        ticker = yf.Ticker("^NSEI")
        hist = ticker.history(period="5d", interval="1d")

        if len(hist) >= 2:
            prev_close = float(hist["Close"].iloc[-2])
            last_close = float(hist["Close"].iloc[-1])
            result["previous_close"] = prev_close
            result["sgx_nifty"] = last_close  # Best approximation available
            result["gap_points"] = round(last_close - prev_close, 2)
            result["gap_pct"] = round((last_close - prev_close) / prev_close * 100, 3)
    except Exception as e:
        logger.warning(f"SGX Nifty fetch failed: {e}")

    return result


def fetch_global_sentiment() -> dict:
    """Fetch global market sentiment from Yahoo Finance (S&P 500, DOW, Nasdaq, VIX)."""
    result = {"sp500_change": 0.0, "dow_change": 0.0, "vix": 20.0, "usd_inr": 83.0}

    if not HAS_YFINANCE:
        return result

    symbols = {
        "sp500": "^GSPC",
        "dow": "^DJI",
        "vix": "^VIX",
        "usd_inr": "USDINR=X",
    }

    for key, symbol in symbols.items():
        try:
            hist = yf.Ticker(symbol).history(period="2d", interval="1d")
            if len(hist) >= 2:
                prev = float(hist["Close"].iloc[-2])
                curr = float(hist["Close"].iloc[-1])
                if key in ("sp500", "dow"):
                    result[f"{key}_change"] = round((curr - prev) / prev * 100, 3)
                else:
                    result[key] = round(curr, 2)
        except Exception as e:
            logger.debug(f"Failed to fetch {symbol}: {e}")

    return result


def determine_sentiment(gap_pct: float, sp500_change: float) -> str:
    """Determine pre-market sentiment from gap and global cues."""
    if gap_pct > 0.5 and sp500_change > 0:
        return "VERY_BULLISH"
    elif gap_pct > 0.2 or sp500_change > 0.3:
        return "BULLISH"
    elif gap_pct < -0.5 and sp500_change < 0:
        return "VERY_BEARISH"
    elif gap_pct < -0.2 or sp500_change < -0.3:
        return "BEARISH"
    else:
        return "NEUTRAL"


def fill_pre_market_sentiment(conn, trade_date: date):
    """Fetch and insert pre_market_sentiment for given date."""
    logger.info(f"Fetching pre-market sentiment for {trade_date}...")

    nifty_data  = fetch_sgx_nifty()
    global_data = fetch_global_sentiment()

    sgx_nifty    = nifty_data.get("sgx_nifty")
    prev_close   = nifty_data.get("previous_close")
    gap_points   = nifty_data.get("gap_points", 0.0)
    gap_pct      = nifty_data.get("gap_pct", 0.0)
    sentiment    = determine_sentiment(gap_pct, global_data.get("sp500_change", 0.0))

    # Sentiment score: -10 to +10 scale
    sentiment_score = min(10, max(-10, round(gap_pct * 4 + global_data.get("sp500_change", 0) * 2, 1)))

    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO pre_market_sentiment (
                trade_date, sgx_nifty, sgx_return, gap_up_down_points,
                gap_up_down_percent, pre_open_trend, news_sentiment_score,
                predicted_open_price, predicted_trend
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (trade_date) DO UPDATE SET
                sgx_nifty           = EXCLUDED.sgx_nifty,
                sgx_return          = EXCLUDED.sgx_return,
                gap_up_down_points  = EXCLUDED.gap_up_down_points,
                gap_up_down_percent = EXCLUDED.gap_up_down_percent,
                pre_open_trend      = EXCLUDED.pre_open_trend,
                news_sentiment_score= EXCLUDED.news_sentiment_score,
                predicted_open_price= EXCLUDED.predicted_open_price,
                predicted_trend     = EXCLUDED.predicted_trend
        """, (
            trade_date,
            sgx_nifty,
            gap_pct,
            gap_points,
            gap_pct,
            sentiment,
            sentiment_score,
            sgx_nifty,  # predicted open ≈ SGX close
            "UP" if gap_pct > 0 else "DOWN",
        ))

    logger.info(f"  ✓ pre_market_sentiment: SGX={sgx_nifty}, gap={gap_points:+.1f} pts ({gap_pct:+.2f}%), sentiment={sentiment}")


# ─── PART 2: fii_dii_data_daily ───────────────────────────────────────────

def fetch_fii_dii_from_nse(trade_date: date) -> dict | None:
    """
    Fetch FII/DII data from NSE India API.
    NSE requires a session cookie obtained from visiting the main page first.
    """
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "gzip, deflate, br",
        "Connection": "keep-alive",
        "Referer": "https://www.nseindia.com/",
    })

    # Step 1: Initialize session by visiting NSE homepage (required for cookies)
    try:
        session.get("https://www.nseindia.com", timeout=10)
        time.sleep(1)
        session.get("https://www.nseindia.com/market-data/live-equity-market", timeout=10)
        time.sleep(1)
    except Exception as e:
        logger.warning(f"NSE session init failed: {e}")
        return None

    # Step 2: Fetch FII/DII data
    date_str = trade_date.strftime("%d-%b-%Y")  # Format: 15-Jan-2025
    url = f"https://www.nseindia.com/api/fiidiiTradeReact?startDate={date_str}&endDate={date_str}"

    try:
        response = session.get(url, timeout=15)
        if response.status_code == 200:
            data = response.json()
            if data and len(data) > 0:
                # NSE returns list of entries; parse FII and DII rows
                fii_row = next((d for d in data if d.get("category", "").upper() == "FII/FPI"), None)
                dii_row = next((d for d in data if d.get("category", "").upper() == "DII"), None)

                result = {}
                if fii_row:
                    result["fii_buy"]  = float(fii_row.get("buyValue", 0) or 0)
                    result["fii_sell"] = float(fii_row.get("sellValue", 0) or 0)
                if dii_row:
                    result["dii_buy"]  = float(dii_row.get("buyValue", 0) or 0)
                    result["dii_sell"] = float(dii_row.get("sellValue", 0) or 0)

                if result:
                    result["net_flow"] = (result.get("fii_buy", 0) - result.get("fii_sell", 0) +
                                          result.get("dii_buy", 0) - result.get("dii_sell", 0))
                    logger.info(f"  NSE FII/DII: FII net={(result.get('fii_buy',0)-result.get('fii_sell',0)):+.0f} Cr, "
                                f"DII net={(result.get('dii_buy',0)-result.get('dii_sell',0)):+.0f} Cr")
                    return result

        logger.warning(f"NSE FII/DII returned status {response.status_code} for {date_str}")
    except Exception as e:
        logger.warning(f"NSE FII/DII fetch failed: {e}")

    return None


def fill_fii_dii_data(conn, trade_date: date):
    """Fetch and insert fii_dii_data_daily for given date."""
    logger.info(f"Fetching FII/DII data for {trade_date}...")

    data = fetch_fii_dii_from_nse(trade_date)

    if data is None:
        logger.warning(f"  Could not fetch FII/DII data for {trade_date}. Fill manually from: "
                       f"https://nseindia.com/products-services/institutional-investment-in-securities")
        return False

    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO fii_dii_data_daily (trade_date, fii_buy, fii_sell, dii_buy, dii_sell, net_flow)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (trade_date) DO UPDATE SET
                fii_buy  = EXCLUDED.fii_buy,
                fii_sell = EXCLUDED.fii_sell,
                dii_buy  = EXCLUDED.dii_buy,
                dii_sell = EXCLUDED.dii_sell,
                net_flow = EXCLUDED.net_flow
        """, (
            trade_date,
            data.get("fii_buy", 0),
            data.get("fii_sell", 0),
            data.get("dii_buy", 0),
            data.get("dii_sell", 0),
            data.get("net_flow", 0),
        ))

    logger.info(f"  ✓ fii_dii_data_daily saved for {trade_date}")
    return True


# ─── MAIN ─────────────────────────────────────────────────────────────────

def get_last_n_trading_days(n: int) -> list[date]:
    """Get the last N weekdays (approximate trading days)."""
    days = []
    current = date.today() - timedelta(days=1)
    while len(days) < n:
        if current.weekday() < 5:
            days.append(current)
        current -= timedelta(days=1)
    return days


def run(target_date: date, conn):
    logger.info(f"\n{'─'*50}")
    logger.info(f"AUTO DAILY DATA FILL — {target_date}")
    logger.info(f"{'─'*50}")

    if not is_trading_day(conn, target_date):
        logger.info(f"  {target_date} is not a trading day. Skipping.")
        return

    fill_pre_market_sentiment(conn, target_date)
    time.sleep(2)  # Be polite between requests
    fill_fii_dii_data(conn, target_date)
    conn.commit()
    logger.info(f"  ✓ Done for {target_date}")


def main():
    parser = argparse.ArgumentParser(description="Auto-fill daily market data into DB")
    parser.add_argument("--date", help="Date to fill (YYYY-MM-DD), default: today", default=None)
    parser.add_argument("--backfill", type=int, help="Fill last N trading days", default=None)
    args = parser.parse_args()

    if not HAS_YFINANCE:
        print("\n⚠  yfinance not installed. Install it for market data:")
        print("   pip install yfinance\n")

    try:
        conn = get_db_connection()
        conn.autocommit = False

        if args.backfill:
            days = get_last_n_trading_days(args.backfill)
            logger.info(f"Backfilling {len(days)} trading days...")
            for d in reversed(days):
                run(d, conn)
                time.sleep(2)
        elif args.date:
            target = datetime.strptime(args.date, "%Y-%m-%d").date()
            run(target, conn)
        else:
            run(date.today(), conn)

        conn.close()
        logger.info("\n✓ All done.")

    except psycopg2.Error as e:
        logger.error(f"Database error: {e}")
        sys.exit(1)
    except KeyboardInterrupt:
        logger.info("Cancelled.")
        sys.exit(0)


if __name__ == "__main__":
    main()
