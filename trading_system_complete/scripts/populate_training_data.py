"""
MASTER TRAINING DATA POPULATOR
================================
One script to fill ALL database tables needed for model training.

What this does (in order):
  1. Fill trading_calendar         — last 45 trading days (weekdays, minus known holidays)
  2. Authenticate Zerodha          — OAuth flow (or skip if token already in .env)
  3. Fill instrument_master        — NSE + NFO instruments
  4. Fill nifty_3m_candle          — 3-min OHLCV + indicators (30 days, from Zerodha)
  5. Fill nifty_daywise_data       — Daily OHLCV + indicators  (30 days, from Zerodha)
  6. Fill nifty_sr_actuals         — Derived from nifty_daywise_data
  7. Fill nifty_metrics_daily      — Derived from nifty_daywise_data
  8. Fill pre_market_sentiment     — 30-day backfill (Yahoo Finance)
  9. Fill fii_dii_data_daily       — 30-day backfill (NSE API)
 10. Fill global market data       — Enrich nifty_3m_candle & daywise with Dow/S&P/VIX/Gold
 11. Build master_trading_feature_table — Join everything together

Usage:
    python scripts/populate_training_data.py
    python scripts/populate_training_data.py --skip-login    # if access token already in .env
    python scripts/populate_training_data.py --days 45       # how many trading days back
    python scripts/populate_training_data.py --no-zerodha    # skip Zerodha (only fill free data)
"""

import sys
import os
import argparse
import time
import webbrowser
import re
from datetime import date, datetime, timedelta
from typing import List, Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

import psycopg2
from psycopg2.extras import execute_batch
from loguru import logger

logger.remove()
logger.add(sys.stdout, level="INFO",
           format="<green>{time:HH:mm:ss}</green> | <level>{level: <8}</level> | {message}")

# ─── DB helpers ────────────────────────────────────────────────────────────────

def get_conn():
    return psycopg2.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=os.getenv("DB_PORT", "5432"),
        dbname=os.getenv("DB_NAME", "trading_db"),
        user=os.getenv("DB_USER", "postgres"),
        password=os.getenv("DB_PASSWORD", ""),
    )


def row_count(conn, table: str) -> int:
    with conn.cursor() as cur:
        cur.execute(f"SELECT COUNT(*) FROM {table}")
        return cur.fetchone()[0]


# ─── NSE known holidays 2025-2026 (add more as needed) ────────────────────────
NSE_HOLIDAYS = {
    # 2026
    date(2026, 1, 26),  # Republic Day
    date(2026, 3,  2),  # Mahashivratri
    date(2026, 3, 25),  # Holi
    date(2026, 4,  2),  # Ram Navami
    date(2026, 4, 10),  # Good Friday
    date(2026, 4, 14),  # Dr. Ambedkar Jayanti
    date(2026, 4, 21),  # Baisakhi
    # 2025
    date(2025, 1, 26),
    date(2025, 2, 26),
    date(2025, 3, 14),
    date(2025, 3, 31),
    date(2025, 4, 10),
    date(2025, 4, 14),
    date(2025, 4, 18),
    date(2025, 5,  1),
    date(2025, 8, 15),
    date(2025, 8, 27),
    date(2025, 10,  2),
    date(2025, 10, 21),
    date(2025, 10, 22),
    date(2025, 10, 23),
    date(2025, 11,  5),
    date(2025, 12, 25),
}

# NSE monthly expiry Thursdays (last Thursday of each month) — approximate
def get_nse_expiry_thursdays(start: date, end: date) -> set:
    """Return set of last Thursdays (NSE monthly expiry) in range."""
    expiries = set()
    d = start.replace(day=1)
    while d <= end:
        # Last Thursday of the month
        import calendar
        last_day = calendar.monthrange(d.year, d.month)[1]
        last_date = date(d.year, d.month, last_day)
        # Walk backwards to find last Thursday (weekday=3)
        while last_date.weekday() != 3:
            last_date -= timedelta(days=1)
        expiries.add(last_date)
        # Move to next month
        if d.month == 12:
            d = date(d.year + 1, 1, 1)
        else:
            d = date(d.year, d.month + 1, 1)
    return expiries


# ═══════════════════════════════════════════════════════════════════════════════
# STEP 1 — Trading Calendar
# ═══════════════════════════════════════════════════════════════════════════════

def fill_trading_calendar(conn, days: int = 45):
    logger.info("─" * 60)
    logger.info(f"[STEP 1] Filling trading_calendar — last {days} trading days")
    today = date.today()
    start = today - timedelta(days=days + 20)  # buffer for weekends

    expiries = get_nse_expiry_thursdays(start, today)
    rows = []
    current = start

    while current <= today:
        is_weekend = current.weekday() >= 5
        is_holiday = current in NSE_HOLIDAYS
        is_trading = (not is_weekend) and (not is_holiday)
        is_expiry = (current in expiries) and is_trading
        holiday_name = None
        if is_holiday:
            holiday_name = "NSE Holiday"

        rows.append((
            current,                     # trade_date
            is_trading,                  # is_trading_day
            is_holiday,                  # is_holiday
            is_expiry,                   # is_expiry_day
            datetime.strptime("09:15", "%H:%M").time(),  # market_open
            datetime.strptime("15:30", "%H:%M").time(),  # market_close
            datetime.strptime("09:00", "%H:%M").time(),  # pre_open_start
            datetime.strptime("09:15", "%H:%M").time(),  # pre_open_end
            False,                       # special_session_flag
            holiday_name,               # holiday_name
        ))
        current += timedelta(days=1)

    with conn.cursor() as cur:
        execute_batch(cur, """
            INSERT INTO trading_calendar
                (trade_date, is_trading_day, is_holiday, is_expiry_day,
                 market_open_time, market_close_time,
                 pre_open_start, pre_open_end,
                 special_session_flag, holiday_name)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (trade_date) DO UPDATE SET
                is_trading_day     = EXCLUDED.is_trading_day,
                is_holiday         = EXCLUDED.is_holiday,
                is_expiry_day      = EXCLUDED.is_expiry_day,
                market_open_time   = EXCLUDED.market_open_time,
                market_close_time  = EXCLUDED.market_close_time,
                holiday_name       = EXCLUDED.holiday_name
        """, rows, page_size=200)
    conn.commit()
    logger.info(f"  ✓ trading_calendar: {row_count(conn, 'trading_calendar')} total rows")


# ═══════════════════════════════════════════════════════════════════════════════
# STEP 2 — Zerodha Authentication
# ═══════════════════════════════════════════════════════════════════════════════

def authenticate_zerodha(skip_login: bool = False) -> bool:
    """Ensure access token is available. Returns True on success."""
    from config.settings import config
    from utils.zerodha_client import zerodha_client

    if zerodha_client.is_connected:
        logger.info("  ✓ Already connected (access token found in .env)")
        return True

    if skip_login:
        logger.error("  --skip-login set but no valid access token in .env")
        return False

    if not zerodha_client.is_configured:
        logger.error("  Zerodha credentials not configured in .env")
        return False

    login_url = zerodha_client.login_url()
    print()
    print("=" * 70)
    print("  ZERODHA LOGIN REQUIRED")
    print("=" * 70)
    print(f"\n  1. Opening browser: {login_url}")
    print("  2. Login with Zerodha ID + password + TOTP.")
    print("  3. After redirect, COPY the full URL from address bar.")
    print("     (URL looks like: http://127.0.0.1:8000/api/zerodha/callback?request_token=XXX)")
    print("  4. Paste it (or just the token) below.")
    print("=" * 70)

    try:
        webbrowser.open(login_url)
    except Exception:
        pass

    raw = input("\n  Paste redirect URL or request_token:\n  > ").strip()
    request_token = ""
    if "request_token=" in raw:
        m = re.search(r"request_token=([A-Za-z0-9]+)", raw)
        if m:
            request_token = m.group(1)
    else:
        request_token = raw

    if not request_token:
        logger.error("  Could not extract request_token.")
        return False

    try:
        token = zerodha_client.generate_session(request_token)
        if token:
            logger.info("  ✓ Access token acquired and saved to .env")
            return True
        logger.error("  generate_session returned empty token")
        return False
    except Exception as e:
        logger.error(f"  Session generation failed: {e}")
        return False


# ═══════════════════════════════════════════════════════════════════════════════
# STEP 3+4+5 — Instruments + 3m Candles + Daily Data (via existing pipeline)
# ═══════════════════════════════════════════════════════════════════════════════

def fill_zerodha_data(days: int = 30) -> bool:
    """Reuse HistoricalDataPipeline to fill instruments + candles + daily."""
    from config.settings import config
    from pipelines.historical_data_pipeline import HistoricalDataPipeline

    logger.info("─" * 60)
    logger.info("[STEP 3] Fetching Zerodha instruments...")
    try:
        pipe = HistoricalDataPipeline()
        pipe.populate_instruments()
        logger.info("  ✓ Instruments populated")
    except Exception as e:
        logger.error(f"  Instruments failed: {e}")
        return False

    logger.info("[STEP 4] Fetching 3-minute NIFTY candles...")
    try:
        trading_days = pipe.get_trading_days(days)
        logger.info(f"  Date range: {trading_days[0]}  →  {trading_days[-1]}")
        pipe.fetch_nifty_3m_candles(trading_days)
        logger.info("  ✓ 3-min candles populated")
    except Exception as e:
        logger.error(f"  3m candles failed: {e}")
        return False

    logger.info("[STEP 5] Fetching daily OHLC data...")
    try:
        pipe.fetch_daywise_data(trading_days)
        logger.info("  ✓ Daily data populated")
    except Exception as e:
        logger.error(f"  Daily data failed: {e}")
        return False

    return True


# ═══════════════════════════════════════════════════════════════════════════════
# STEP 6 — nifty_sr_actuals (derived from nifty_daywise_data)
# ═══════════════════════════════════════════════════════════════════════════════

def fill_nifty_sr_actuals(conn):
    logger.info("─" * 60)
    logger.info("[STEP 6] Filling nifty_sr_actuals from nifty_daywise_data...")
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO nifty_sr_actuals (date, open, high, low, close, volume, data_source)
            SELECT
                candle_date,
                open_price,
                high_price,
                low_price,
                close_price,
                volume,
                'zerodha'
            FROM nifty_daywise_data
            ON CONFLICT (date) DO UPDATE SET
                open         = EXCLUDED.open,
                high         = EXCLUDED.high,
                low          = EXCLUDED.low,
                close        = EXCLUDED.close,
                volume       = EXCLUDED.volume,
                updated_at   = NOW()
        """)
    conn.commit()
    logger.info(f"  ✓ nifty_sr_actuals: {row_count(conn, 'nifty_sr_actuals')} rows")


# ═══════════════════════════════════════════════════════════════════════════════
# STEP 7 — nifty_metrics_daily (derived from nifty_daywise_data)
# ═══════════════════════════════════════════════════════════════════════════════

def fill_nifty_metrics_daily(conn):
    logger.info("─" * 60)
    logger.info("[STEP 7] Filling nifty_metrics_daily from nifty_daywise_data...")
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO nifty_metrics_daily
                (date, open_price, close_price, high_price, low_price,
                 volatility_pct, direction)
            SELECT
                candle_date,
                open_price,
                close_price,
                high_price,
                low_price,
                ROUND(((high_price - low_price) / NULLIF(close_price, 0)) * 100, 2),
                CASE
                    WHEN close_price > open_price THEN 'UP'
                    WHEN close_price < open_price THEN 'DOWN'
                    ELSE 'NEUTRAL'
                END
            FROM nifty_daywise_data
            ON CONFLICT (date) DO UPDATE SET
                open_price    = EXCLUDED.open_price,
                close_price   = EXCLUDED.close_price,
                high_price    = EXCLUDED.high_price,
                low_price     = EXCLUDED.low_price,
                volatility_pct= EXCLUDED.volatility_pct,
                direction     = EXCLUDED.direction,
                updated_at    = NOW()
        """)
    conn.commit()
    logger.info(f"  ✓ nifty_metrics_daily: {row_count(conn, 'nifty_metrics_daily')} rows")


# ═══════════════════════════════════════════════════════════════════════════════
# STEP 8+9 — pre_market_sentiment + fii_dii_data_daily backfill
# ═══════════════════════════════════════════════════════════════════════════════

def backfill_auto_data(days: int = 30):
    logger.info("─" * 60)
    logger.info(f"[STEP 8+9] Backfilling pre_market_sentiment + fii_dii_data_daily ({days} days)...")
    try:
        from scripts.auto_daily_data import (
            get_last_n_trading_days, run as auto_run, get_db_connection
        )
        conn2 = get_db_connection()
        conn2.autocommit = False
        trading_days = get_last_n_trading_days(days)
        for d in reversed(trading_days):
            try:
                auto_run(d, conn2)
            except Exception as e:
                logger.warning(f"  auto_daily_data failed for {d}: {e}")
                conn2.rollback()
            time.sleep(1)
        conn2.close()
        logger.info("  ✓ pre_market_sentiment + fii_dii backfill done")
    except Exception as e:
        logger.warning(f"  auto_daily_data backfill error (non-fatal): {e}")


# ═══════════════════════════════════════════════════════════════════════════════
# STEP 10 — Global market data enrichment (Yahoo Finance)
# ═══════════════════════════════════════════════════════════════════════════════

def enrich_global_market_data(conn, days: int = 35):
    """
    Fetch global indices from Yahoo Finance.
    - Updates vix_index in nifty_daywise_data
    - Updates all global columns directly in master_trading_feature_table (by date)
    """
    logger.info("─" * 60)
    logger.info("[STEP 10] Enriching global market data (Yahoo Finance)...")
    try:
        import yfinance as yf
        import pandas as pd
        import math
    except ImportError:
        logger.warning("  yfinance not installed — skipping global data (pip install yfinance)")
        return

    symbols = {
        "dow":      ("^DJI",     "dow_return",      True),
        "sp500":    ("^GSPC",    "sp500_return",     True),
        "nasdaq":   ("^IXIC",    "nasdaq_return",    True),
        "nikkei":   ("^N225",    "nikkei_return",    True),
        "hangseng": ("^HSI",     "hang_seng_return", True),
        "vix":      ("^VIX",     "vix_index",        False),
        "gold":     ("GC=F",     "gold_price",       False),
        "crude":    ("CL=F",     "crude_oil_price",  False),
        "usdinr":   ("USDINR=X", "usd_inr",          False),
        "dxy":      ("DX-Y.NYB", "dollar_index_dxy", False),
        "us10y":    ("^TNX",     "us_bond_10y_yield",False),
    }

    end_date = date.today()
    start_date = end_date - timedelta(days=days + 10)

    global_df = pd.DataFrame()
    for name, (ticker_sym, col, is_return) in symbols.items():
        try:
            t = yf.Ticker(ticker_sym)
            hist = t.history(start=str(start_date), end=str(end_date + timedelta(days=1)), interval="1d")
            if hist.empty:
                continue
            hist.index = pd.to_datetime(hist.index).date
            series = hist["Close"].rename(col)
            if is_return:
                series = (series.pct_change() * 100).round(4)
            else:
                series = series.round(2)
            if global_df.empty:
                global_df = series.to_frame()
            else:
                global_df = global_df.join(series.to_frame(), how="outer")
            logger.info(f"  ✓ {name} ({ticker_sym}): {len(hist)} rows")
        except Exception as e:
            logger.warning(f"  {name} fetch failed: {e}")

    if global_df.empty:
        logger.warning("  No global data fetched")
        return

    global_df = global_df.dropna(how="all")

    # 1. Update vix_index in nifty_daywise_data
    if "vix_index" in global_df.columns:
        vix_updated = 0
        with conn.cursor() as cur:
            for idx_date, row in global_df.iterrows():
                val = row.get("vix_index")
                if val is not None and not (isinstance(val, float) and math.isnan(val)):
                    cur.execute(
                        "UPDATE nifty_daywise_data SET vix_index = %s WHERE candle_date = %s",
                        (float(val), idx_date)
                    )
                    vix_updated += cur.rowcount
        conn.commit()
        logger.info(f"  ✓ vix_index updated in {vix_updated} nifty_daywise_data rows")

    # 2. Update all global columns directly in master_trading_feature_table (match by date)
    master_global_cols = [
        "dow_return", "sp500_return", "nasdaq_return", "nikkei_return",
        "hang_seng_return", "vix_index", "gold_price", "crude_oil_price",
        "usd_inr", "dollar_index_dxy", "us_bond_10y_yield"
    ]
    update_cols = [c for c in global_df.columns if c in master_global_cols]
    master_updated = 0
    with conn.cursor() as cur:
        for idx_date, row in global_df.iterrows():
            set_clauses = []
            vals = []
            for col in update_cols:
                val = row.get(col)
                if val is not None and not (isinstance(val, float) and math.isnan(val)):
                    set_clauses.append(f"{col} = %s")
                    vals.append(float(val))
            if not set_clauses:
                continue
            vals.append(idx_date)
            cur.execute(
                f"UPDATE master_trading_feature_table "
                f"SET {', '.join(set_clauses)} "
                f"WHERE candle_time::date = %s",
                vals
            )
            master_updated += cur.rowcount
    conn.commit()
    logger.info(f"  ✓ Global data enriched {master_updated} rows in master_trading_feature_table")


# ═══════════════════════════════════════════════════════════════════════════════
# STEP 11 — Build master_trading_feature_table from nifty_3m_candle + enrichments
# ═══════════════════════════════════════════════════════════════════════════════

def build_master_feature_table(conn):
    """
    Populate master_trading_feature_table by joining:
      - nifty_3m_candle  (price + indicators)
      - nifty_daywise_data (daily OHLC + global indices)
      - pre_market_sentiment (gap, sentiment score)
      - fii_dii_data_daily (FII/DII flows)
    """
    logger.info("─" * 60)
    logger.info("[STEP 11] Building master_trading_feature_table...")

    # Check if we have source data
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM nifty_3m_candle")
        cnt = cur.fetchone()[0]
    if cnt == 0:
        logger.warning("  nifty_3m_candle is empty — skipping master feature build")
        return

    insert_sql = """
        INSERT INTO master_trading_feature_table (
            candle_time,
            open_price, high_price, low_price, close_price, volume,
            vwap, rsi_14, adx_14, atr_14,
            ema_5, ema_20, ema_50, ma_8, ma_21,
            day_open, day_high, day_low,
            close_return, candle_body, candle_wick,
            lag_close_1, lag_close_2, lag_close_3,
            rolling_vol_5, rolling_corr_price_volume,
            day_of_week, minutes_since_open, time_block, is_expiry,
            vix_index,
            sgx_return, gap_up_down_percent,
            predicted_open_price, predicted_trend, news_sentiment_score
        )
        SELECT
            c.candle_time,
            c.open_price, c.high_price, c.low_price, c.close_price, c.volume,
            c.vwap, c.rsi_14, c.adx_14, c.atr_14,
            c.ema_5, c.ema_20, c.ema_50, c.ma_8, c.ma_21,
            d.open_price  AS day_open,
            d.high_price  AS day_high,
            d.low_price   AS day_low,
            c.close_return, c.candle_body, c.candle_wick,
            c.lag_close_1, c.lag_close_2, c.lag_close_3,
            c.rolling_vol_5, c.rolling_corr_price_volume,
            c.day_of_week, c.minutes_since_open, c.time_block,
            COALESCE(tc.is_expiry_day, FALSE) AS is_expiry,
            d.vix_index,
            pms.sgx_return,
            pms.gap_up_down_percent,
            pms.predicted_open_price,
            pms.predicted_trend,
            pms.news_sentiment_score
        FROM nifty_3m_candle c
        LEFT JOIN nifty_daywise_data    d   ON d.candle_date  = c.candle_time::date
        LEFT JOIN trading_calendar      tc  ON tc.trade_date  = c.candle_time::date
        LEFT JOIN pre_market_sentiment  pms ON pms.trade_date = c.candle_time::date
        ON CONFLICT (candle_time) DO UPDATE SET
            open_price          = EXCLUDED.open_price,
            high_price          = EXCLUDED.high_price,
            low_price           = EXCLUDED.low_price,
            close_price         = EXCLUDED.close_price,
            volume              = EXCLUDED.volume,
            vwap                = EXCLUDED.vwap,
            rsi_14              = EXCLUDED.rsi_14,
            adx_14              = EXCLUDED.adx_14,
            atr_14              = EXCLUDED.atr_14,
            ema_5               = EXCLUDED.ema_5,
            ema_20              = EXCLUDED.ema_20,
            ema_50              = EXCLUDED.ema_50,
            ma_8                = EXCLUDED.ma_8,
            ma_21               = EXCLUDED.ma_21,
            day_open            = EXCLUDED.day_open,
            day_high            = EXCLUDED.day_high,
            day_low             = EXCLUDED.day_low,
            close_return        = EXCLUDED.close_return,
            candle_body         = EXCLUDED.candle_body,
            candle_wick         = EXCLUDED.candle_wick,
            lag_close_1         = EXCLUDED.lag_close_1,
            lag_close_2         = EXCLUDED.lag_close_2,
            lag_close_3         = EXCLUDED.lag_close_3,
            rolling_vol_5       = EXCLUDED.rolling_vol_5,
            day_of_week         = EXCLUDED.day_of_week,
            minutes_since_open  = EXCLUDED.minutes_since_open,
            time_block          = EXCLUDED.time_block,
            is_expiry           = EXCLUDED.is_expiry,
            vix_index           = EXCLUDED.vix_index,
            sgx_return          = EXCLUDED.sgx_return,
            gap_up_down_percent = EXCLUDED.gap_up_down_percent,
            news_sentiment_score= EXCLUDED.news_sentiment_score
    """

    with conn.cursor() as cur:
        cur.execute(insert_sql)
        inserted = cur.rowcount
    conn.commit()
    logger.info(f"  ✓ master_trading_feature_table: {row_count(conn, 'master_trading_feature_table')} rows "
                f"({inserted} inserted/updated)")


def enrich_master_with_fii_dii(conn):
    """After master_trading_feature_table is built, enrich with FII/DII net flow."""
    logger.info("  Enriching master table with FII/DII net flow...")
    with conn.cursor() as cur:
        # We'll store net_flow in global_sentiment_score as a proxy if a dedicated column doesn't exist
        # Check if fii_net_flow column exists
        cur.execute("""
            SELECT column_name FROM information_schema.columns
            WHERE table_name='master_trading_feature_table' AND column_name='fii_net_flow'
        """)
        has_col = bool(cur.fetchone())

    if not has_col:
        logger.info("  (no fii_net_flow column in master table — skipping FII/DII enrichment)")
        return

    with conn.cursor() as cur:
        cur.execute("""
            UPDATE master_trading_feature_table m
            SET fii_net_flow = f.net_flow
            FROM fii_dii_data_daily f
            WHERE f.trade_date = m.candle_time::date
              AND m.fii_net_flow IS NULL
        """)
    conn.commit()
    logger.info("  ✓ FII/DII enrichment done")


# ═══════════════════════════════════════════════════════════════════════════════
# STEP 12 — Technical feature calculator (existing)
# ═══════════════════════════════════════════════════════════════════════════════

def run_feature_calculator():
    logger.info("─" * 60)
    logger.info("[STEP 12] Running FeatureImputer — backfilling ALL calculable columns …")
    try:
        from pipelines.feature_imputer import FeatureImputer
        imputer = FeatureImputer()
        imputer.backfill_all()
        logger.info("  ✓ FeatureImputer: all calculable columns backfilled")
    except Exception as e:
        logger.warning(f"  FeatureImputer (non-fatal): {e}")
        import traceback
        logger.debug(traceback.format_exc())


# ═══════════════════════════════════════════════════════════════════════════════
# SUMMARY
# ═══════════════════════════════════════════════════════════════════════════════

def print_summary(conn):
    logger.info("─" * 60)
    logger.info("DATABASE FILL SUMMARY")
    logger.info("─" * 60)

    key_tables = [
        "trading_calendar",
        "instrument_master",
        "nifty_3m_candle",
        "nifty_daywise_data",
        "nifty_sr_actuals",
        "nifty_metrics_daily",
        "pre_market_sentiment",
        "fii_dii_data_daily",
        "master_trading_feature_table",
    ]

    all_ok = True
    for tbl in key_tables:
        try:
            n = row_count(conn, tbl)
            status = "✓" if n > 0 else "⚠ EMPTY"
            if n == 0:
                all_ok = False
            logger.info(f"  {tbl:<38} {n:>8} rows  {status}")
        except Exception as e:
            logger.warning(f"  {tbl:<38} ERROR: {e}")
            all_ok = False

    logger.info("─" * 60)
    if all_ok:
        logger.info("  ✅  All key tables populated — ready for model training!")
        logger.info("  Next → Dashboard → Train Model → select last 30 sessions")
    else:
        logger.info("  ⚠️  Some tables still empty (see above).")
        logger.info("  If Zerodha tables are empty, re-run with a valid access token.")
    logger.info("─" * 60)


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(description="Populate all training data tables")
    parser.add_argument("--skip-login", action="store_true",
                        help="Skip Zerodha OAuth if token already in .env")
    parser.add_argument("--no-zerodha", action="store_true",
                        help="Skip Zerodha entirely (only fill free data sources)")
    parser.add_argument("--days", type=int, default=30,
                        help="Number of trading days to backfill (default: 30)")
    args = parser.parse_args()

    print()
    print("=" * 60)
    print("  TRADING SYSTEM — MASTER TRAINING DATA POPULATOR")
    print(f"  Target: last {args.days} trading days")
    print("=" * 60)
    print()

    conn = get_conn()

    # ── Step 1: Trading calendar ───────────────────────────────────────────
    fill_trading_calendar(conn, days=args.days + 15)

    # ── Steps 2-5: Zerodha data ────────────────────────────────────────────
    zerodha_ok = False
    if not args.no_zerodha:
        logger.info("─" * 60)
        logger.info("[STEP 2] Zerodha authentication...")
        zerodha_ok = authenticate_zerodha(skip_login=args.skip_login)

        if zerodha_ok:
            fill_zerodha_data(days=args.days)
        else:
            logger.warning("  Zerodha auth failed — skipping Zerodha steps")
    else:
        logger.info("[STEP 2-5] --no-zerodha flag set — skipping Zerodha steps")

    # ── Steps 6-7: Derived from daywise data ──────────────────────────────
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM nifty_daywise_data")
        daywise_cnt = cur.fetchone()[0]

    if daywise_cnt > 0:
        fill_nifty_sr_actuals(conn)
        fill_nifty_metrics_daily(conn)
    else:
        logger.warning("  nifty_daywise_data empty — skipping steps 6-7")

    # ── Steps 8-9: Pre-market sentiment + FII/DII backfill ────────────────
    backfill_auto_data(days=args.days)

    # ── Step 11: Build master feature table ───────────────────────────────
    build_master_feature_table(conn)
    enrich_master_with_fii_dii(conn)

    # ── Step 10: Global market data enrichment (after master table built) ─
    enrich_global_market_data(conn, days=args.days + 5)

    # ── Step 12: Feature calculator ───────────────────────────────────────
    run_feature_calculator()

    # ── Summary ───────────────────────────────────────────────────────────
    conn = get_conn()  # fresh connection for clean summary
    print_summary(conn)
    conn.close()
    print()


if __name__ == "__main__":
    main()
