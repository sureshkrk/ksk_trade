"""
Signal Engine
=============
Generates BUY / SELL / HOLD signals from OHLCV candles.

Two-tier architecture (same as original):
  Tier 1 – Rule-Based (EMA crossover, RSI, VWAP, RoC) — always available
  Tier 2 – ML Model  (sklearn-compatible, predict_proba) — when model exists

Ensemble: both tiers agree → ENSEMBLE (highest confidence).
ML disagrees → RULE_BASED with -10 confidence penalty.
No model on disk → RULE_BASED only.

MVC Role: Domain logic (used by Graph nodes and Trading controller).
"""

import os
import json
import threading
from collections import deque
from datetime import datetime, date, time as dt_time
from typing import Dict, Any, Optional, List
from loguru import logger

try:
    from app.services.database_service import db as _db
except Exception:
    _db = None

try:
    import joblib
    _JOBLIB = True
except ImportError:
    _JOBLIB = False

_SAVED_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "models_saved")

SL_MULT    = 1.5
TG_MULT    = 2.5
TRAIL_MULT = 1.2


# ── Technical indicator helpers ───────────────────────────────────────────────

def _ema(prices: list, period: int) -> Optional[float]:
    if len(prices) < period:
        return None
    k = 2.0 / (period + 1)
    e = prices[0]
    for p in prices[1:]:
        e = p * k + e * (1 - k)
    return round(e, 2)


def _rsi(prices: list, period: int = 14) -> float:
    if len(prices) < period + 1:
        return 50.0
    diffs  = [prices[i] - prices[i - 1] for i in range(1, len(prices))]
    recent = diffs[-period:]
    gains  = sum(d for d in recent if d > 0)
    losses = sum(-d for d in recent if d < 0)
    avg_g  = gains / period
    avg_l  = losses / period
    if avg_l < 1e-8:
        return 100.0
    return round(100 - 100 / (1 + avg_g / avg_l), 2)


def _atr(candles: list, period: int = 14) -> float:
    if len(candles) < 2:
        return 0.0
    trs = []
    for i in range(1, len(candles)):
        h  = candles[i].get("h") or candles[i].get("high", 0)
        l_ = candles[i].get("l") or candles[i].get("low", 0)
        pc = candles[i - 1].get("c") or candles[i - 1].get("close", 0)
        trs.append(max(h - l_, abs(h - pc), abs(l_ - pc)))
    recent = trs[-period:]
    return round(sum(recent) / len(recent), 2) if recent else 0.0


def _vwap(candles: list) -> Optional[float]:
    today  = date.today().isoformat()
    today_c = [c for c in candles if str(c.get("t") or c.get("candle_time", "")).startswith(today)]
    if not today_c:
        return None
    pv = tv = 0.0
    for c in today_c:
        vol = c.get("v") or c.get("volume", 1) or 1
        h   = c.get("h") or c.get("high", 0)
        l_  = c.get("l") or c.get("low", 0)
        cl  = c.get("c") or c.get("close", 0)
        tp  = (h + l_ + cl) / 3.0
        pv += tp * vol
        tv += vol
    return round(pv / tv, 2) if tv else None


# ── Rule-based engine ─────────────────────────────────────────────────────────

class _RuleEngine:

    def generate(self, candles: list, price: float) -> Dict[str, Any]:
        closes = [c.get("c") or c.get("close", 0) for c in candles]
        if len(closes) < 22:
            return {"signal": "HOLD", "confidence": 0, "tier": "RULE_BASED",
                    "reasons": ["insufficient data"]}

        ema9  = _ema(closes[-30:], 9)
        ema21 = _ema(closes[-30:], 21)
        rsi   = _rsi(closes[-20:])
        vwap  = _vwap(candles)
        atr   = _atr(candles[-15:])

        # RoC
        roc5 = (closes[-1] - closes[-6]) / closes[-6] * 100 if len(closes) >= 6 else 0

        signal, confidence, reasons = "HOLD", 0, []

        if ema9 and ema21 and ema9 > ema21:
            signal, confidence = "BUY", 30
            reasons.append(f"EMA9({ema9:.0f}) > EMA21({ema21:.0f})")
        elif ema9 and ema21 and ema9 < ema21:
            signal, confidence = "SELL", 30
            reasons.append(f"EMA9({ema9:.0f}) < EMA21({ema21:.0f})")

        if signal == "BUY":
            if rsi > 55:
                confidence += 15
                reasons.append(f"RSI={rsi:.1f}")
            elif rsi > 70:
                confidence -= 10
                reasons.append(f"RSI overbought={rsi:.1f}")
            if vwap and price > vwap:
                confidence += 10
                reasons.append(f"Price > VWAP({vwap:.0f})")
            if roc5 > 0.3:
                confidence += 10
                reasons.append(f"RoC5={roc5:.2f}%")
        elif signal == "SELL":
            if rsi < 45:
                confidence += 15
                reasons.append(f"RSI={rsi:.1f}")
            elif rsi < 30:
                confidence -= 10
                reasons.append(f"RSI oversold={rsi:.1f}")
            if vwap and price < vwap:
                confidence += 10
                reasons.append(f"Price < VWAP({vwap:.0f})")
            if roc5 < -0.3:
                confidence += 10
                reasons.append(f"RoC5={roc5:.2f}%")

        confidence = max(0, min(confidence, 90))

        sl  = round(price - atr * SL_MULT, 2) if signal == "BUY"  else round(price + atr * SL_MULT, 2)
        tgt = round(price + atr * TG_MULT, 2) if signal == "BUY"  else round(price - atr * TG_MULT, 2)

        return {
            "signal": signal, "confidence": confidence, "tier": "RULE_BASED",
            "ema9": ema9, "ema21": ema21, "rsi": rsi, "vwap": vwap, "atr": atr,
            "stop_loss": sl, "target": tgt, "reasons": reasons,
        }


# ── ML engine ─────────────────────────────────────────────────────────────────

class _MLEngine:

    def __init__(self):
        self._lock  = threading.Lock()
        self._model = None
        self._scaler = None
        self._version = "none"
        self._loaded = False
        self._load()

    def _load(self) -> None:
        if not _JOBLIB:
            return
        for fname, attr in [("best_model.pkl", "_model"), ("scaler.pkl", "_scaler")]:
            path = os.path.join(_SAVED_DIR, fname)
            if os.path.exists(path):
                try:
                    with self._lock:
                        setattr(self, attr, joblib.load(path))
                    self._loaded = (attr == "_model")
                    logger.info(f"ML Engine: loaded {fname}")
                except Exception as exc:
                    logger.warning(f"ML Engine: failed to load {fname}: {exc}")

        meta_path = os.path.join(_SAVED_DIR, "model_meta.json")
        if os.path.exists(meta_path):
            try:
                meta = json.loads(open(meta_path, encoding="utf-8").read())
                self._version = meta.get("version", "unknown")
            except Exception:
                pass

    @property
    def is_loaded(self) -> bool:
        return self._loaded and self._model is not None

    def predict(self, features: dict) -> Dict[str, Any]:
        if not self.is_loaded:
            return {}
        try:
            import numpy as np  # pylint: disable=import-outside-toplevel
            cols = getattr(self._model, "feature_names_in_", None)
            if cols is None:
                return {}
            X = np.array([[features.get(c, 0) for c in cols]])
            if self._scaler:
                X = self._scaler.transform(X)
            proba = self._model.predict_proba(X)[0]
            cls   = int(self._model.predict(X)[0])
            conf  = round(float(proba[cls]) * 100, 1)
            signal = "BUY" if cls == 1 else "SELL" if cls == -1 else "HOLD"
            return {"signal": signal, "confidence": conf,
                    "tier": "ML", "model_version": self._version}
        except Exception as exc:
            logger.debug(f"_MLEngine.predict: {exc}")
            return {}


# ── Multi-signal (ensemble) ───────────────────────────────────────────────────

class _MultiSignalEngine:

    def __init__(self):
        self._rule = _RuleEngine()
        self._ml   = _MLEngine()
        self._last: Dict = {}
        self._lock  = threading.Lock()

    def generate(self, candles: list, price: float) -> Dict[str, Any]:
        rule_sig = self._rule.generate(candles, price)

        if not self._ml.is_loaded:
            with self._lock:
                self._last = rule_sig
            return rule_sig

        # Build a minimal feature dict from latest candle
        closes = [c.get("c") or c.get("close", 0) for c in candles]
        feat = {
            "ema9":  _ema(closes[-30:], 9)  or 0,
            "ema21": _ema(closes[-30:], 21) or 0,
            "rsi_14": _rsi(closes[-20:]),
            "atr_14": _atr(candles[-15:]),
            "vwap":   _vwap(candles) or price,
            "close":  price,
        }
        ml_sig = self._ml.predict(feat)

        if not ml_sig:
            with self._lock:
                self._last = rule_sig
            return rule_sig

        if ml_sig.get("signal") == rule_sig.get("signal"):
            confidence = min(90, int((rule_sig["confidence"] + ml_sig["confidence"]) / 2) + 10)
            result = {**rule_sig, **ml_sig, "confidence": confidence, "tier": "ENSEMBLE"}
        else:
            result = {**rule_sig, "confidence": max(0, rule_sig["confidence"] - 10)}

        with self._lock:
            self._last = result
        return result

    def reload_model(self) -> None:
        self._ml._load()  # pylint: disable=protected-access


class _SignalEngine:
    """Singleton wrapper that exposes the last generated signal."""

    def __init__(self):
        self._last: Dict = {}
        self._lock = threading.Lock()

    def get_last(self) -> Dict:
        with self._lock:
            return dict(self._last)

    def set_last(self, sig: dict) -> None:
        with self._lock:
            self._last = sig


# Module-level singletons
signal_engine      = _SignalEngine()
multi_signal_engine = _MultiSignalEngine()
