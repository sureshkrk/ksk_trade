"""
tests/unit/test_ml.py
======================
Unit tests for ModelTrainer and ModelPredictor.
"""

import threading
import pytest
import numpy as np
import pandas as pd
from datetime import datetime
from unittest.mock import MagicMock, patch


# ── Helpers ───────────────────────────────────────────────────────────────────

def _dummy_feature_df(n: int = 100) -> pd.DataFrame:
    """Minimal feature DataFrame for training tests."""
    rng = np.random.default_rng(42)
    return pd.DataFrame({
        "candle_time":    [datetime(2024, 1, 1, 9, 15)] * n,
        "close_price":    rng.uniform(22000, 22500, n),
        "ema_9":          rng.uniform(22000, 22500, n),
        "ema_20":         rng.uniform(22000, 22500, n),
        "rsi_14":         rng.uniform(30, 70, n),
        "adx_14":         rng.uniform(15, 45, n),
        "vwap":           rng.uniform(22000, 22500, n),
        "atr_14":         rng.uniform(20, 60, n),
        "volume":         rng.integers(50000, 200000, n).astype(float),
        "rolling_avg_volume": rng.uniform(80000, 150000, n),
        "signal_label":   rng.choice(["BUY", "SELL", "HOLD"], n),
    })


# ── ModelPredictor ────────────────────────────────────────────────────────────

class TestModelPredictor:
    @pytest.fixture(autouse=True)
    def _setup(self):
        from app.ml.predictor import ModelPredictor
        # Bypass _load() which tries to read disk
        self.predictor = ModelPredictor.__new__(ModelPredictor)
        self.predictor._lock   = threading.Lock()
        self.predictor._model  = None
        self.predictor._scaler = None
        self.predictor._meta   = {}

    def test_predict_no_model_returns_none(self):
        """predict() returns None when no model is loaded."""
        result = self.predictor.predict({"ema_9": 22120.0, "rsi_14": 55.0})
        assert result is None

    def test_predict_with_mock_model(self):
        self.predictor._model  = MagicMock()
        self.predictor._scaler = MagicMock()
        self.predictor._meta   = {"features": ["ema_9", "rsi_14"], "version": "v1"}

        # feature_names_in_ must be a list (not numpy array) to avoid truth-value ambiguity
        self.predictor._model.feature_names_in_ = ["ema_9", "rsi_14"]
        self.predictor._scaler.transform.return_value = np.zeros((1, 2))
        self.predictor._model.predict_proba.return_value = np.array([[0.8, 0.2]])
        self.predictor._model.predict.return_value = np.array([0])  # cls 0 → HOLD

        result = self.predictor.predict({"ema_9": 22120.0, "rsi_14": 65.0})
        assert result is not None
        assert "signal" in result
        assert result["confidence"] == pytest.approx(80.0)

    def test_info_returns_dict(self):
        info = self.predictor.info()
        assert isinstance(info, dict)
        assert "loaded" in info


# ── ModelTrainer ──────────────────────────────────────────────────────────────

class TestModelTrainer:
    @pytest.fixture(autouse=True)
    def _setup(self):
        from app.ml.trainer import ModelTrainer
        self.trainer = ModelTrainer()

    def test_prepare_returns_tuple(self):
        """_prepare() returns (X, y, feature_cols) or (None, None, None)."""
        df = _dummy_feature_df(50)
        result = self.trainer._prepare(df)
        assert isinstance(result, tuple)
        assert len(result) == 3

    def test_train_no_data_returns_error(self):
        """train() returns error dict when no data available."""
        mock_db = MagicMock()
        mock_db.read_sql.return_value = pd.DataFrame()
        self.trainer.db = mock_db  # replace instance reference, not module-level
        result = self.trainer.train(days_back=30)
        assert isinstance(result, dict)
        assert result.get("status") == "error"

    def test_train_returns_dict(self):
        """train() always returns a dict (success or error)."""
        mock_db = MagicMock()
        mock_db.read_sql.return_value = _dummy_feature_df(200)
        self.trainer.db = mock_db  # replace instance reference, not module-level
        result = self.trainer.train(days_back=30)
        assert isinstance(result, dict)
        assert "status" in result
