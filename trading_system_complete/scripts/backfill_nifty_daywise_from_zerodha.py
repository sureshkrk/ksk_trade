"""
Backfill nifty_daywise_data from Zerodha in chunked windows.

Why this script exists:
- Zerodha historical API allows max 2000-day range per request.
- This script automatically chunks requests and fills ALL daily columns that can
  be derived from OHLCV (+ optional VIX join by date).

Usage:
  python scripts/backfill_nifty_daywise_from_zerodha.py
  python scripts/backfill_nifty_daywise_from_zerodha.py --from-date 2025-01-01
  python scripts/backfill_nifty_daywise_from_zerodha.py --from-date 2018-01-01 --to-date 2026-04-12
"""

import os
import sys
import argparse
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
from loguru import logger

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.database import db
from utils.zerodha_client import zerodha_client


MAX_DAYS_PER_CALL = 1800  # keep < 2000 API hard-limit
PG_BIGINT_MAX = 9223372036854775807
PG_BIGINT_MIN = -9223372036854775808


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Backfill nifty_daywise_data from Zerodha")
    p.add_argument("--from-date", type=str, default=None, help="YYYY-MM-DD")
    p.add_argument("--to-date", type=str, default=None, help="YYYY-MM-DD (default: today)")
    p.add_argument("--force-full", action="store_true", help="Ignore existing max date and use --from-date")
    return p.parse_args()


def to_date(s: str | None, default: date | None = None) -> date | None:
    if not s:
        return default
    return datetime.strptime(s, "%Y-%m-%d").date()


def get_token(tradingsymbol: str, exchange: str = "NSE") -> int | None:
    q = (
        "SELECT instrument_token FROM instrument_master "
        "WHERE tradingsymbol = %s AND exchange = %s LIMIT 1"
    )
    r = db.execute_query(q, (tradingsymbol, exchange))
    return int(r[0]["instrument_token"]) if r else None


def fetch_chunked_day_data(token: int, from_d: date, to_d: date) -> pd.DataFrame:
    chunks: list[pd.DataFrame] = []
    cursor = from_d

    while cursor <= to_d:
        chunk_end = min(cursor + timedelta(days=MAX_DAYS_PER_CALL - 1), to_d)
        logger.info(f"Fetching token={token} day-data: {cursor} -> {chunk_end}")
        df = zerodha_client.get_historical_data(
            instrument_token=token,
            from_date=datetime.combine(cursor, datetime.min.time()),
            to_date=datetime.combine(chunk_end, datetime.max.time()),
            interval="day",
        )
        if not df.empty:
            chunks.append(df)
            logger.info(f"  received {len(df)} rows")
        else:
            logger.warning("  received 0 rows")

        cursor = chunk_end + timedelta(days=1)

    if not chunks:
        return pd.DataFrame()

    out = pd.concat(chunks, ignore_index=True)
    out = out.drop_duplicates(subset=["date"]).sort_values("date").reset_index(drop=True)
    return out


def add_daily_features(df: pd.DataFrame) -> pd.DataFrame:
    """Compute all derivable columns for nifty_daywise_data."""
    import ta

    x = df.copy()
    x = x.sort_values("candle_date").reset_index(drop=True)

    # Core derived columns
    x["vwap"] = (x["open_price"] + x["high_price"] + x["low_price"] + x["close_price"]) / 4.0
    x["ma_8"] = x["close_price"].rolling(8).mean()
    x["ma_21"] = x["close_price"].rolling(21).mean()
    x["ema_5"] = x["close_price"].ewm(span=5, adjust=False).mean()
    x["ema_20"] = x["close_price"].ewm(span=20, adjust=False).mean()
    x["ema_50"] = x["close_price"].ewm(span=50, adjust=False).mean()

    # Indicators
    if len(x) >= 14:
        x["rsi_14"] = ta.momentum.RSIIndicator(x["close_price"], window=14).rsi()
        adx = ta.trend.ADXIndicator(x["high_price"], x["low_price"], x["close_price"], window=14)
        x["adx_14"] = adx.adx()
        x["atr_14"] = ta.volatility.AverageTrueRange(
            x["high_price"], x["low_price"], x["close_price"], window=14
        ).average_true_range()
    else:
        x["rsi_14"] = np.nan
        x["adx_14"] = np.nan
        x["atr_14"] = np.nan

    # Supertrend placeholder value (consistent with existing simplified approach)
    x["supertrend_value"] = (x["high_price"] + x["low_price"]) / 2.0

    # Returns/features
    x["daily_return"] = x["close_price"].pct_change()
    x["candle_body"] = (x["close_price"] - x["open_price"]).abs()
    x["candle_wick"] = (x["high_price"] - x["low_price"]) - x["candle_body"]

    x["pre_open_gap"] = x["open_price"] - x["close_price"].shift(1)
    x["close_gap"] = x["close_price"] - x["open_price"]

    x["lag_close_1"] = x["close_price"].shift(1)
    x["lag_close_2"] = x["close_price"].shift(2)
    x["lag_close_3"] = x["close_price"].shift(3)

    x["day_of_week"] = pd.to_datetime(x["candle_date"]).dt.dayofweek + 1

    x["rolling_vol_5"] = x["daily_return"].rolling(5).std()
    x["rolling_vol_10"] = x["daily_return"].rolling(10).std()
    x["rolling_vol_20"] = x["daily_return"].rolling(20).std()

    x["price_range"] = x["high_price"] - x["low_price"]
    x["atr_percent"] = (x["atr_14"] / x["close_price"]) * 100.0

    x["volume_ma_5"] = x["volume"].rolling(5).mean().round()
    x["volume_ma_20"] = x["volume"].rolling(20).mean().round()
    x["rolling_corr_price_volume"] = x["close_price"].rolling(20).corr(x["volume"])

    return x


def main() -> int:
    logger.remove()
    logger.add(sys.stdout, level="INFO", format="<green>{time:HH:mm:ss}</green> | <level>{level: <8}</level> | {message}")

    args = parse_args()

    if not zerodha_client.is_connected:
        logger.error("Zerodha is not connected. Run: python scripts/zerodha_auto_login.py")
        return 1

    to_d = to_date(args.to_date, default=date.today())

    # Default from-date: next day after latest existing candle_date
    existing = db.execute_query("SELECT MAX(candle_date) AS max_d, MIN(candle_date) AS min_d, COUNT(*) AS n FROM nifty_daywise_data")
    max_d = existing[0]["max_d"] if existing else None

    if args.from_date:
        from_d = to_date(args.from_date)
    else:
        if max_d and not args.force_full:
            from_d = max_d + timedelta(days=1)
        else:
            # safe broad default if table empty
            from_d = date.today() - timedelta(days=3650)

    if from_d > to_d:
        logger.info(f"No backfill needed. from_date={from_d} > to_date={to_d}")
        return 0

    nifty_token = get_token("NIFTY 50", "NSE")
    if not nifty_token:
        logger.error("NIFTY 50 token missing in instrument_master. Run instrument population first.")
        return 1

    # Optional VIX token for vix_index fill
    vix_token = get_token("INDIA VIX", "NSE")

    logger.info("=" * 78)
    logger.info(f"Backfill window: {from_d} -> {to_d}")
    logger.info("=" * 78)

    df_nifty = fetch_chunked_day_data(nifty_token, from_d, to_d)
    if df_nifty.empty:
        logger.warning("No NIFTY day data returned for requested window")
        return 0

    logger.info(f"NIFTY rows received: {len(df_nifty)}")
    logger.info(f"NIFTY available range in payload: {df_nifty['date'].min()} -> {df_nifty['date'].max()}")

    df_db = pd.DataFrame({
        "candle_date": pd.to_datetime(df_nifty["date"]).dt.date,
        "open_price": pd.to_numeric(df_nifty["open"], errors="coerce"),
        "high_price": pd.to_numeric(df_nifty["high"], errors="coerce"),
        "low_price": pd.to_numeric(df_nifty["low"], errors="coerce"),
        "close_price": pd.to_numeric(df_nifty["close"], errors="coerce"),
        "volume": pd.to_numeric(df_nifty["volume"], errors="coerce").fillna(0).astype("int64"),
    })

    # Compute derived columns
    df_db = add_daily_features(df_db)

    # Add vix_index if available from Zerodha (same date join)
    df_db["vix_index"] = np.nan
    if vix_token:
        try:
            df_vix = fetch_chunked_day_data(vix_token, from_d, to_d)
            if not df_vix.empty:
                vix_map = pd.DataFrame({
                    "candle_date": pd.to_datetime(df_vix["date"]).dt.date,
                    "vix_index": pd.to_numeric(df_vix["close"], errors="coerce"),
                }).drop_duplicates(subset=["candle_date"])
                df_db = df_db.merge(vix_map, on="candle_date", how="left", suffixes=("", "_vix"))
                if "vix_index_vix" in df_db.columns:
                    df_db["vix_index"] = df_db["vix_index_vix"]
                    df_db = df_db.drop(columns=["vix_index_vix"])
                logger.info(f"VIX rows joined: {len(vix_map)}")
        except Exception as e:
            logger.warning(f"VIX fetch failed (continuing without it): {e}")

    # Keep only real table columns (except id, created_at)
    cols_res = db.execute_query(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema='public' AND table_name='nifty_daywise_data' ORDER BY ordinal_position"
    )
    table_cols = [r["column_name"] for r in cols_res if r["column_name"] not in {"id", "created_at"}]

    # Ensure all expected columns exist in frame
    for c in table_cols:
        if c not in df_db.columns:
            df_db[c] = None

    df_db = df_db[table_cols].copy()

    # Normalize NaN/inf for DB insertion without numeric downcasting side-effects.
    df_db = df_db.replace([np.inf, -np.inf], np.nan)
    df_db = df_db.astype(object)
    df_db = df_db.where(pd.notna(df_db), None)

    # Explicitly sanitize bigint columns to avoid overflow / NaN casting issues.
    for bcol in ("volume", "volume_ma_5", "volume_ma_20"):
        if bcol in df_db.columns:
            clean_vals = []
            for v in df_db[bcol].tolist():
                if v is None:
                    clean_vals.append(None)
                    continue
                try:
                    iv = int(round(float(v)))
                except Exception:
                    clean_vals.append(None)
                    continue
                if iv < PG_BIGINT_MIN or iv > PG_BIGINT_MAX:
                    clean_vals.append(None)
                else:
                    clean_vals.append(iv)
            df_db[bcol] = pd.Series(clean_vals, dtype=object)

    before = db.execute_query("SELECT COUNT(*) AS n, MIN(candle_date) AS min_d, MAX(candle_date) AS max_d FROM nifty_daywise_data")[0]

    # Row-wise upsert using Python-native scalars avoids psycopg2 adaptation issues
    # with numpy scalar types coming from pandas.
    def _to_py(v):
        if v is None:
            return None
        if isinstance(v, (np.integer,)):
            return int(v)
        if isinstance(v, (np.floating,)):
            if np.isnan(v) or np.isinf(v):
                return None
            return float(v)
        if isinstance(v, (np.bool_,)):
            return bool(v)
        if isinstance(v, pd.Timestamp):
            return v.to_pydatetime()
        return v

    col_str = ", ".join(table_cols)
    placeholders = ", ".join(["%s"] * len(table_cols))
    upd_cols = [c for c in table_cols if c != "candle_date"]
    upd_clause = ", ".join([f"{c} = EXCLUDED.{c}" for c in upd_cols])
    upsert_q = (
        f"INSERT INTO nifty_daywise_data ({col_str}) VALUES ({placeholders}) "
        f"ON CONFLICT (candle_date) DO UPDATE SET {upd_clause}"
    )

    upserted = 0
    for _, row in df_db.iterrows():
        params = tuple(_to_py(row[c]) for c in table_cols)
        try:
            db.execute_update(upsert_q, params)
            upserted += 1
        except Exception as e:
            logger.error(
                "Row upsert failed for candle_date={} | volume={} | volume_ma_5={} | volume_ma_20={}",
                row.get("candle_date"),
                row.get("volume"),
                row.get("volume_ma_5"),
                row.get("volume_ma_20"),
            )
            logger.error(f"Underlying error: {e}")
            raise

    after = db.execute_query("SELECT COUNT(*) AS n, MIN(candle_date) AS min_d, MAX(candle_date) AS max_d FROM nifty_daywise_data")[0]

    logger.info("=" * 78)
    logger.info(f"Rows upserted: {upserted}")
    logger.info(f"Before: n={before['n']}, range={before['min_d']} -> {before['max_d']}")
    logger.info(f"After : n={after['n']}, range={after['min_d']} -> {after['max_d']}")
    logger.info("Backfill completed")
    logger.info("=" * 78)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
