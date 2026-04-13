"""
Multi-Model Trainer
===================
Trains 4 production-ready trading models + 1 ensemble meta-model:
  1. XGBoost
  2. LightGBM
  3. Random Forest
  4. Gradient Boost
  5. Ensemble (stacked LightGBM meta-model over the above 4)

Data Scientist decision on training window
------------------------------------------
  Minimum : 30 trading sessions  (~1.5 expiry cycles, minimum regime coverage)
  Maximum : 63 trading sessions  (~3 months / ~3 expiry cycles)
  Default : all available sessions, capped at 63

  Rationale: more data prevents overfitting for tree models with regularisation.
  Capping at 63 prevents stale regime data from hurting pattern relevance.
  LSTM excluded — TensorFlow is not in this environment.
"""

import os
import pandas as pd
import numpy as np
from datetime import datetime
from sklearn.model_selection import TimeSeriesSplit
from sklearn.preprocessing import StandardScaler
from sklearn.ensemble import RandomForestClassifier, GradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, precision_score, recall_score, f1_score
import xgboost as xgb
import lightgbm as lgb
import joblib
from loguru import logger
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from utils.database import db

# ── Training window bounds (data-scientist decision) ──────────────────────────
MIN_SESSIONS = 30   # absolute minimum
MAX_SESSIONS = 63   # ~3 months — cap to avoid stale-regime data

# Columns that must NEVER be features (data leakage or non-features)
_EXCLUDE = {
    'candle_time', 'trade_outcome', 'pnl_points', 'pnl_percent',
    'prediction_correct', 'error_type', 'future_return', 'target',
    'trade_id', 'order_id', 'exit_price', 'entry_price',
    'id', 'candle_id',   # auto-increment PK leaks temporal order
}

_SAVED_DIR = os.path.join(os.path.dirname(__file__), 'saved')


class MultiModelTrainer:
    """
    Trains 5 trading models (4 base + 1 ensemble) on the last
    N trading sessions from master_trading_feature_table.
    """

    def __init__(self, progress_callback=None):
        """
        progress_callback(stage, message, pct) — optional, called at milestones
        so the API layer can push WebSocket events without coupling this module.
        """
        self.db               = db
        self.scaler           = StandardScaler()
        self.models           = {}
        self.feature_columns  = []
        self.performance_metrics = {}
        self._sessions_used   = 0
        self._rows_used       = 0
        self._cb = progress_callback or (lambda stage, msg, pct: None)
    
    # ── Data loading ───────────────────────────────────────────────────────────

    def load_and_prepare_data(self, sessions: int = MAX_SESSIONS) -> tuple:
        """
        Load the last `sessions` trading sessions (distinct dates).
        Uses session-based query so it always works even when DB hasn't
        been refreshed today (no CURRENT_DATE - INTERVAL dependency).

        Returns (X: ndarray, y: ndarray)
        """
        n = min(max(int(sessions), MIN_SESSIONS), MAX_SESSIONS)
        self._cb('loading', f'Querying last {n} trading sessions from DB…', 5)
        logger.info(f'MultiModelTrainer: loading last {n} trading sessions')

        # Pull all candles from the last N distinct trading dates
        query = """
            SELECT *
            FROM master_trading_feature_table
            WHERE DATE(candle_time) IN (
                SELECT DISTINCT DATE(candle_time)
                FROM   master_trading_feature_table
                ORDER  BY DATE(candle_time) DESC
                LIMIT  %(n)s
            )
            ORDER BY candle_time ASC
        """
        df = self.db.read_sql(query, params={'n': n})

        if df.empty:
            raise ValueError('No training data in master_trading_feature_table')

        actual_sessions = df['candle_time'].dt.date.nunique()
        actual_rows     = len(df)

        # ── 30-session gate: refuse to train on insufficient data ─────────────
        if actual_sessions < MIN_SESSIONS:
            raise ValueError(
                f'Insufficient data: only {actual_sessions} trading sessions available. '
                f'Need at least {MIN_SESSIONS}. '
                f'Run populate_training_data.py first, then re-trigger training.'
            )
        logger.info(f'Loaded {actual_rows} candles across {actual_sessions} sessions')
        self._cb('loading', f'Loaded {actual_rows} candles ({actual_sessions} sessions)', 15)

        # ── Target: 1 if 5-candle forward return > +0.3% ─────────────────────
        df = df.sort_values('candle_time').reset_index(drop=True)
        df['_fwd_ret'] = df['close_price'].shift(-5) / df['close_price'] - 1
        df['target']   = (df['_fwd_ret'] > 0.003).astype(int)

        # ── Feature selection ─────────────────────────────────────────────────
        feature_cols  = [c for c in df.columns if c not in _EXCLUDE]
        numeric_cols  = df[feature_cols].select_dtypes(include=[np.number]).columns.tolist()

        df[numeric_cols] = df[numeric_cols].fillna(df[numeric_cols].median())
        df = df.dropna(subset=['target'])

        self.feature_columns = numeric_cols
        self._sessions_used  = actual_sessions
        self._rows_used      = len(df)

        pos = int(df['target'].sum())
        neg = len(df) - pos
        logger.info(f'Features: {len(numeric_cols)} | Target: +1={pos}  0={neg}')
        self._cb('loading', f'{len(numeric_cols)} features · {pos} positive / {neg} negative', 20)

        return df[numeric_cols].values, df['target'].values

    def _metrics(self, name, y_train, y_test, p_train, p_test) -> dict:
        """Compute and log standard metrics for a single model."""
        m = {
            'train_accuracy': round(float(accuracy_score(y_train, p_train)), 4),
            'test_accuracy':  round(float(accuracy_score(y_test,  p_test)),  4),
            'precision':      round(float(precision_score(y_test, p_test, zero_division=0)), 4),
            'recall':         round(float(recall_score(y_test,    p_test, zero_division=0)), 4),
            'f1':             round(float(f1_score(y_test,         p_test, zero_division=0)), 4),
        }
        logger.info(
            f'{name:20s}  acc={m["test_accuracy"]:.4f}  '
            f'prec={m["precision"]:.4f}  rec={m["recall"]:.4f}  f1={m["f1"]:.4f}'
        )
        return m

    # ── Individual model trainers ───────────────────────────────────────────

    def train_xgboost(self, X_train, y_train, X_test, y_test):
        n_neg = int((y_train == 0).sum())
        n_pos = int((y_train == 1).sum())
        spw   = round(n_neg / max(n_pos, 1), 2)
        self._cb('training', 'Training XGBoost…', 30)
        logger.info(f'XGBoost  scale_pos_weight={spw}  (neg={n_neg}, pos={n_pos})')
        model = xgb.XGBClassifier(
            n_estimators=300, max_depth=6, learning_rate=0.03,
            subsample=0.8, colsample_bytree=0.8,
            min_child_weight=3, gamma=0.1,
            reg_alpha=0.1, reg_lambda=1.0,
            scale_pos_weight=spw,
            random_state=42, eval_metric='logloss',
            early_stopping_rounds=20,
        )
        model.fit(X_train, y_train, eval_set=[(X_test, y_test)], verbose=False)
        m = self._metrics('XGBoost', y_train, y_test,
                          model.predict(X_train), model.predict(X_test))
        self.models['xgboost'] = model
        self.performance_metrics['xgboost'] = m
        return model, m

    def train_lightgbm(self, X_train, y_train, X_test, y_test):
        self._cb('training', 'Training LightGBM…', 45)
        model = lgb.LGBMClassifier(
            n_estimators=300, max_depth=6, learning_rate=0.03,
            subsample=0.8, colsample_bytree=0.8,
            min_child_samples=20, reg_alpha=0.1, reg_lambda=1.0,
            class_weight='balanced', random_state=42, verbose=-1,
        )
        model.fit(X_train, y_train, eval_set=[(X_test, y_test)],
                  callbacks=[lgb.early_stopping(20, verbose=False)])
        m = self._metrics('LightGBM', y_train, y_test,
                          model.predict(X_train), model.predict(X_test))
        self.models['lightgbm'] = model
        self.performance_metrics['lightgbm'] = m
        return model, m

    def train_random_forest(self, X_train, y_train, X_test, y_test):
        self._cb('training', 'Training Random Forest…', 58)
        model = RandomForestClassifier(
            n_estimators=300, max_depth=10,
            min_samples_split=20, min_samples_leaf=10,
            max_features='sqrt', class_weight='balanced',
            random_state=42, n_jobs=-1,
        )
        model.fit(X_train, y_train)
        m = self._metrics('RandomForest', y_train, y_test,
                          model.predict(X_train), model.predict(X_test))
        self.models['random_forest'] = model
        self.performance_metrics['random_forest'] = m
        return model, m

    def train_gradient_boost(self, X_train, y_train, X_test, y_test):
        self._cb('training', 'Training Gradient Boost…', 70)
        model = GradientBoostingClassifier(
            n_estimators=200, max_depth=5, learning_rate=0.05,
            subsample=0.8, min_samples_leaf=10,
            random_state=42,
        )
        model.fit(X_train, y_train)
        m = self._metrics('GradientBoost', y_train, y_test,
                          model.predict(X_train), model.predict(X_test))
        self.models['gradient_boost'] = model
        self.performance_metrics['gradient_boost'] = m
        return model, m

    def train_logistic_regression(self, X_train, y_train, X_test, y_test):
        """Simple baseline: fast, interpretable, good direction predictor."""
        self._cb('training', 'Training Logistic Regression…', 76)
        model = LogisticRegression(
            C=0.5, max_iter=1000, class_weight='balanced',
            solver='lbfgs', random_state=42,
        )
        model.fit(X_train, y_train)
        m = self._metrics('LogisticRegression', y_train, y_test,
                          model.predict(X_train), model.predict(X_test))
        self.models['logistic_regression'] = model
        self.performance_metrics['logistic_regression'] = m
        return model, m

    def train_ensemble(self, X_train, y_train, X_test, y_test):
        """Stacked meta-model: uses probability outputs from all 5 base models."""
        self._cb('training', 'Training Ensemble meta-model…', 83)
        base = ['xgboost', 'lightgbm', 'random_forest', 'gradient_boost', 'logistic_regression']
        tr_meta = np.column_stack([self.models[b].predict_proba(X_train)[:, 1] for b in base])
        te_meta = np.column_stack([self.models[b].predict_proba(X_test)[:, 1]  for b in base])
        meta = lgb.LGBMClassifier(
            n_estimators=100, max_depth=3, learning_rate=0.05,
            random_state=42, verbose=-1,
        )
        meta.fit(tr_meta, y_train)
        m = self._metrics('Ensemble', y_train, y_test,
                          meta.predict(tr_meta), meta.predict(te_meta))
        self.models['ensemble'] = meta
        self.performance_metrics['ensemble'] = m
        return meta, m

    # ── Orchestration ──────────────────────────────────────────────────────────

    def train_all_models(self, X, y, raw_df=None):
        """Train all 6 ML models + optional LSTM on pre-loaded X, y arrays."""
        logger.info('=' * 70)
        logger.info('TRAINING ALL 5 MODELS')
        logger.info('=' * 70)

        X_scaled = self.scaler.fit_transform(X)
        split    = int(len(X) * 0.80)    # 80% train / 20% test — time-ordered
        X_tr, X_te = X_scaled[:split], X_scaled[split:]
        y_tr, y_te = y[:split],         y[split:]
        logger.info(f'Train: {len(X_tr)} candles  |  Test: {len(X_te)} candles')

        self.train_xgboost(X_tr, y_tr, X_te, y_te)
        self.train_lightgbm(X_tr, y_tr, X_te, y_te)
        self.train_random_forest(X_tr, y_tr, X_te, y_te)
        self.train_gradient_boost(X_tr, y_tr, X_te, y_te)
        self.train_logistic_regression(X_tr, y_tr, X_te, y_te)
        self.train_ensemble(X_tr, y_tr, X_te, y_te)

        # ── LSTM (Model 6) — optional, requires PyTorch ────────────────────────
        self._cb('training', 'Training LSTM (GPU)…', 87)
        try:
            from models.lstm_trainer import LSTMTradingClassifier
            lstm_trainer = LSTMTradingClassifier()
            if lstm_trainer._available and raw_df is not None and len(raw_df) > 100:
                lstm_metrics = lstm_trainer.train(raw_df)
                if lstm_metrics:
                    self.performance_metrics['lstm'] = lstm_metrics
                    logger.info(f'LSTM trained: F1={lstm_metrics.get("f1", 0):.4f}')
            elif not lstm_trainer._available:
                logger.info('LSTM skipped — PyTorch not installed')
            else:
                logger.info('LSTM skipped — insufficient raw data passed')
        except Exception as e:
            logger.warning(f'LSTM training skipped (non-fatal): {e}')

        # Comparison table
        comp = pd.DataFrame(self.performance_metrics).T
        logger.info(f'\nModel comparison:\n{comp[["test_accuracy","f1","precision","recall"]].to_string()}')

        best = max(self.performance_metrics, key=lambda k: self.performance_metrics[k]['f1'])
        logger.info(
            f'Best model by F1: {best.upper()}  '
            f'(F1={self.performance_metrics[best]["f1"]:.4f}  '
            f'acc={self.performance_metrics[best]["test_accuracy"]:.4f})'
        )
        self._cb('complete', f'Best model: {best}', 90)
        return best

    # ── Persistence ────────────────────────────────────────────────────────────

    def save_all_models(self):
        """Save all trained models to models/saved/ and register in DB."""
        os.makedirs(_SAVED_DIR, exist_ok=True)
        self._cb('saving', 'Saving models to disk…', 92)

        best_f1   = -1.0
        best_name = None

        for name in ['xgboost', 'lightgbm', 'random_forest', 'gradient_boost', 'logistic_regression', 'ensemble']:
            path = os.path.join(_SAVED_DIR, f'{name}_model.pkl')
            joblib.dump({
                'model':           self.models[name],
                'scaler':          self.scaler,
                'feature_columns': self.feature_columns,
                'metrics':         self.performance_metrics[name],
                'sessions_used':   self._sessions_used,
                'rows_used':       self._rows_used,
                'trained_at':      datetime.now().isoformat(),
            }, path)
            logger.info(f'  Saved {name} → {path}')
            if self.performance_metrics[name]['f1'] > best_f1:
                best_f1   = self.performance_metrics[name]['f1']
                best_name = name

        # Check if LSTM beat all tree models
        lstm_metrics = self.performance_metrics.get('lstm', {})
        if lstm_metrics and lstm_metrics.get('f1', 0) > best_f1:
            best_f1   = lstm_metrics['f1']
            best_name = 'lstm'
            logger.info(f'  LSTM is best model! F1={best_f1:.4f}')

        # Copy best model to fixed path so signal_engine picks it up
        best_src = os.path.join(_SAVED_DIR, f'{best_name}_model.pkl')
        best_dst = os.path.join(_SAVED_DIR, 'best_model.pkl')
        import shutil
        shutil.copy2(best_src, best_dst)
        logger.info(f'  best_model.pkl → {best_name} (F1={best_f1:.4f})')

        self._register_in_db(best_name)
        self._cb('saving', f'All models saved. Best: {best_name}', 98)
        return best_name

    def _register_in_db(self, best_name: str):
        """Insert training run into model_versioning_log (one row per model)."""
        ver_prefix = datetime.now().strftime('%Y%m%d_%H%M')
        for name, m in self.performance_metrics.items():
            ver = f'{name.upper()}_{ver_prefix}'
            try:
                self.db.execute_update("""
                    INSERT INTO model_versioning_log
                        (version_name, training_end_date, feature_set_hash,
                         model_parameters_json, performance_score, is_active)
                    VALUES (%s, CURRENT_DATE, %s, %s::jsonb, %s, %s)
                    ON CONFLICT (version_name) DO UPDATE SET
                        performance_score = EXCLUDED.performance_score,
                        is_active         = EXCLUDED.is_active,
                        updated_at        = NOW()
                """, (
                    ver,
                    str(len(self.feature_columns)),      # hash placeholder
                    __import__('json').dumps(m),
                    round(m['test_accuracy'] * 100, 2),
                    (name == best_name),
                ))
            except Exception as e:
                logger.warning(f'DB register {name}: {e}')
        logger.info('Models registered in model_versioning_log')


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--sessions', type=int, default=MAX_SESSIONS)
    args = ap.parse_args()

    trainer = MultiModelTrainer()
    raw_df  = trainer.db.read_sql(
        "SELECT * FROM master_trading_feature_table ORDER BY candle_time"
    )
    X, y = trainer.load_and_prepare_data(sessions=args.sessions)
    trainer.train_all_models(X, y, raw_df=raw_df)
    trainer.save_all_models()
    logger.info('ALL MODELS TRAINED AND SAVED')


if __name__ == '__main__':
    main()