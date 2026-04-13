"""
Model Trainer
=============
Trains RF / XGBoost / LightGBM on master_trading_feature_table data.
Saves best model + scaler + metadata to models_saved/.

MVC Role: ML domain service.
"""

import os
import json
from datetime import datetime
from typing import Dict, Any

import pandas as pd
import numpy as np
from loguru import logger

from app.services.database_service import db

SAVED_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "models_saved")
os.makedirs(SAVED_DIR, exist_ok=True)


class ModelTrainer:

    def __init__(self):
        self.db = db

    def load_training_data(self, days_back: int = 30) -> pd.DataFrame:
        logger.info(f"Loading training data: last {days_back} days")
        query = f"""
            SELECT * FROM master_trading_feature_table
            WHERE candle_time >= CURRENT_DATE - INTERVAL '{days_back} days'
              AND candle_time < CURRENT_DATE
            ORDER BY candle_time ASC
        """
        df = self.db.read_sql(query)
        if df.empty:
            logger.error("No training data found")
        else:
            logger.info(f"Loaded {len(df)} rows, {len(df.columns)} columns")
        return df

    def _prepare(self, df: pd.DataFrame):
        """Prepare features X and binary target y."""
        if df.empty:
            return None, None, None

        # Target: was the next 15-min return positive?
        df = df.copy().sort_values("candle_time")
        df["_future_close"] = df["close_price"].shift(-5)   # 5 × 3min = 15 min
        df["_return"]       = (df["_future_close"] - df["close_price"]) / df["close_price"]
        df["_target"]       = (df["_return"] > 0.005).astype(int)   # +0.5% threshold
        df = df.dropna(subset=["_target", "_future_close"])

        # Numeric feature columns only
        exclude = {"candle_time", "trade_date", "_future_close", "_return", "_target",
                   "signal_direction", "trade_outcome", "model_prediction"}
        feature_cols = [
            c for c in df.columns
            if c not in exclude and pd.api.types.is_numeric_dtype(df[c])
        ]
        X = df[feature_cols].fillna(0).astype(float).values
        y = df["_target"].values
        return X, y, feature_cols

    def train(self, days_back: int = 30) -> Dict[str, Any]:
        """Train ensemble and save the best model. Returns a result dict."""
        df = self.load_training_data(days_back)
        X, y, feature_cols = self._prepare(df)

        if X is None or len(X) < 200:
            row_count = 0 if X is None else len(X)
            return {"status": "error", "message": f"Not enough data: {row_count} rows (need ≥ 200)"}

        from sklearn.model_selection import TimeSeriesSplit     # pylint: disable=import-outside-toplevel
        from sklearn.preprocessing import StandardScaler        # pylint: disable=import-outside-toplevel
        from sklearn.ensemble import RandomForestClassifier     # pylint: disable=import-outside-toplevel
        import xgboost as xgb                                   # pylint: disable=import-outside-toplevel
        import lightgbm as lgb                                  # pylint: disable=import-outside-toplevel
        import joblib                                           # pylint: disable=import-outside-toplevel

        scaler = StandardScaler()
        X_s    = scaler.fit_transform(X)

        tscv   = TimeSeriesSplit(n_splits=5)
        models = {
            "rf":  RandomForestClassifier(n_estimators=200, max_depth=8, random_state=42, n_jobs=-1),
            "xgb": xgb.XGBClassifier(n_estimators=300, max_depth=6, learning_rate=0.05,
                                      eval_metric="logloss", random_state=42),
            "lgb": lgb.LGBMClassifier(n_estimators=300, max_depth=6, learning_rate=0.05,
                                       random_state=42, verbose=-1),
        }

        best_model, best_acc, best_name = None, 0.0, ""
        results = {}
        for name, m in models.items():
            accs = []
            for train_idx, val_idx in tscv.split(X_s):
                m.fit(X_s[train_idx], y[train_idx])
                acc = float(np.mean(m.predict(X_s[val_idx]) == y[val_idx]))
                accs.append(acc)
            mean_acc = float(np.mean(accs))
            results[name] = round(mean_acc, 4)
            if mean_acc > best_acc:
                best_acc, best_name, best_model = mean_acc, name, m

        if best_model is None:
            return {"status": "error", "message": "All models failed"}

        # Final fit on all data
        best_model.fit(X_s, y)
        if hasattr(best_model, "feature_names_in_") is False:
            try:
                best_model.feature_names_in_ = feature_cols
            except Exception:
                pass

        # Save
        version = datetime.now().strftime("v%Y%m%d_%H%M")
        joblib.dump(best_model, os.path.join(SAVED_DIR, "best_model.pkl"))
        joblib.dump(scaler,     os.path.join(SAVED_DIR, "scaler.pkl"))
        meta = {
            "version": version, "trained_at": datetime.utcnow().isoformat(),
            "model_type": best_name, "accuracy": best_acc,
            "features": list(feature_cols), "training_rows": len(X),
            "all_results": results,
        }
        with open(os.path.join(SAVED_DIR, "model_meta.json"), "w", encoding="utf-8") as f:
            json.dump(meta, f, indent=2)

        logger.info(f"Best model: {best_name}, accuracy={best_acc:.4f}, version={version}")
        return {"status": "success", "model": best_name, "accuracy": best_acc,
                "version": version, "all_results": results}


model_trainer = ModelTrainer()
