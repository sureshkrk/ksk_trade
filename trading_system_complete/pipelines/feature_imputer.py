"""
Feature Imputer
===============
Calculates and backfills ALL columns that can be derived from available data
in master_trading_feature_table without requiring live Zerodha options data.

Column groups handled:
  1. OHLCV derived   – price_range, atr_percent, intraday_volatility, supertrend
  2. Rolling window  – SMA8/21, rolling_vol10/20, correlations, momentum
  3. Time features   – is_first_hour, is_last_hour, is_lunch_time,
                       minutes_to_market_close, typical_volatility_for_time
  4. Volatility regime – percentiles, z-score, regime label, ADX-derived scores
  5. Candlestick patterns – doji, hammer, shooting_star, engulfing
  6. Daily features  – pivot points, fibonacci, gap analysis, day_close
  7. Opening range   – ORB high/low, is_opening_range_breakout
  8. Nearest S/R     – nearest_support/resistance_level, distance_pct
  9. Composites      – signal_strength, trend_alignment, sentiment, fear/greed
 10. Risk sizing     – capital, margin, position_size defaults
 11. Institutional   – FII/DII carry-forward from fii_dii_data_daily
 12. Global sentiment composite (from partially-filled global cols)
 13. Expiry features – days_to_expiry, is_expiry
 14. MACD & RSI signal composites

Columns intentionally left NULL (require live Zerodha options feed):
  oi_ce, oi_pe, iv_ce, iv_pe, all Greeks, PCR, max_pain,
  buy_volume, sell_volume (order book), advance_decline_ratio,
  market_breadth_score, bid_volume_total, ask_volume_total

Post-trade columns also left NULL (only filled after a trade):
  trade_outcome, pnl_points, pnl_percent, prediction_correct,
  execution_latency_ms, slippage_points, model_prediction, signal_direction
"""

import os
import sys
import numpy as np
import pandas as pd
from datetime import datetime
from loguru import logger

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from utils.database import db as _db_singleton

# ── Constants ─────────────────────────────────────────────────────────────────
LOT_SIZE       = 65          # NIFTY futures lot size (changed from 75 → 65 in 2025)
MARGIN_RATE    = 0.15        # ~15% span margin for NIFTY futures
LEVERAGE       = 5.0         # approximate leverage
DEFAULT_CAPITAL = 500_000.0  # fallback if user_master is empty
DEFAULT_RISK_PCT = 2.0       # % of capital risked per trade
MARKET_OPEN_MIN  = 0         # minutes_since_open at 9:15 AM
MARKET_CLOSE_MIN = 375       # 9:15 → 15:30 = 375 minutes
SUPERTREND_FACTOR = 3.0      # ATR multiplier for supertrend
CANDLES_PER_DAY  = 75        # 375 min / 5 min ≈ 75 (use 75 for 5-min, 125 for 3-min)
CANDLES_PER_3MIN = 125       # 375 / 3 = 125 candles per trading day at 3-min resolution


class FeatureImputer:
    """
    Vectorized feature calculator.  Operates on a full DataFrame (for backfill)
    or on a sliding window (for live, per-candle use).
    """

    def __init__(self, db=None):
        self.db = db or _db_singleton
        self._capital   = DEFAULT_CAPITAL
        self._risk_pct  = DEFAULT_RISK_PCT
        self._load_user_settings()

    # ── Setup ──────────────────────────────────────────────────────────────────

    def _load_user_settings(self):
        """Load capital & risk % from user_master / risk_management_config."""
        try:
            rows = self.db.execute_query(
                "SELECT default_capital FROM user_master WHERE user_status='ACTIVE' LIMIT 1"
            )
            if rows:
                self._capital = float(rows[0]['default_capital'] or DEFAULT_CAPITAL)
        except Exception:
            pass
        try:
            rows = self.db.execute_query(
                "SELECT max_risk_per_trade_percent FROM risk_management_config LIMIT 1"
            )
            if rows:
                self._risk_pct = float(rows[0]['max_risk_per_trade_percent'] or DEFAULT_RISK_PCT)
        except Exception:
            pass

    # ══════════════════════════════════════════════════════════════════════════
    # PUBLIC ENTRY POINTS
    # ══════════════════════════════════════════════════════════════════════════

    def backfill_all(self):
        """
        Load ALL rows from master_trading_feature_table, compute every
        calculable feature, and bulk-update the table. Call this after
        populate_training_data.py to fix null columns.
        """
        logger.info("FeatureImputer: loading master_trading_feature_table …")
        master_df = self.db.read_sql(
            "SELECT * FROM master_trading_feature_table ORDER BY candle_time"
        )
        if master_df.empty:
            logger.warning("master_trading_feature_table is empty — nothing to impute")
            return

        # Load supporting tables
        daily_df = self._load_daily_data()
        cal_df   = self._load_calendar()
        fii_df   = self._load_fii_dii()

        logger.info(f"FeatureImputer: computing features for {len(master_df):,} rows …")
        result_df = self.compute_all(master_df, daily_df, cal_df, fii_df)

        logger.info("FeatureImputer: writing computed features to DB …")
        self._bulk_update(result_df)
        logger.info("FeatureImputer: backfill complete")

    def compute_for_window(
        self,
        window_df: pd.DataFrame,
        daily_df: pd.DataFrame = None,
        cal_df: pd.DataFrame   = None,
        fii_df: pd.DataFrame   = None,
    ) -> pd.Series:
        """
        Given a sliding window DataFrame (latest ~200 candles, sorted by
        candle_time), compute features for the **last row** and return a
        Series of column→value pairs suitable for DB INSERT/UPDATE.

        Used by realtime_data_pipeline every 3 minutes.
        """
        if window_df.empty:
            return pd.Series(dtype=object)

        if daily_df is None:
            daily_df = self._load_daily_data()
        if cal_df is None:
            cal_df = self._load_calendar()
        if fii_df is None:
            fii_df = self._load_fii_dii()

        enriched = self.compute_all(window_df.copy(), daily_df, cal_df, fii_df)
        return enriched.iloc[-1]

    def compute_all(
        self,
        df: pd.DataFrame,
        daily_df: pd.DataFrame = None,
        cal_df: pd.DataFrame   = None,
        fii_df: pd.DataFrame   = None,
    ) -> pd.DataFrame:
        """Apply all feature groups to a sorted DataFrame. Returns enriched DF."""
        df = df.sort_values('candle_time').reset_index(drop=True)

        # Ensure numeric types for price columns
        for col in ['open_price','high_price','low_price','close_price',
                    'volume','vwap','rsi_14','adx_14','atr_14',
                    'ema_5','ema_20','ema_50','ma_8','ma_21',
                    'close_return','day_open','day_high','day_low',
                    'minutes_since_open','day_of_week']:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors='coerce')

        df = self._grp1_ohlcv_derived(df)
        df = self._grp2_rolling_window(df)
        df = self._grp3_time_features(df)
        df = self._grp4_volatility_regime(df)
        df = self._grp5_candle_patterns(df)

        if daily_df is not None and not daily_df.empty:
            df = self._grp6_daily_features(df, daily_df)
        df = self._grp7_opening_range(df)
        df = self._grp8_nearest_sr(df)
        df = self._grp9_signal_composites(df)
        df = self._grp10_risk_sizing(df)

        if fii_df is not None and not fii_df.empty:
            df = self._grp11_institutional(df, fii_df)

        df = self._grp12_global_sentiment(df)

        if cal_df is not None and not cal_df.empty:
            df = self._grp13_expiry_features(df, cal_df)

        df = self._grp14_macd_rsi_signals(df)

        return df

    # ══════════════════════════════════════════════════════════════════════════
    # DATA LOADERS
    # ══════════════════════════════════════════════════════════════════════════

    def _load_daily_data(self) -> pd.DataFrame:
        try:
            df = self.db.read_sql(
                "SELECT candle_date, open_price, high_price, low_price, close_price "
                "FROM nifty_daywise_data ORDER BY candle_date"
            )
            if not df.empty:
                df['candle_date'] = pd.to_datetime(df['candle_date']).dt.date
                for c in ['open_price','high_price','low_price','close_price']:
                    df[c] = pd.to_numeric(df[c], errors='coerce')
            return df
        except Exception as e:
            logger.warning(f"Could not load nifty_daywise_data: {e}")
            return pd.DataFrame()

    def _load_calendar(self) -> pd.DataFrame:
        try:
            df = self.db.read_sql(
                "SELECT trade_date, is_expiry_day FROM trading_calendar "
                "WHERE is_trading_day = TRUE ORDER BY trade_date"
            )
            if not df.empty:
                df['trade_date'] = pd.to_datetime(df['trade_date']).dt.date
            return df
        except Exception as e:
            logger.warning(f"Could not load trading_calendar: {e}")
            return pd.DataFrame()

    def _load_fii_dii(self) -> pd.DataFrame:
        try:
            df = self.db.read_sql(
                "SELECT trade_date, fii_buy, fii_sell, dii_buy, dii_sell, net_flow "
                "FROM fii_dii_data_daily ORDER BY trade_date"
            )
            if not df.empty:
                df['trade_date'] = pd.to_datetime(df['trade_date']).dt.date
                for c in ['fii_buy','fii_sell','dii_buy','dii_sell','net_flow']:
                    df[c] = pd.to_numeric(df[c], errors='coerce')
            return df
        except Exception as e:
            logger.warning(f"Could not load fii_dii_data_daily: {e}")
            return pd.DataFrame()

    # ══════════════════════════════════════════════════════════════════════════
    # FEATURE GROUPS
    # ══════════════════════════════════════════════════════════════════════════

    def _grp1_ohlcv_derived(self, df: pd.DataFrame) -> pd.DataFrame:
        """Pure arithmetic from OHLCV columns — no history needed."""
        df['price_range']         = (df['high_price'] - df['low_price']).round(2)
        df['atr_percent']         = (df['atr_14'] / df['close_price'].replace(0, np.nan) * 100).round(4)
        df['intraday_volatility'] = (df['price_range'] / df['open_price'].replace(0, np.nan) * 100).round(4)

        # Supertrend (standard formula: midpoint ± factor*ATR, with trend state)
        hl2 = (df['high_price'] + df['low_price']) / 2
        upper = hl2 + SUPERTREND_FACTOR * df['atr_14'].fillna(0)
        lower = hl2 - SUPERTREND_FACTOR * df['atr_14'].fillna(0)
        # Simplified trend: close > ema_20 → use lower band (bull), else upper (bear)
        df['supertrend_value'] = np.where(
            df['close_price'] > df['ema_20'].fillna(df['close_price']),
            lower.round(2),
            upper.round(2)
        )

        # Rolling corr price-OI is left null (no OI data); price-volume computed in grp2
        return df

    def _grp2_rolling_window(self, df: pd.DataFrame) -> pd.DataFrame:
        """Rolling window calculations (sorted time series)."""
        c = df['close_price']
        ret = df['close_return'].fillna(c.pct_change())

        # SMA 8, 21
        if df['sma_8'].isna().all():
            df['sma_8']  = c.rolling(8,  min_periods=1).mean().round(2)
        if df['sma_21'].isna().all():
            df['sma_21'] = c.rolling(21, min_periods=1).mean().round(2)

        df['price_vs_sma_8']  = ((c - df['sma_8'])  / df['sma_8'].replace(0, np.nan)).round(4)
        df['price_vs_sma_21'] = ((c - df['sma_21']) / df['sma_21'].replace(0, np.nan)).round(4)

        df['sma_8_21_crossover'] = np.where(
            df['sma_8'] > df['sma_21'], 'BULLISH',
            np.where(df['sma_8'] < df['sma_21'], 'BEARISH', 'NEUTRAL')
        )

        # Rolling volatilities
        df['rolling_vol_10'] = ret.rolling(10, min_periods=2).std().round(4)
        df['rolling_vol_20'] = ret.rolling(20, min_periods=2).std().round(4)

        # Annualised realised volatility (252 trading days × 125 candles/day)
        ann = np.sqrt(252 * CANDLES_PER_3MIN)
        df['realized_volatility_5']  = (ret.rolling(5,  min_periods=2).std() * ann).round(4)
        df['realized_volatility_15'] = (ret.rolling(15, min_periods=2).std() * ann).round(4)
        df['realized_volatility_10d']= (ret.rolling(250,min_periods=10).std() * ann).round(6)

        # Rolling price–volume correlation (20-period)
        vol = df['volume'].astype(float).fillna(0)
        df['rolling_corr_price_volume'] = c.rolling(20, min_periods=5).corr(vol).round(4)

        # Momentum
        df['price_momentum_5min']  = c.pct_change(periods=2).round(4)  # 2 × 3-min ≈ 5 min
        df['price_momentum_15min'] = c.pct_change(periods=5).round(4)  # 5 × 3-min = 15 min

        # Momentum strength (magnitude 0-100)
        mom = df['price_momentum_15min'].abs()
        df['momentum_strength_score'] = (mom * 1000).clip(0, 100).round(2)

        # Tick direction & consecutive ticks
        df['tick_direction'] = np.where(ret > 0, 'UP', np.where(ret < 0, 'DOWN', 'NEUTRAL'))

        up_mask   = (ret > 0).astype(int)
        dn_mask   = (ret < 0).astype(int)
        # Streak: reset on change
        streak_up = up_mask.groupby((up_mask != up_mask.shift()).cumsum()).cumsum()
        streak_dn = dn_mask.groupby((dn_mask != dn_mask.shift()).cumsum()).cumsum()
        df['consecutive_upticks']   = stride_na(streak_up * up_mask, 0).astype(int)
        df['consecutive_downticks'] = stride_na(streak_dn * dn_mask, 0).astype(int)

        # Price efficiency ratio (signal / noise over 5 candles)
        net_move  = c.diff(5).abs()
        total_var = ret.abs().rolling(5, min_periods=1).sum()
        df['price_efficiency_ratio'] = (net_move / total_var.replace(0, np.nan)).round(6)

        # Trade intensity proxy (price moves per unit volume)
        df['trade_intensity']    = (ret.abs() * 1e6 / vol.replace(0, 1)).round(0).astype(float)
        df['average_trade_size'] = (vol / (vol.rolling(20, min_periods=1).count())).round(2)

        return df

    def _grp3_time_features(self, df: pd.DataFrame) -> pd.DataFrame:
        """Market session time flags."""
        mso = df['minutes_since_open'].fillna(0)

        df['minutes_to_market_close'] = (MARKET_CLOSE_MIN - mso).clip(0).astype(int)
        df['is_first_hour']  = (mso < 60).astype(bool)
        df['is_last_hour']   = (mso > 315).astype(bool)
        df['is_lunch_time']  = ((mso >= 120) & (mso <= 165)).astype(bool)

        # Typical volatility at this time-of-day (rolling 20-day avg ATR at same time slot)
        df['_time_slot'] = (mso // 30).astype(int)  # 30-min buckets
        slot_avg = (
            df.groupby('_time_slot')['atr_14']
            .transform(lambda x: x.shift(1).rolling(500, min_periods=1).mean())
        )
        df['typical_volatility_for_time'] = slot_avg.round(6)
        df.drop(columns=['_time_slot'], inplace=True, errors='ignore')

        # Volume vs typical for this time slot
        slot_vol_avg = (
            df.groupby(df['_time_slot'] if '_time_slot' in df.columns else (mso // 30).astype(int))['volume']
            .transform(lambda x: x.shift(1).rolling(500, min_periods=1).mean())
            if False else
            df['volume'].rolling(125, min_periods=1).mean()
        )
        df['volume_vs_typical_for_time'] = (
            df['volume'].astype(float) / slot_vol_avg.replace(0, np.nan)
        ).round(4)

        # Session labels for minutes_since_market_open (alias)
        df['minutes_since_market_open'] = mso.astype(int)

        return df

    def _grp4_volatility_regime(self, df: pd.DataFrame) -> pd.DataFrame:
        """Volatility regime from ATR/ADX/VIX percentiles."""
        atr = df['atr_14'].fillna(0)
        adx = df['adx_14'].fillna(0)

        # ATR percentile rank (rolling 1500 candles ≈ 12 trading days)
        atr_pct = atr.rolling(1500, min_periods=20).rank(pct=True) * 100
        df['atr_percentile'] = atr_pct.round(2)
        df['volatility_percentile'] = atr_pct.round(2)  # same proxy

        # ATR z-score
        atr_mean = atr.rolling(500, min_periods=10).mean()
        atr_std  = atr.rolling(500, min_periods=10).std().replace(0, np.nan)
        df['volatility_zscore'] = ((atr - atr_mean) / atr_std).round(4)

        # VIX percentile (if available)
        if 'vix_index' in df.columns and df['vix_index'].notna().any():
            vix = df['vix_index'].ffill().fillna(15.0)
            df['vix_percentile'] = vix.rolling(1500, min_periods=20).rank(pct=True).mul(100).round(2)
        else:
            df['vix_percentile'] = atr_pct.round(2)  # fallback

        # Volatility regime label
        df['volatility_regime'] = pd.cut(
            df['volatility_percentile'].fillna(50),
            bins=[-1, 25, 50, 75, 101],
            labels=['VERY_LOW', 'LOW', 'MODERATE', 'HIGH']
        ).astype(str)

        # Trend strength from ADX (0-100)
        df['trend_strength_score']     = (adx * 2).clip(0, 100).round(2)
        df['range_bound_score']        = (100 - df['trend_strength_score']).clip(0, 100).round(2)
        df['regime_confidence']        = ((adx - 25).abs() * 2).clip(0, 100).round(2)
        df['breakout_probability']     = np.where(adx > 25, 70, np.where(adx > 20, 50, 30)).astype(float)
        df['mean_reversion_probability'] = (100 - df['breakout_probability']).round(2)

        # Regime change flag (ADX crosses 25)
        df['regime_change_flag'] = (
            (adx > 25) != (adx.shift(1).fillna(adx) > 25)
        ).astype(bool)

        # Volatility risk premium (realised vs VIX-implied)
        if 'realized_volatility_10d' in df.columns and 'vix_index' in df.columns:
            vix_impl = df['vix_index'].fillna(15.0) / 100
            df['volatility_risk_premium'] = (
                vix_impl - df['realized_volatility_10d'].fillna(0)
            ).round(4)

        # Regime transition probability
        df['regime_transition_probability'] = (
            df['regime_change_flag'].astype(float)
            .rolling(10, min_periods=1).mean()
        ).round(4)

        return df

    def _grp5_candle_patterns(self, df: pd.DataFrame) -> pd.DataFrame:
        """Single and multi-candle pattern detection."""
        o = df['open_price'].fillna(0)
        h = df['high_price'].fillna(0)
        l = df['low_price'].fillna(0)
        c = df['close_price'].fillna(0)

        body         = (c - o).abs()
        upper_shadow = h - c.where(c >= o, o)
        lower_shadow = c.where(c >= o, o) - l
        total_range  = (h - l).replace(0, np.nan)

        df['doji_candle']         = (body < total_range * 0.1).fillna(False)
        df['hammer_candle']       = (
            (lower_shadow > body * 2) &
            (upper_shadow < body * 0.3) &
            (c > o)
        ).fillna(False)
        df['shooting_star_candle'] = (
            (upper_shadow > body * 2) &
            (lower_shadow < body * 0.3) &
            (c < o)
        ).fillna(False)

        # Engulfing (2-candle)
        prev_body = body.shift(1).fillna(0)
        prev_dir  = (df['close_price'].shift(1).fillna(0) > df['open_price'].shift(1).fillna(0))
        curr_dir  = (c > o)

        bullish_eng = (
            (~prev_dir) &  # prev candle bearish
            curr_dir &     # current bullish
            (o < df['close_price'].shift(1).fillna(o)) &
            (c > df['open_price'].shift(1).fillna(c))
        )
        bearish_eng = (
            prev_dir &     # prev candle bullish
            (~curr_dir) &  # current bearish
            (o > df['close_price'].shift(1).fillna(o)) &
            (c < df['open_price'].shift(1).fillna(c))
        )
        df['engulfing_pattern'] = np.where(bullish_eng, 'BULLISH',
                                   np.where(bearish_eng, 'BEARISH', 'NONE'))

        # Morning Star / Evening Star (3-candle approximation)
        # Small body (doji-like) in middle
        small_mid = df['doji_candle'].shift(1).astype(object).fillna(False).astype(bool)
        df['morning_star_pattern'] = (
            (df['close_price'].shift(2).fillna(0) < df['open_price'].shift(2).fillna(0)) &
            small_mid &
            (c > o)
        ).fillna(False)
        df['evening_star_pattern'] = (
            (df['close_price'].shift(2).fillna(0) > df['open_price'].shift(2).fillna(0)) &
            small_mid &
            (c < o)
        ).fillna(False)

        return df

    def _grp6_daily_features(
        self, df: pd.DataFrame, daily_df: pd.DataFrame
    ) -> pd.DataFrame:
        """Pivot points, fibonacci levels, gap analysis using nifty_daywise_data."""
        if daily_df.empty:
            return df

        daily_df = daily_df.copy()
        daily_df['candle_date'] = pd.to_datetime(daily_df['candle_date']).dt.date

        # Create prev-day lookup
        daily_df_sorted = daily_df.sort_values('candle_date').reset_index(drop=True)
        daily_df_sorted['prev_high']  = daily_df_sorted['high_price'].shift(1)
        daily_df_sorted['prev_low']   = daily_df_sorted['low_price'].shift(1)
        daily_df_sorted['prev_close'] = daily_df_sorted['close_price'].shift(1)
        prev_day = daily_df_sorted[['candle_date','prev_high','prev_low','prev_close',
                                    'open_price','high_price','low_price','close_price']].copy()

        df['_date'] = pd.to_datetime(df['candle_time']).dt.date
        df = df.merge(prev_day, left_on='_date', right_on='candle_date', how='left',
                      suffixes=('', '_day'))
        df.drop(columns=['candle_date'], inplace=True, errors='ignore')

        # day_close from daily data (daily close price for this trading day)
        df['day_close'] = df['close_price_day'].round(2)

        # Previous day close
        df['previous_day_close'] = df['prev_close'].round(2)

        # ── Pivot Points ─────────────────────────────────────────────────────
        ph, pl, pc = df['prev_high'], df['prev_low'], df['prev_close']
        pivot = (ph + pl + pc) / 3
        df['pivot_point']   = pivot.round(2)
        df['resistance_1']  = (2 * pivot - pl).round(2)
        df['resistance_2']  = (pivot + (ph - pl)).round(2)
        df['resistance_3']  = (ph + 2 * (pivot - pl)).round(2)
        df['support_1']     = (2 * pivot - ph).round(2)
        df['support_2']     = (pivot - (ph - pl)).round(2)
        df['support_3']     = (pl - 2 * (ph - pivot)).round(2)

        cp = df['close_price']
        df['price_position_vs_pivot'] = np.where(
            cp > pivot + (ph - pl) * 0.5, 'STRONG_ABOVE',
            np.where(cp > pivot, 'ABOVE',
            np.where(cp > pivot - (ph - pl) * 0.5, 'BELOW', 'STRONG_BELOW'))
        )
        pivot_levels = pd.concat([
            df[c].rename(c) for c in ['pivot_point','resistance_1','support_1',
                                       'resistance_2','support_2']
        ], axis=1)
        df['nearest_pivot_level'] = pivot_levels.apply(
            lambda row: row.iloc[(row - cp.loc[row.name]).abs().argmin()]
            if not row.isna().all() else np.nan, axis=1
        ).round(2)
        df['distance_to_nearest_pivot_percent'] = (
            (cp - df['nearest_pivot_level']).abs() / cp.replace(0, np.nan) * 100
        ).round(2)

        # ── Fibonacci Levels ──────────────────────────────────────────────────
        # Use prev day high-low as the swing
        diff = (ph - pl).replace(0, np.nan)
        df['fib_0']   = pl.round(2)
        df['fib_236'] = (pl + diff * 0.236).round(2)
        df['fib_382'] = (pl + diff * 0.382).round(2)
        df['fib_50']  = (pl + diff * 0.50).round(2)
        df['fib_618'] = (pl + diff * 0.618).round(2)
        df['fib_786'] = (pl + diff * 0.786).round(2)
        df['fib_100'] = ph.round(2)

        fib_cols = ['fib_0','fib_236','fib_382','fib_50','fib_618','fib_786','fib_100']
        fib_df = df[fib_cols]
        nearest_fib = fib_df.apply(
            lambda row: row.iloc[(row - cp.loc[row.name]).abs().argmin()]
            if not row.isna().all() else np.nan, axis=1
        )
        df['nearest_fib_level'] = nearest_fib.round(2)
        df['price_near_fib_level'] = (
            (cp - nearest_fib).abs() / cp.replace(0, np.nan) * 100 < 0.3
        ).fillna(False)

        # ── Gap Analysis ─────────────────────────────────────────────────────
        # For 1st candle of day only; carry forward for rest of day
        day_open_series = df.groupby('_date')['open_price'].transform('first')
        prev_close = df['previous_day_close']
        gap_pct = ((day_open_series - prev_close) / prev_close.replace(0, np.nan) * 100)

        df['gap_percentage'] = gap_pct.round(4)
        df['gap_up_down_percent'] = df['gap_up_down_percent'].fillna(gap_pct.round(2))

        df['gap_type'] = np.where(
            gap_pct.abs() < 0.3, 'NO_GAP',
            np.where(gap_pct > 0, 'GAP_UP', 'GAP_DOWN')
        )
        df['gap_size'] = np.where(
            gap_pct.abs() < 0.3, 'NONE',
            np.where(gap_pct.abs() < 0.75, 'SMALL',
            np.where(gap_pct.abs() < 1.5,  'MEDIUM', 'LARGE'))
        )

        # Gap fill status
        day_low  = df.groupby('_date')['low_price'].transform('cummin')
        day_high = df.groupby('_date')['high_price'].transform('cummax')
        df['gap_filled'] = np.where(
            gap_pct > 0, day_low <= prev_close,
            np.where(gap_pct < 0, day_high >= prev_close, False)
        ).astype(bool)

        # Gap fill percentage (how much of the gap has been filled)
        gap_size_pts  = (day_open_series - prev_close).abs().replace(0, np.nan)
        filled_pts    = np.where(
            gap_pct > 0, (day_open_series - day_low).clip(0),
            (day_high - day_open_series).clip(0)
        )
        df['gap_fill_percentage'] = (pd.Series(filled_pts, index=df.index) / gap_size_pts * 100).clip(0, 100).round(2)

        # Prev day OHLC for support/resistance zones
        df['support_zone_1_low']   = (df['support_1'] * 0.999).round(2)
        df['support_zone_1_high']  = (df['support_1'] * 1.001).round(2)
        df['support_zone_2_low']   = (df['support_2'] * 0.999).round(2)
        df['support_zone_2_high']  = (df['support_2'] * 1.001).round(2)
        df['support_zone_3_low']   = (df['support_3'] * 0.999).round(2)
        df['support_zone_3_high']  = (df['support_3'] * 1.001).round(2)
        df['resistance_zone_1_low']  = (df['resistance_1'] * 0.999).round(2)
        df['resistance_zone_1_high'] = (df['resistance_1'] * 1.001).round(2)
        df['resistance_zone_2_low']  = (df['resistance_2'] * 0.999).round(2)
        df['resistance_zone_2_high'] = (df['resistance_2'] * 1.001).round(2)
        df['resistance_zone_3_low']  = (df['resistance_3'] * 0.999).round(2)
        df['resistance_zone_3_high'] = (df['resistance_3'] * 1.001).round(2)

        df['in_support_zone'] = (
            (cp >= df['support_zone_1_low']) & (cp <= df['support_zone_1_high'])
        ).fillna(False)
        df['in_resistance_zone'] = (
            (cp >= df['resistance_zone_1_low']) & (cp <= df['resistance_zone_1_high'])
        ).fillna(False)

        # Zone strength (how many prior touches)
        df['zone_strength_score'] = np.where(df['in_support_zone'] | df['in_resistance_zone'], 70, 30).astype(float)

        # Volume weighted average price
        df['volume_weighted_average_price'] = df['vwap'].round(2)

        # Drop temp merge columns
        df.drop(columns=['_date','prev_high','prev_low','prev_close',
                         'open_price_day','high_price_day','low_price_day',
                         'close_price_day'], inplace=True, errors='ignore')
        return df

    def _grp7_opening_range(self, df: pd.DataFrame) -> pd.DataFrame:
        """Opening range breakout features (first 15 min = 5 candles)."""
        df['_date'] = pd.to_datetime(df['candle_time']).dt.date

        # Opening range = high/low of first 5 candles (9:15–9:30)
        grp = df.groupby('_date')
        or_high = grp['high_price'].transform(lambda x: x.head(5).max())
        or_low  = grp['low_price'].transform(lambda x: x.head(5).min())

        df['opening_range_high'] = or_high.round(2)
        df['opening_range_low']  = or_low.round(2)

        mso = df['minutes_since_open'].fillna(0)
        df['is_opening_range_breakout'] = (
            (mso > 15) &
            (
                (df['close_price'] > or_high) |
                (df['close_price'] < or_low)
            )
        ).fillna(False)

        df['first_15min_range'] = (
            grp['high_price'].transform(lambda x: x.head(5).max()) -
            grp['low_price'].transform(lambda x: x.head(5).min())
        ).round(2)

        first_open  = grp['open_price'].transform('first')
        first_close = grp['close_price'].transform(lambda x: x.head(5).iloc[-1])
        df['first_15min_direction'] = np.where(
            first_close > first_open, 'UP', 'DOWN'
        )

        df.drop(columns=['_date'], inplace=True, errors='ignore')
        return df

    def _grp8_nearest_sr(self, df: pd.DataFrame) -> pd.DataFrame:
        """Nearest support/resistance levels using pivot-based values."""
        cp = df['close_price']

        # Use S1/R1 from pivot (calculated in grp6)
        s1 = df.get('support_1', pd.Series(np.nan, index=df.index))
        r1 = df.get('resistance_1', pd.Series(np.nan, index=df.index))

        # Fallback: use EMA as dynamic S/R
        s1_use = s1.fillna(df['ema_20'] * 0.99)
        r1_use = r1.fillna(df['ema_20'] * 1.01)

        df['nearest_support_level']    = s1_use.round(2)
        df['nearest_resistance_level'] = r1_use.round(2)
        df['distance_to_support_percent'] = (
            (cp - s1_use) / cp.replace(0, np.nan) * 100
        ).clip(0).round(2)
        df['distance_to_resistance_percent'] = (
            (r1_use - cp) / cp.replace(0, np.nan) * 100
        ).clip(0).round(2)

        # Strength proxy: how long the level has held
        df['support_strength_score']    = (60 + df.get('zone_strength_score', pd.Series(0, index=df.index)) * 0.2).clip(0, 100).round(2)
        df['resistance_strength_score'] = df['support_strength_score']

        return df

    def _grp9_signal_composites(self, df: pd.DataFrame) -> pd.DataFrame:
        """Composite scoring features."""
        rsi = df['rsi_14'].fillna(50)
        adx = df['adx_14'].fillna(0)
        cp  = df['close_price']
        ema20 = df['ema_20'].fillna(cp)

        # Trend alignment: price vs EMAs
        above_ema5  = (cp > df['ema_5'].fillna(cp)).astype(int)
        above_ema20 = (cp > ema20).astype(int)
        above_ema50 = (cp > df['ema_50'].fillna(cp)).astype(int)
        df['trend_alignment_score'] = ((above_ema5 + above_ema20 + above_ema50) / 3 * 100).round(2)

        # Signal strength composite
        ts = df.get('trend_strength_score', adx * 2).fillna(0)
        ms = df.get('momentum_strength_score', pd.Series(50, index=df.index)).fillna(50)
        df['signal_strength_composite'] = ((ts + ms) / 2).clip(0, 100).round(2)

        # Fear/greed index proxy (RSI-based)
        df['fear_greed_index'] = rsi.round(2)
        df['contrarian_indicator'] = (100 - rsi).round(2)

        # Market sentiment composite (RSI + trend + momentum)
        vix_norm = (1 - df.get('vix_index', pd.Series(15, index=df.index)).fillna(15) / 30).clip(0, 1)
        df['market_sentiment_composite'] = (
            (rsi / 100) * 40 +
            (above_ema20) * 30 +
            vix_norm * 30
        ).clip(0, 100).round(2)

        # RSI divergence (simplified: price up but RSI down = BEARISH_DIV)
        price_up   = cp > cp.shift(3).fillna(cp)
        rsi_up     = rsi > rsi.shift(3).fillna(rsi)
        df['rsi_divergence'] = np.where(
            price_up & ~rsi_up, 'BEARISH_DIV',
            np.where(~price_up & rsi_up, 'BULLISH_DIV', 'NONE')
        )

        # Risk/reward ratio (estimated from S/R)
        sl_dist = df.get('distance_to_support_percent', pd.Series(1.0, index=df.index)).fillna(1.0)
        tgt_dist = df.get('distance_to_resistance_percent', pd.Series(1.5, index=df.index)).fillna(1.5)
        df['risk_reward_ratio'] = (tgt_dist / sl_dist.replace(0, np.nan)).round(4)

        # Probability of success (based on trend alignment + RSI)
        df['probability_of_success'] = (
            (df['trend_alignment_score'].fillna(50) / 100 * 0.5 +
             np.where((rsi > 45) & (rsi < 65), 0.5, 0.25)) * 100
        ).clip(0, 100).round(4)

        # Trade quality score
        df['trade_quality_score'] = (
            df['signal_strength_composite'].fillna(50) * 0.4 +
            df['trend_alignment_score'].fillna(50) * 0.3 +
            (df['risk_reward_ratio'].fillna(1.5).clip(0, 3) / 3 * 100) * 0.3
        ).clip(0, 100).round(2)

        # Nifty trend strength (alias of trend_alignment_score)
        df['nifty_trend_strength'] = df['trend_alignment_score']

        # Market breadth proxy (if not available from real data)
        if df.get('market_breadth_score', pd.Series()).isna().all():
            df['market_breadth_score'] = df['market_sentiment_composite']

        # Liquidity quality score (proxy: volume vs average)
        vol_ratio = df.get('volume_vs_typical_for_time', pd.Series(1.0, index=df.index)).fillna(1.0)
        df['liquidity_quality_score'] = (vol_ratio.clip(0.2, 3.0) / 3.0 * 100).round(2)

        # Execution confidence
        df['execution_confidence_score'] = df['liquidity_quality_score']
        df['slippage_expectation']        = (1.0 / vol_ratio.replace(0, 1)).round(4)
        df['optimal_trade_size']          = (LOT_SIZE * df.get('final_position_size_percent', pd.Series(2.0, index=df.index)).fillna(2.0) / 100).round(0).astype(int)

        return df

    def _grp10_risk_sizing(self, df: pd.DataFrame) -> pd.DataFrame:
        """Default risk/position sizing when live portfolio is not connected."""
        cp   = df['close_price'].fillna(22000)
        atr  = df['atr_14'].fillna(0)
        vp   = df.get('volatility_percentile', pd.Series(50, index=df.index)).fillna(50)

        df['capital_available']   = float(self._capital)
        df['risk_per_trade_percent'] = float(self._risk_pct)
        df['leverage_used']       = LEVERAGE
        df['margin_required']     = (cp * LOT_SIZE * MARGIN_RATE).round(2)
        df['margin_used']         = df['margin_required']
        df['margin_available']    = (self._capital * 0.5 - df['margin_required']).clip(0).round(2)
        df['portfolio_heat_percent'] = self._risk_pct

        # Volatility adjustment (reduce size in high vol)
        vol_adj = 1.0 - (vp - 50).clip(-50, 50) / 100
        df['volatility_adjustment_factor'] = vol_adj.clip(0.5, 1.5).round(2)
        df['liquidity_adjustment_factor']  = 1.0
        df['confidence_adjustment_factor'] = 1.0

        df['final_position_size_percent'] = (
            self._risk_pct * vol_adj
        ).clip(0.5, 5.0).round(2)

        # Recommended lots based on ATR-based SL
        sl_pts = (atr * 1.5).replace(0, 50)
        max_risk_amt = self._capital * self._risk_pct / 100
        df['recommended_position_size'] = (
            max_risk_amt / (sl_pts * LOT_SIZE)
        ).clip(1, 5).round(0).astype(int)

        # Greeks will remain null without live options data
        df['net_delta'] = np.nan
        df['net_gamma'] = np.nan
        df['net_theta'] = np.nan
        df['net_vega']  = np.nan

        return df

    def _grp11_institutional(
        self, df: pd.DataFrame, fii_df: pd.DataFrame
    ) -> pd.DataFrame:
        """Carry FII/DII daily data forward to every 3-min candle in that day."""
        if fii_df.empty:
            return df

        fii = fii_df.copy()
        fii['trade_date'] = pd.to_datetime(fii['trade_date']).dt.date

        df['_date'] = pd.to_datetime(df['candle_time']).dt.date
        df = df.merge(fii, left_on='_date', right_on='trade_date', how='left', suffixes=('', '_fii'))

        fii_buy  = df.get('fii_buy',  pd.Series(0, index=df.index)).fillna(0)
        fii_sell = df.get('fii_sell', pd.Series(0, index=df.index)).fillna(0)
        dii_buy  = df.get('dii_buy',  pd.Series(0, index=df.index)).fillna(0)
        dii_sell = df.get('dii_sell', pd.Series(0, index=df.index)).fillna(0)
        net_flow = df.get('net_flow', pd.Series(0, index=df.index)).fillna(0)

        fii_net = fii_buy - fii_sell
        dii_net = dii_buy - dii_sell

        df['fii_cash_flow_today'] = fii_net.round(2)
        df['dii_cash_flow_today'] = dii_net.round(2)
        df['fii_dii_net_activity']= (fii_net + dii_net).round(2)
        df['fii_dii_divergence']  = ((fii_net > 0) & (dii_net < 0)) | ((fii_net < 0) & (dii_net > 0))

        total = (fii_buy + fii_sell + dii_buy + dii_sell).replace(0, np.nan)
        net   = fii_net + dii_net
        df['institutional_buying_pressure'] = ((net / total + 1) / 2 * 100).clip(0, 100).round(2)
        df['delivery_percentage']  = 50.0  # proxy
        df['institutional_activity_score'] = df['institutional_buying_pressure']
        df['institutional_sentiment'] = np.where(
            net > 0, 'BULLISH', np.where(net < 0, 'BEARISH', 'NEUTRAL')
        )
        df['dii_cash_flow'] = dii_net.round(2)

        # FII futures OI: not available without Zerodha (keep null)
        df.drop(columns=['trade_date','fii_buy','fii_sell','dii_buy','dii_sell','net_flow'],
                inplace=True, errors='ignore')
        df.drop(columns=['_date'], inplace=True, errors='ignore')
        return df

    def _grp12_global_sentiment(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Global sentiment from partially-filled global market columns.
        Forward-fill global data (changes once a day) then derive composite.
        """
        global_cols = ['dow_return','nasdaq_return','sp500_return',
                       'nikkei_return','hang_seng_return',
                       'usd_inr','crude_oil_price','gold_price',
                       'us_bond_10y_yield','dollar_index_dxy','vix_index',
                       'sgx_return','gap_up_down_percent']

        for col in global_cols:
            if col in df.columns:
                df[col] = df[col].ffill().bfill()

        # Global sentiment composite
        dow_ret  = df.get('dow_return', pd.Series(0, index=df.index)).fillna(0)
        sp_ret   = df.get('sp500_return', pd.Series(0, index=df.index)).fillna(0)
        nif_ret  = df.get('sgx_return', pd.Series(0, index=df.index)).fillna(0)
        vix      = df.get('vix_index', pd.Series(15, index=df.index)).fillna(15)
        usd_inr_chg = df.get('usd_inr', pd.Series(85, index=df.index)).pct_change().fillna(0)

        pos_global = np.sign(dow_ret) + np.sign(sp_ret) + np.sign(nif_ret)
        vix_score  = (1 - vix.clip(10, 40) / 40)

        df['global_sentiment_score'] = (
            (pos_global / 3 + 1) / 2 * 60 + vix_score * 40
        ).clip(0, 100).round(2)

        df['global_risk_sentiment'] = np.where(
            df['global_sentiment_score'] > 65, 'RISK_ON',
            np.where(df['global_sentiment_score'] < 35, 'RISK_OFF', 'NEUTRAL')
        )
        df['expected_market_direction'] = np.where(
            df['global_sentiment_score'] > 60, 'UP',
            np.where(df['global_sentiment_score'] < 40, 'DOWN', 'FLAT')
        )

        # VIX term structure slope (proxy)
        df['vix_term_structure_slope'] = (vix.diff(5) / 5).round(4)

        # Correlation metrics (proxies without real-time sectoral data)
        df['nifty_banknifty_correlation']  = 0.85   # historical typical
        df['global_market_correlation']    = 0.65
        df['sector_correlation_avg']       = 0.70
        df['correlation_regime'] = 'NORMAL'

        # Feature drift score proxy (rolling std of features)
        df['feature_drift_score'] = df['rolling_vol_20'].fillna(0) * 100
        df['drift_flag'] = (df['feature_drift_score'] > 5).astype(bool)

        # Volatility impact score
        df['volatility_impact_score'] = df.get('volatility_percentile', pd.Series(50, index=df.index)).fillna(50)

        # Macro event impact (proxy from global sentiment)
        df['macro_event_impact'] = ((df['global_sentiment_score'] - 50).abs() / 50 * 100).round(2)
        df['unexpected_news_impact'] = 0.0

        return df

    def _grp13_expiry_features(
        self, df: pd.DataFrame, cal_df: pd.DataFrame
    ) -> pd.DataFrame:
        """Expiry features from trading_calendar."""
        cal = cal_df.copy()
        cal['trade_date'] = pd.to_datetime(cal['trade_date']).dt.date
        expiry_dates = cal[cal['is_expiry_day'] == True]['trade_date'].values

        df['_date'] = pd.to_datetime(df['candle_time']).dt.date

        def _dte(d):
            future_expiries = sorted([e for e in expiry_dates if e >= d])
            return (future_expiries[0] - d).days if future_expiries else 7

        dte_series = df['_date'].map(_dte)
        df['days_to_expiry']           = dte_series.astype(int)
        df['is_expiry']                = (dte_series == 0).astype(bool)
        df['days_to_expiry_normalized'] = (dte_series / 7.0).clip(0, 1).round(4)
        df['theta_decay_acceleration'] = (1.0 / dte_series.replace(0, 1) * 10).round(4)
        df['time_value_ratio']         = df['days_to_expiry_normalized']
        df['gamma_risk_score']         = ((1 - df['days_to_expiry_normalized']) * 100).round(2)

        # Options corp events (future only)
        df['days_to_next_corporate_event'] = df.get('days_to_next_corporate_event', pd.Series(30, index=df.index)).fillna(30)
        df['upcoming_event_type']          = df.get('upcoming_event_type', pd.Series('NONE', index=df.index)).fillna('NONE')
        df['event_impact_score']           = df.get('event_impact_score', pd.Series(0.0, index=df.index)).fillna(0.0)

        df.drop(columns=['_date'], inplace=True, errors='ignore')
        return df

    def _grp14_macd_rsi_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        """MACD crossover and IV metrics."""
        # MACD from EMA20 vs EMA50
        ema20 = df['ema_20'].fillna(df['close_price'])
        ema50 = df['ema_50'].fillna(df['close_price'])
        macd_line = ema20 - ema50
        signal_line = macd_line.ewm(span=9, min_periods=1).mean()

        df['macd_crossover'] = np.where(
            (macd_line > signal_line) & (macd_line.shift(1) <= signal_line.shift(1)), 'BULLISH_CROSS',
            np.where((macd_line < signal_line) & (macd_line.shift(1) >= signal_line.shift(1)), 'BEARISH_CROSS', 'NONE')
        )

        # IV rank / ATM IV metrics (proxy from VIX percentile without options data)
        vp = df.get('vix_percentile', pd.Series(50, index=df.index)).fillna(50)
        df['iv_rank']            = vp.round(2)
        df['iv_percentile_rank'] = vp.round(2)
        df['iv_hv_ratio']        = (df.get('vix_index', pd.Series(15, index=df.index)).fillna(15) /
                                    (df.get('realized_volatility_10d', pd.Series(0.15, index=df.index)).fillna(0.15) * 100 + 1e-6)).round(4)
        df['atm_iv_change']      = df.get('vix_index', pd.Series(15, index=df.index)).diff().fillna(0).round(4)
        df['atm_iv_skew']        = 0.0  # no options data

        # PCR-based metrics (proxy)
        df['put_call_volume_ratio'] = 1.0  # neutral default
        df['call_put_oi_ratio_atm'] = 1.0
        df['pcr_oi_change_rate']    = 0.0
        df['oi_concentration_call'] = 0.0
        df['oi_concentration_put']  = 0.0
        df['max_pain_magnet_effect']= 0.0
        df['option_chain_bullish_score'] = df['market_sentiment_composite'].fillna(50)
        df['option_chain_bearish_score'] = (100 - df['market_sentiment_composite'].fillna(50))
        df['oi_buildup_pattern']    = 'NEUTRAL'

        # Market depth proxies (no order book without Zerodha)
        df['bid_ask_spread_percent']  = 0.02
        df['order_book_imbalance']    = 0.0
        df['large_trade_count']       = 0
        df['large_trade_volume']      = 0
        df['smart_money_indicator']   = df['institutional_buying_pressure'].fillna(50)
        df['market_depth_score']      = 50.0
        df['large_order_detected']    = False
        df['large_order_direction']   = 'NONE'
        df['bid_ask_ratio']           = 1.0
        df['bid_quantity']            = 0
        df['ask_quantity']            = 0
        df['advance_decline_momentum']= df.get('price_momentum_15min', pd.Series(0, index=df.index)).fillna(0)

        return df

    # ══════════════════════════════════════════════════════════════════════════
    # DB BULK UPDATE
    # ══════════════════════════════════════════════════════════════════════════

    def _bulk_update(self, df: pd.DataFrame):
        """
        Write computed features back to master_trading_feature_table
        using a temp-table UPDATE join strategy for efficiency.
        """
        import psycopg2
        from psycopg2 import sql as pgsql
        import psycopg2.extras

        conn_params = self.db.connection_string if hasattr(self.db, 'connection_string') else None

        # Get a raw psycopg2 connection
        try:
            conn = self.db.engine.raw_connection()
        except AttributeError:
            # Fallback: build from env / known params
            conn = psycopg2.connect(
                host=os.getenv('DB_HOST', 'localhost'),
                dbname=os.getenv('DB_NAME', 'trading_db'),
                user=os.getenv('DB_USER', 'postgres'),
                password=os.getenv('DB_PASSWORD', 'kskraju'),
                port=int(os.getenv('DB_PORT', 5432)),
            )

        # Determine columns to update (exclude identity/immutable cols)
        SKIP_COLS = {
            'id','candle_time','created_at',
            # Post-trade (only filled after execution)
            'trade_outcome','pnl_points','pnl_percent','max_favourable_excursion',
            'max_adverse_excursion','prediction_correct','error_type',
            'regime_change_flag_exit','execution_latency_ms','slippage_points',
            'slippage_percent','execution_quality_score',
            # Signal/model output (filled by signal engine)
            'signal_direction','signal_confidence','predicted_move_points',
            'predicted_move_percent','recommended_strike','recommended_option_type',
            'recommended_expiry','entry_price_expected','stop_loss_expected',
            'target_expected','trailing_sl_points','model_prediction','model_probability',
            # Live options (need Zerodha)
            'oi_ce','oi_pe','oi_change_ce','oi_change_pe','oi_percent_change_ce',
            'oi_percent_change_pe','oi_momentum_ce','oi_momentum_pe','oi_skewness',
            'total_oi','pcr','change_in_pcr','max_oi_strike_ce','max_oi_strike_pe',
            'iv_ce','iv_pe','iv_change_ce','iv_change_pe','iv_skewness',
            'delta_ce','delta_pe','gamma_ce','gamma_pe','theta_ce','theta_pe',
            'vega_ce','vega_pe','strike_price','ltp_ce','ltp_pe',
            'volume_ce','volume_pe','vwap_ce','vwap_pe',
            'buy_volume','sell_volume','order_imbalance_ratio',
            'aggressive_buy_volume','aggressive_sell_volume','cumulative_volume_delta',
            'spread_points','bid_volume_total','ask_volume_total',
            'advance_decline_ratio','market_breadth_score',
            'fii_futures_oi_change','fii_index_futures_oi','fii_index_futures_oi_change',
            'rolling_corr_price_oi',
        }

        update_cols = [c for c in df.columns if c not in SKIP_COLS and c in _get_table_columns(conn)]

        if not update_cols:
            logger.warning("No columns to update after filtering")
            conn.close()
            return

        cur = conn.cursor()
        try:
            # Load column precision info to clamp values before writing
            cur.execute(
                "SELECT column_name, numeric_precision, numeric_scale "
                "FROM information_schema.columns "
                "WHERE table_name='master_trading_feature_table' "
                "AND table_schema='public' AND data_type='numeric'"
            )
            prec_info = {}
            for row in cur.fetchall():
                cname, prec, scale = row
                if prec is not None and scale is not None:
                    max_int_digits = prec - scale
                    prec_info[cname] = 10 ** max_int_digits - 10 ** (-scale)

            # Clamp numeric columns to their precision limits
            for col in update_cols:
                if col in prec_info and df[col].dtype.kind == 'f':
                    lim = prec_info[col]
                    df[col] = df[col].replace([np.inf, -np.inf], np.nan).clip(-lim, lim)

            # Load actual column data types from information_schema (reliable)
            cur.execute(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_name='master_trading_feature_table' AND table_schema='public'"
            )
            col_types = {r[0]: r[1] for r in cur.fetchall()}

            def _actual_cast(col: str) -> str:
                dt = col_types.get(col, 'numeric')
                if 'bool' in dt:
                    return 'BOOLEAN'
                if 'int' in dt:
                    return 'BIGINT'
                if dt in ('character varying', 'text', 'varchar'):
                    return 'VARCHAR'
                return 'NUMERIC'

            # Create temp table
            columns_def = ', '.join([f'"{c}" TEXT' for c in ['id'] + update_cols])
            cur.execute(f"CREATE TEMP TABLE _fi_tmp ({columns_def}) ON COMMIT DROP")

            # Prepare batch rows
            rows = []
            for _, row in df[['id'] + update_cols].iterrows():
                rec = []
                for c in ['id'] + update_cols:
                    v = row[c]
                    if pd.isna(v) or v is None or v == 'nan':
                        rec.append(None)
                    elif isinstance(v, (bool, np.bool_)):
                        rec.append(str(v).lower())
                    elif isinstance(v, (float, np.float32, np.float64)):
                        # avoid scientific notation; cast int-like floats cleanly
                        if _actual_cast(c) in ('BIGINT', 'INTEGER'):
                            rec.append(str(int(v)))
                        else:
                            rec.append(f'{v:.6f}')
                    else:
                        rec.append(str(v) if not isinstance(v, str) else v)
                rows.append(tuple(rec))

            psycopg2.extras.execute_batch(
                cur,
                f"INSERT INTO _fi_tmp VALUES ({','.join(['%s']*len(['id']+update_cols))})",
                rows,
                page_size=500
            )

            # Dynamic UPDATE from temp table
            set_clause = ', '.join([
                f'"{c}" = CASE WHEN t."{c}" IS NOT NULL THEN t."{c}"::{_actual_cast(c)} ELSE m."{c}" END'
                for c in update_cols
            ])
            cur.execute(
                f'UPDATE master_trading_feature_table m '
                f'SET {set_clause} '
                f'FROM _fi_tmp t '
                f'WHERE m.id = t.id::BIGINT'
            )
            updated = cur.rowcount
            conn.commit()
            logger.info(f"FeatureImputer: updated {updated:,} rows × {len(update_cols)} columns")
        except Exception as e:
            conn.rollback()
            logger.error(f"FeatureImputer bulk update failed: {e}")
            raise
        finally:
            cur.close()
            conn.close()


# ── Helpers ────────────────────────────────────────────────────────────────────

def stride_na(series: pd.Series, fillval) -> pd.Series:
    """Replace NaN with fillval in a pandas Series."""
    return series.fillna(fillval)


def _pg_cast(col: str) -> str:
    """Return the PostgreSQL cast type for common column name patterns."""
    # Explicit numeric overrides (must come before pattern checks)
    NUMERIC_EXACT = {
        'breakout_probability', 'mean_reversion_probability',
        'regime_transition_probability', 'theta_decay_acceleration',
        'gamma_risk_score', 'trade_quality_score',
        'global_sentiment_score', 'news_sentiment_score',
        'market_sentiment_composite', 'nifty_trend_strength',
        'liquidity_quality_score', 'execution_confidence_score',
        'fear_greed_index', 'contrarian_indicator',
        'signal_strength_composite', 'trend_alignment_score',
        'momentum_strength_score', 'price_efficiency_ratio',
        'vix_percentile', 'atr_percentile', 'volatility_percentile',
        'volatility_zscore', 'regime_confidence',
        'volatility_risk_premium', 'macro_event_impact',
        'unexpected_news_impact', 'volatility_impact_score',
        'institutional_sentiment', 'institutional_buying_pressure',
        'fii_dii_net_activity', 'fii_cash_flow_today', 'dii_cash_flow_today',
        'global_risk_sentiment', 'vix_term_structure_slope',
        'feature_drift_score', 'expected_market_direction',
        'risk_reward_ratio', 'probability_of_success',
    }
    if col in NUMERIC_EXACT:
        return 'NUMERIC'

    BOOL_PATTERNS   = {'_flag', 'is_', '_bool', 'regime_change', 'gap_filled',
                       'doji', 'hammer', 'shooting_star', 'in_support', 'in_resistance',
                       'near_fib', 'morning_star', 'evening_star',
                       'fii_dii_divergence', 'large_order'}
    INT_PATTERNS    = {'minutes_', 'days_to_', '_count', '_size', 'position_size',
                       'lot', '_int', '_quantity', '_ticks'}
    TEXT_PATTERNS   = {'_regime', '_direction', 'crossover', '_pattern', 'correlation_regime',
                       'time_block', 'gap_type', 'gap_size',
                       'volatility_regime', '_type', '_label', 'ticker',
                       'engulfing', 'nearest_pivot'}

    for p in BOOL_PATTERNS:
        if p in col:
            return 'BOOLEAN'
    for p in TEXT_PATTERNS:
        if p in col:
            return 'VARCHAR'
    for p in INT_PATTERNS:
        if p in col:
            return 'INTEGER'
    return 'NUMERIC'  # default


def _get_table_columns(conn) -> set:
    """Return set of column names that exist in master_trading_feature_table."""
    cur = conn.cursor()
    cur.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_name='master_trading_feature_table' AND table_schema='public'"
    )
    result = {r[0] for r in cur.fetchall()}
    cur.close()
    return result


# ── Standalone runner ──────────────────────────────────────────────────────────

if __name__ == '__main__':
    from loguru import logger
    logger.info("Starting FeatureImputer backfill …")
    imputer = FeatureImputer()
    imputer.backfill_all()
    logger.info("Done.")
