"""
Model Predictor
===============
Loads best_model.pkl and exposes predict / info for the signal engine.

MVC Role: ML domain service.
"""

import os
import json
from typing import Dict, Any, Optional
import threading
from loguru import logger

SAVED_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "models_saved")


class ModelPredictor:

    def __init__(self):
        self._lock   = threading.Lock()
        self._model  = None
        self._scaler = None
        self._meta: Dict = {}
        self._load()

    def _load(self) -> None:
        try:
            import joblib  # pylint: disable=import-outside-toplevel
            model_path  = os.path.join(SAVED_DIR, "best_model.pkl")
            scaler_path = os.path.join(SAVED_DIR, "scaler.pkl")
            meta_path   = os.path.join(SAVED_DIR, "model_meta.json")
            if os.path.exists(model_path):
                with self._lock:
                    self._model = joblib.load(model_path)
                logger.info("ModelPredictor: model loaded")
            if os.path.exists(scaler_path):
                with self._lock:
                    self._scaler = joblib.load(scaler_path)
            if os.path.exists(meta_path):
                with open(meta_path, encoding="utf-8") as f:
                    self._meta = json.load(f)
        except Exception as exc:
            logger.warning(f"ModelPredictor._load: {exc}")

    def reload(self) -> None:
        self._load()

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    def info(self) -> Dict[str, Any]:
        return {
            "loaded":    self.is_loaded,
            "version":   self._meta.get("version", "none"),
            "accuracy":  self._meta.get("accuracy"),
            "model_type": self._meta.get("model_type"),
            "trained_at": self._meta.get("trained_at"),
        }

    def predict(self, features: Dict[str, float]) -> Optional[Dict[str, Any]]:
        """Return {signal, confidence, model_version} or None."""
        if not self.is_loaded:
            return None
        try:
            import numpy as np  # pylint: disable=import-outside-toplevel
            cols = getattr(self._model, "feature_names_in_",
                           self._meta.get("features", []))
            if not cols:
                return None
            X = np.array([[features.get(c, 0.0) for c in cols]])
            if self._scaler:
                X = self._scaler.transform(X)
            proba = self._model.predict_proba(X)[0]
            cls   = int(self._model.predict(X)[0])
            conf  = round(float(proba[cls]) * 100, 1)
            signal = "BUY" if cls == 1 else "HOLD"
            return {"signal": signal, "confidence": conf,
                    "model_version": self._meta.get("version", "?")}
        except Exception as exc:
            logger.debug(f"ModelPredictor.predict: {exc}")
            return None


model_predictor = ModelPredictor()
