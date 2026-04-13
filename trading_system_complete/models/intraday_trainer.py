"""
Intraday Model Trainer
======================
Trains lightweight ML models on same-day market candle segments.

Architecture Principles (Senior Data Scientist, 20+ years):
─────────────────────────────────────────────────────────────
1. DATA WINDOW DISCIPLINE
   Every intraday candle window (morning / afternoon) is fingerprinted
   as SHA-256(date + session_type + row_count + price_checksum).
   A window may be trained on AT MOST MAX_USES = 3 times.
   After MAX_USES passes the window is LOCKED (is_exhausted = True).
   No further training happens until a new day produces a new window.

2. TRAINING VARIATION — anti-overfitting via hyper-parameter diversity
   Successive runs on the same window use INCREASING regularisation:
     Run 1 → LightGBM  (n_est=80,  depth=4, alpha=0.5)   broad learning
     Run 2 → LightGBM  (n_est=100, depth=3, alpha=1.5)   constrained
     Run 3 → Logistic Regression (C=0.1, lbfgs)           max stability
   This builds a mini-ensemble trained on one window with three different
   regularisation regimes.  Diversity comes from hyper-parameters, NOT
   from repeating exactly the same fit, so bias does not compound.

3. AUTO-SCHEDULED SESSIONS
   MORNING   (09:15 – 12:00 IST)  → auto-triggered at 12:00
   AFTERNOON (12:00 – 15:30 IST)  → auto-triggered at 15:31
   EOD_FULL  (09:15 – 15:30 IST)  → optional full-day combined retrain
   All three respect the MAX_USES guard independently.

4. FEATURE ALIGNMENT WITH AllModelsSignalEngine
   Training features are the EXACT 16-element vector produced by
   trading.signal_engine._SignalEngine._features() at inference time.
   This means intraday PKLs load into AllModelsSignalEngine without any
   dimension mismatch — n_features_in_ == 16 on both sides.

5. MINIMUM DATA GATE
   We require ≥ MIN_CANDLES (30) labelled samples after target creation.
   Partial / early-close sessions are gracefully skipped.

6. DATA FRESHNESS GUARANTEE
   Training uses only the current session window (no historical days).
   This prevents stale-regime contamination while the intraday models
   serve as same-day "bias correction" on top of the 30-day baseline.
"""

import os
import sys
import json
import hashlib
import threading
from datetime import datetime, date, time as dtime
from loguru import logger

import numpy as np
import pandas as pd
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score, accuracy_score, precision_score, recall_score
import lightgbm as lgb
import joblib

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from utils.database import db

# ── Constants ────────────────────────────────────────────────────────────────
_SAVED_DIR  = os.path.join(os.path.dirname(__file__), 'saved')
MAX_USES    = 3       # max training passes per data window
MIN_CANDLES = 30      # minimum labelled samples to start training

# Session definitions: (window_start, window_end)
SESSIONS = {
    'MORNING':   (dtime(9,  15), dtime(12,  0)),
    'AFTERNOON': (dtime(12,  0), dtime(15, 30)),
    'EOD_FULL':  (dtime(9,  15), dtime(15, 30)),
}

# Map session → short display labels
SESSION_LABELS = {
    'MORNING':   '09:15 – 12:00',
    'AFTERNOON': '12:00 – 15:30',
    'EOD_FULL':  '09:15 – 15:30 (full day)',
}

# ── Standalone indicator helpers (no signal_engine import to avoid circular dep)
def _ema(prices: np.ndarray, period: int) -> np.ndarray:
    """Vectorised EMA over array."""
    result = np.empty_like(prices, dtype=float)
    k = 2.0 / (period + 1)
    result[0] = prices[0]
    for i in range(1, len(prices)):
        result[i] = prices[i] * k + result[i - 1] * (1 - k)
    return result


def _rsi_series(prices: np.ndarray, period: int = 14) -> np.ndarray:
    """Rolling RSI (simple Wilder smoothing)."""
    n = len(prices)
    rsi = np.full(n, 50.0)
    if n < period + 1:
        return rsi
    deltas = np.diff(prices)
    gains  = np.maximum(deltas, 0.0)
    losses = np.maximum(-deltas, 0.0)
    # Seed with simple mean
    avg_g = gains[:period].mean()
    avg_l = losses[:period].mean()
    for i in range(period, n - 1):
        avg_g = (avg_g * (period - 1) + gains[i])  / period
        avg_l = (avg_l * (period - 1) + losses[i]) / period
        rs = avg_g / avg_l if avg_l > 1e-10 else 100.0
        rsi[i + 1] = 100 - 100 / (1 + rs)
    rsi[period] = 100 - 100 / (1 + (avg_g / avg_l if avg_l > 1e-10 else 100))
    return rsi


def _atr_series(highs: np.ndarray, lows: np.ndarray,
                closes: np.ndarray, period: int = 14) -> np.ndarray:
    """Rolling ATR."""
    n = len(closes)
    atr_arr = np.zeros(n)
    for i in range(1, n):
        tr = max(highs[i] - lows[i],
                 abs(highs[i] - closes[i - 1]),
                 abs(lows[i]  - closes[i - 1]))
        atr_arr[i] = tr
    # Simple MA (EMA-based Wilder)
    k   = 1.0 / period
    out = np.zeros(n)
    out[period] = atr_arr[1:period + 1].mean()
    for i in range(period + 1, n):
        out[i] = atr_arr[i] * k + out[i - 1] * (1 - k)
    return out


def _vwap_series(closes: np.ndarray, highs: np.ndarray,
                 lows: np.ndarray, volumes: np.ndarray) -> np.ndarray:
    """Intraday cumulative VWAP."""
    tp  = (highs + lows + closes) / 3.0
    vols = np.where(volumes > 0, volumes, 1.0)
    cum_pv = np.cumsum(tp * vols)
    cum_v  = np.cumsum(vols)
    return cum_pv / cum_v


# ─────────────────────────────────────────────────────────────────────────────

class IntradayTrainer:
    """
    Manages intraday training windows, tracks use counts, and trains
    lightweight models that slot directly into AllModelsSignalEngine.
    """

    def __init__(self, progress_callback=None):
        self.db    = db
        self._cb   = progress_callback or (lambda stage, msg, pct: None)
        self._lock = threading.Lock()
        self._ensure_table()

    # ── DB setup ─────────────────────────────────────────────────────────────

    def _ensure_table(self):
        """Create intraday_training_sessions if it does not exist."""
        try:
            self.db.execute_update("""
                CREATE TABLE IF NOT EXISTS intraday_training_sessions (
                    id                  BIGSERIAL       PRIMARY KEY,
                    training_date       DATE            NOT NULL,
                    session_type        VARCHAR(20)     NOT NULL,
                    window_start        TIMESTAMP       NOT NULL,
                    window_end          TIMESTAMP       NOT NULL,
                    window_fingerprint  VARCHAR(64)     NOT NULL,
                    candle_count        INTEGER         DEFAULT 0,
                    use_count           INTEGER         DEFAULT 0,
                    max_uses            INTEGER         DEFAULT 3,
                    is_exhausted        BOOLEAN         DEFAULT FALSE,
                    run_configs         JSONB           DEFAULT '[]'::jsonb,
                    best_model          VARCHAR(60),
                    best_f1             NUMERIC(5,4)    DEFAULT 0,
                    total_training_secs NUMERIC(10,2)   DEFAULT 0,
                    created_at          TIMESTAMP       DEFAULT NOW(),
                    updated_at          TIMESTAMP       DEFAULT NOW(),
                    UNIQUE (training_date, session_type, window_fingerprint)
                )
            """)
        except Exception as e:
            logger.warning(f"IntradayTrainer._ensure_table: {e}")

    # ── Public API ────────────────────────────────────────────────────────────

    def can_train(self, session_type: str) -> tuple:
        """
        Returns (can_train: bool, reason: str).
        Checks fingerprint of current live window.
        """
        if session_type not in SESSIONS:
            return False, f"Unknown session: {session_type}"

        df = self._load_candles(session_type)
        if df is None or len(df) < MIN_CANDLES:
            cnt = 0 if df is None else len(df)
            return False, f"Insufficient candles: {cnt} < {MIN_CANDLES} required"

        fp  = self._fingerprint(session_type, df)
        row = self._load_session_by_fp(fp)

        if row is None:
            return True, "New data window — first training pass available"
        if row['is_exhausted']:
            uc, mu = row['use_count'], row['max_uses']
            return False, f"Window exhausted ({uc}/{mu} passes used)"
        rem = row['max_uses'] - row['use_count']
        return True, f"{rem} training pass(es) remaining on this window"

    def train_session(self, session_type: str) -> dict:
        """
        Run ONE training pass on the current intraday window.
        Increments use_count.  Locks window when MAX_USES is reached.

        Returns a detailed result dict suitable for API / WebSocket responses.
        """
        if session_type not in SESSIONS:
            return {"trained": False, "reason": f"Unknown session_type: {session_type}"}

        # ── 1. Load raw candles ───────────────────────────────────────────────
        self._cb('intraday', f'Loading {session_type} candles…', 5)
        df = self._load_candles(session_type)
        if df is None or len(df) < MIN_CANDLES:
            cnt = 0 if df is None else len(df)
            return {"trained": False,
                    "reason": f"Not enough data: {cnt} candles (need ≥{MIN_CANDLES})"}

        # ── 2. Fingerprint + use-count guard ─────────────────────────────────
        fp  = self._fingerprint(session_type, df)
        row = self._load_session_by_fp(fp)

        if row and row['is_exhausted']:
            return {
                "trained":   False,
                "reason":    f"Window exhausted — {row['use_count']}/{row['max_uses']} "
                             "passes completed. Wait for tomorrow's session.",
                "use_count": row['use_count'],
                "max_uses":  row['max_uses'],
                "session_type": session_type,
            }

        run_index = (row['use_count'] if row else 0) + 1  # 1, 2, or 3

        # ── 3. Feature engineering ────────────────────────────────────────────
        self._cb('intraday', f'Engineering features (run {run_index}/{MAX_USES})…', 20)
        X, y = self._build_features(df)
        if X is None or len(X) < MIN_CANDLES:
            return {"trained": False,
                    "reason": "Too few labelled samples after feature engineering"}

        # ── 4. Train ──────────────────────────────────────────────────────────
        self._cb('intraday', f'Training {session_type} model run {run_index}…', 45)
        t_start = datetime.now()
        model, scaler, metrics = self._train_run(X, y, run_index, session_type)
        elapsed = (datetime.now() - t_start).total_seconds()

        # ── 5. Save PKL ───────────────────────────────────────────────────────
        model_name = f"intraday_{session_type.lower()}_r{run_index}"
        self._save_model(model_name, model, scaler, metrics, df, session_type, run_index)

        # ── 6. Update DB record ───────────────────────────────────────────────
        exhausted = (run_index >= MAX_USES)
        self._upsert_session(
            session_type, df, fp, run_index,
            model_name, metrics, elapsed, exhausted, row
        )

        # ── 7. Hot-reload AllModelsSignalEngine ───────────────────────────────
        try:
            from trading.signal_engine import multi_signal_engine
            multi_signal_engine.reload_all()
        except Exception as _re:
            logger.debug(f"IntradayTrainer: multi_signal_engine reload — {_re}")

        self._cb('intraday',
                 f'Run {run_index} complete — F1={metrics["f1"]:.4f}  '
                 f'acc={metrics["accuracy"]:.4f}' +
                 ('  [WINDOW EXHAUSTED]' if exhausted else ''),
                 98)
        logger.info(
            f"IntradayTrainer: {session_type} run {run_index}/{MAX_USES} "
            f"→ {model_name}  F1={metrics['f1']:.4f}  {elapsed:.1f}s"
            + ('  [exhausted]' if exhausted else '')
        )
        return {
            "trained":        True,
            "run_index":      run_index,
            "max_uses":       MAX_USES,
            "exhausted":      exhausted,
            "model_name":     model_name,
            "session_type":   session_type,
            "candles":        len(df),
            "samples":        int(X.shape[0]),
            "features":       int(X.shape[1]),
            "f1":             round(metrics['f1'],       4),
            "accuracy":       round(metrics['accuracy'], 4),
            "precision":      round(metrics['precision'], 4),
            "recall":         round(metrics['recall'],   4),
            "train_accuracy": round(metrics['train_accuracy'], 4),
            "training_secs":  round(elapsed, 1),
            "window_time":    SESSION_LABELS[session_type],
        }

    def get_today_status(self) -> list:
        """
        Return training session status for today (all three sessions).
        Used by the UI Training Engine card.
        """
        today = date.today()
        try:
            rows = self.db.execute_query("""
                SELECT session_type, use_count, max_uses, is_exhausted,
                       best_model, best_f1, candle_count,
                       total_training_secs, updated_at, run_configs
                FROM intraday_training_sessions
                WHERE training_date = %s
                ORDER BY session_type
            """, (today,))
        except Exception:
            rows = []

        result = []
        for stype in ['MORNING', 'AFTERNOON', 'EOD_FULL']:
            row = next((r for r in (rows or []) if r.get('session_type') == stype), None)
            if row:
                remaining = int(row['max_uses']) - int(row['use_count'])
                result.append({
                    "session_type":    stype,
                    "label":           SESSION_LABELS[stype],
                    "use_count":       int(row['use_count']),
                    "max_uses":        int(row['max_uses']),
                    "remaining_runs":  remaining,
                    "is_exhausted":    bool(row['is_exhausted']),
                    "best_model":      row.get('best_model') or '—',
                    "best_f1":         float(row.get('best_f1') or 0),
                    "candles":         int(row.get('candle_count') or 0),
                    "total_secs":      float(row.get('total_training_secs') or 0),
                    "last_trained":    str(row.get('updated_at') or ''),
                    "status":          "EXHAUSTED" if row['is_exhausted']
                                       else f"ACTIVE ({remaining} run{'s' if remaining != 1 else ''} left)",
                })
            else:
                # Not yet trained today
                can, reason = self.can_train(stype)
                result.append({
                    "session_type":    stype,
                    "label":           SESSION_LABELS[stype],
                    "use_count":       0,
                    "max_uses":        MAX_USES,
                    "remaining_runs":  MAX_USES,
                    "is_exhausted":    False,
                    "best_model":      None,
                    "best_f1":         0.0,
                    "candles":         0,
                    "total_secs":      0.0,
                    "last_trained":    None,
                    "can_train":       can,
                    "status":          "READY" if can else f"WAITING ({reason})",
                })
        return result

    def get_history(self, days: int = 14) -> list:
        """Recent training session history across all session types."""
        try:
            rows = self.db.execute_query("""
                SELECT training_date, session_type, use_count, max_uses,
                       is_exhausted, best_model, best_f1, candle_count,
                       total_training_secs, updated_at
                FROM intraday_training_sessions
                WHERE training_date >= CURRENT_DATE - INTERVAL '%s days'
                ORDER BY updated_at DESC
                LIMIT 100
            """, (days,))
            return [dict(r) for r in rows] if rows else []
        except Exception:
            return []

    # ── Feature Engineering ───────────────────────────────────────────────────

    def _build_features(self, df: pd.DataFrame) -> tuple:
        """
        Build the SAME 16-element feature vector as
        trading.signal_engine._SignalEngine._features() so that intraday
        model PKLs are directly usable by AllModelsSignalEngine._predict_one()
        without any dimension mismatch.

        Features (indices match signal_engine):
          0  close_price
          1  ema9
          2  ema21
          3  ema5
          4  ema50
          5  rsi14
          6  atr14
          7  vwap
          8  pct_vs_vwap        (close - vwap) / vwap * 100
          9  ema_spread          ema9 - ema21
          10 roc5               5-candle rate-of-change %
          11 roc10
          12 roc20
          13 atr_pct            atr14 / close * 100
          14 high_5bar          max(high[i-4:i+1])
          15 low_5bar           min(low[i-4:i+1])

        Target: forward 5-candle close > +0.3%
        """
        df = df.copy().sort_values('candle_time').reset_index(drop=True)
        n  = len(df)

        closes  = df['close_price'].astype(float).values
        highs   = df['high_price'].astype(float).values
        lows    = df['low_price'].astype(float).values
        volumes = df['volume'].fillna(0).astype(float).values

        # Rolling indicators
        em5  = _ema(closes, 5)
        em9  = _ema(closes, 9)
        em21 = _ema(closes, 21)
        em50 = _ema(closes, 50)
        rsi14 = _rsi_series(closes, 14)
        atr14 = _atr_series(highs, lows, closes, 14)
        vwap  = _vwap_series(closes, highs, lows, volumes)

        # Rate of change
        roc5  = np.array([(closes[i] - closes[max(0, i - 5)])  / max(closes[max(0, i - 5)],  1e-6) * 100 for i in range(n)])
        roc10 = np.array([(closes[i] - closes[max(0, i - 10)]) / max(closes[max(0, i - 10)], 1e-6) * 100 for i in range(n)])
        roc20 = np.array([(closes[i] - closes[max(0, i - 20)]) / max(closes[max(0, i - 20)], 1e-6) * 100 for i in range(n)])

        # 5-bar high/low
        high5 = np.array([highs[max(0, i - 4):i + 1].max() for i in range(n)])
        low5  = np.array([lows[max(0, i - 4):i + 1].min()  for i in range(n)])

        # Derived
        pct_vwap   = (closes - vwap) / np.where(vwap > 0, vwap, 1) * 100
        ema_spread = em9 - em21
        atr_pct    = atr14 / np.where(closes > 0, closes, 1) * 100

        features = np.column_stack([
            closes,      # 0
            em9,         # 1
            em21,        # 2
            em5,         # 3
            em50,        # 4
            rsi14,       # 5
            atr14,       # 6
            vwap,        # 7
            pct_vwap,    # 8
            ema_spread,  # 9
            roc5,        # 10
            roc10,       # 11
            roc20,       # 12
            atr_pct,     # 13
            high5,       # 14
            low5,        # 15
        ])  # shape (n, 16)

        # Forward 5-candle target
        fwd    = np.full(n, np.nan)
        fwd[:-5] = closes[5:]
        target = ((fwd / np.where(closes > 0, closes, 1) - 1) > 0.003).astype(int)

        valid = ~np.isnan(fwd)
        # Drop first 20 candles (warm-up for indicators)
        valid[:20] = False

        X = features[valid]
        y = target[valid]

        # Clip extreme values; impute any remaining NaN with median
        X = np.clip(X, -1e6, 1e6)
        for j in range(X.shape[1]):
            nan_mask = np.isnan(X[:, j])
            if nan_mask.any():
                X[nan_mask, j] = float(np.nanmedian(X[:, j]))

        if len(X) < MIN_CANDLES:
            return None, None

        return X, y

    # ── Training Variants ─────────────────────────────────────────────────────

    def _train_run(self, X: np.ndarray, y: np.ndarray,
                   run_index: int, session_type: str) -> tuple:
        """
        Three training variants with increasing regularisation:

        Run 1: LightGBM, moderate reg  — broad intraday pattern discovery
        Run 2: LightGBM, heavy reg     — reinforces reliable patterns only
        Run 3: Logistic Regression     — maximum stability / interpretability

        80/20 time-ordered train/test split (no shuffle — respects temporal order).
        """
        split   = int(len(X) * 0.80)
        X_tr, X_te = X[:split], X[split:]
        y_tr, y_te = y[:split], y[split:]

        scaler  = StandardScaler()
        X_tr_s  = scaler.fit_transform(X_tr)
        X_te_s  = scaler.transform(X_te)

        # ── Model selection by run_index ──────────────────────────────────────
        if run_index == 1:
            # Run 1: Moderate LightGBM — explore broad patterns
            model = lgb.LGBMClassifier(
                n_estimators=80, max_depth=4, num_leaves=15,
                learning_rate=0.05, subsample=0.8, colsample_bytree=0.9,
                min_child_samples=10, reg_alpha=0.5, reg_lambda=1.0,
                class_weight='balanced', random_state=42, verbose=-1,
            )
        elif run_index == 2:
            # Run 2: Regularised LightGBM — constrain to reliable signals only
            model = lgb.LGBMClassifier(
                n_estimators=100, max_depth=3, num_leaves=10,
                learning_rate=0.03, subsample=0.7, colsample_bytree=0.8,
                min_child_samples=20, reg_alpha=1.5, reg_lambda=3.0,
                class_weight='balanced', random_state=123, verbose=-1,
            )
        else:
            # Run 3: Logistic Regression — maximum generalisability, zero overfitting
            model = LogisticRegression(
                C=0.1, max_iter=500, class_weight='balanced',
                solver='lbfgs', random_state=42,
            )

        model.fit(X_tr_s, y_tr)
        p_te = model.predict(X_te_s)
        p_tr = model.predict(X_tr_s)

        pos_rate = float(y.mean() * 100)
        metrics  = {
            'f1':             round(float(f1_score(y_te,  p_te,  zero_division=0)), 4),
            'accuracy':       round(float(accuracy_score(y_te,   p_te)), 4),
            'precision':      round(float(precision_score(y_te,  p_te,  zero_division=0)), 4),
            'recall':         round(float(recall_score(y_te,     p_te,  zero_division=0)), 4),
            'train_accuracy': round(float(accuracy_score(y_tr,   p_tr)), 4),
            'samples_train':  int(len(X_tr)),
            'samples_test':   int(len(X_te)),
            'positive_pct':   round(pos_rate, 1),
            'run_index':      run_index,
            'session_type':   session_type,
            'model_type':     'lightgbm' if run_index <= 2 else 'logistic_regression',
        }
        return model, scaler, metrics

    # ── Persistence ───────────────────────────────────────────────────────────

    def _save_model(self, model_name: str, model, scaler,
                    metrics: dict, df: pd.DataFrame,
                    session_type: str, run_index: int):
        """Save intraday model PKL in AllModelsSignalEngine-compatible format."""
        os.makedirs(_SAVED_DIR, exist_ok=True)
        path = os.path.join(_SAVED_DIR, f"{model_name}_model.pkl")
        payload = {
            'model':              model,
            'scaler':             scaler,
            # Signal-engine expects 'feature_columns' list; 16 elements
            'feature_columns':    [f'intraday_f{i:02d}' for i in range(16)],
            'metrics':            metrics,
            'is_intraday':        True,
            'session_type':       session_type,
            'run_index':          run_index,
            'max_uses':           MAX_USES,
            'training_date':      date.today().isoformat(),
            'candle_window':      (
                df['candle_time'].min().isoformat(),
                df['candle_time'].max().isoformat(),
            ),
            'trained_at':         datetime.now().isoformat(),
        }
        joblib.dump(payload, path)
        logger.info(f"IntradayTrainer: saved → {os.path.basename(path)}")

    # ── DB Helpers ────────────────────────────────────────────────────────────

    @staticmethod
    def _fingerprint(session_type: str, df: pd.DataFrame) -> str:
        """
        SHA-256 fingerprint of the candle window.
        Changes whenever the dataset changes (new candles, different close prices).
        Same data → same fingerprint → bumps use_count instead of new row.
        """
        checksum = round(float(df['close_price'].sum()), 2)
        sig = f"{date.today().isoformat()}|{session_type}|{len(df)}|{checksum}"
        return hashlib.sha256(sig.encode()).hexdigest()[:32]

    def _load_session_by_fp(self, fingerprint: str) -> dict | None:
        """Load today's session record matching a fingerprint."""
        try:
            rows = self.db.execute_query("""
                SELECT id, use_count, max_uses, is_exhausted,
                       best_f1, best_model, run_configs
                FROM intraday_training_sessions
                WHERE training_date = CURRENT_DATE
                  AND window_fingerprint = %s
            """, (fingerprint,))
            return dict(rows[0]) if rows else None
        except Exception:
            return None

    def _upsert_session(self, session_type: str, df: pd.DataFrame,
                        fp: str, run_index: int, model_name: str,
                        metrics: dict, elapsed: float,
                        exhausted: bool, existing_row: dict | None):
        """Insert or update the session tracking record."""
        st, et  = SESSIONS[session_type]
        w_start = datetime.combine(date.today(), st)
        w_end   = datetime.combine(date.today(), et)

        # Accumulate run configs for audit trail
        old_configs = []
        if existing_row:
            try:
                old_configs = json.loads(existing_row.get('run_configs') or '[]')
            except Exception:
                pass
        old_configs.append({
            'run':     run_index,
            'model':   model_name,
            'f1':      metrics['f1'],
            'acc':     metrics['accuracy'],
            'secs':    round(elapsed, 1),
            'ts':      datetime.now().isoformat(),
        })

        try:
            self.db.execute_update("""
                INSERT INTO intraday_training_sessions
                    (training_date, session_type, window_start, window_end,
                     window_fingerprint, candle_count, use_count, max_uses,
                     is_exhausted, run_configs, best_model, best_f1,
                     total_training_secs, updated_at)
                VALUES (CURRENT_DATE, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s::jsonb, %s, %s, %s, NOW())
                ON CONFLICT (training_date, session_type, window_fingerprint)
                DO UPDATE SET
                    use_count           = EXCLUDED.use_count,
                    is_exhausted        = EXCLUDED.is_exhausted,
                    run_configs         = EXCLUDED.run_configs,
                    best_model          = CASE
                        WHEN EXCLUDED.best_f1 >= intraday_training_sessions.best_f1
                        THEN EXCLUDED.best_model
                        ELSE intraday_training_sessions.best_model END,
                    best_f1             = GREATEST(
                        intraday_training_sessions.best_f1, EXCLUDED.best_f1),
                    total_training_secs = intraday_training_sessions.total_training_secs
                                          + EXCLUDED.total_training_secs,
                    updated_at          = NOW()
            """, (
                session_type, w_start, w_end,
                fp, len(df),
                run_index, MAX_USES, exhausted,
                json.dumps(old_configs),
                model_name, metrics['f1'],
                elapsed,
            ))
        except Exception as e:
            logger.warning(f"IntradayTrainer._upsert_session: {e}")

    def _load_candles(self, session_type: str) -> pd.DataFrame | None:
        """Fetch today's 3-min candles for the given session window."""
        st, et = SESSIONS[session_type]
        try:
            df = self.db.read_sql("""
                SELECT candle_time, open_price, high_price, low_price,
                       close_price, volume
                FROM nifty_3m_candle
                WHERE DATE(candle_time) = CURRENT_DATE
                  AND candle_time::time >= %(st)s::time
                  AND candle_time::time <= %(et)s::time
                ORDER BY candle_time ASC
            """, params={'st': str(st), 'et': str(et)})
            return df if df is not None and not df.empty else None
        except Exception as e:
            logger.warning(f"IntradayTrainer._load_candles({session_type}): {e}")
            return None


# ─── Module-level singleton ───────────────────────────────────────────────────
intraday_trainer = IntradayTrainer()
