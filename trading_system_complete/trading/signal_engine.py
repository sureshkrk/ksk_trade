"""
Signal Engine
==============
Generates BUY / SELL / HOLD signals from 1-minute OHLCV candles.

Two-tier architecture:
  Tier 1 – Rule-Based (always available)
      EMA9/21 crossover · RSI · VWAP position · Rate-of-Change
  Tier 2 – ML Model (when models/saved/best_model.pkl is present)
      Any sklearn-compatible classifier that exposes predict_proba()

Ensemble logic:
  • Both tiers agree          → ENSEMBLE  (highest confidence, up to 90)
  • ML available but disagrees→ RULE_BASED with penalty (-10 confidence)
  • No model on disk          → RULE_BASED only

Usage:
    from trading.signal_engine import signal_engine
    sig = signal_engine.generate(candles, current_price)
    # sig = {"signal": "BUY", "confidence": 72, "tier": "ENSEMBLE", ...}
"""

import os
import json
import threading
from collections import deque
from datetime import datetime, date
from loguru import logger

try:
    import joblib
    _JOBLIB = True
except ImportError:
    _JOBLIB = False

# Path where trained models are saved
_SAVED_DIR = os.path.join(os.path.dirname(__file__), "..", "models", "saved")

# SL / Target / Trailing-SL multipliers (× ATR) — must match paper_trading_engine values
SL_MULT    = 1.5   # stop-loss distance
TG_MULT    = 2.5   # take-profit distance  (R:R ≈ 1.67)
TRAIL_MULT = 1.2   # trailing-SL distance from peak price (tighter than initial SL)


# ─────────────────────────────────────────────────────────────────────────────
# Technical indicator helpers (no external dependencies)
# ─────────────────────────────────────────────────────────────────────────────

def _ema(prices: list, period: int) -> float | None:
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
    diffs   = [prices[i] - prices[i - 1] for i in range(1, len(prices))]
    recent  = diffs[-period:]
    gains   = sum(d for d in recent if d > 0)
    losses  = sum(-d for d in recent if d < 0)
    avg_g   = gains  / period
    avg_l   = losses / period
    if avg_l < 1e-8:
        return 100.0
    rs = avg_g / avg_l
    return round(100 - 100 / (1 + rs), 2)


def _atr(candles: list, period: int = 14) -> float:
    """Average True Range from serialised candle dicts (keys h,l,c)."""
    if len(candles) < 2:
        return 0.0
    trs = []
    for i in range(1, len(candles)):
        h  = candles[i]["h"]
        l  = candles[i]["l"]
        pc = candles[i - 1]["c"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    recent = trs[-period:]
    return round(sum(recent) / len(recent), 2) if recent else 0.0


def _vwap(candles: list) -> float | None:
    """Intraday VWAP using only today's candles."""
    today   = date.today().isoformat()
    today_c = [c for c in candles if c.get("t", "").startswith(today)]
    if not today_c:
        return None
    pv = tv = 0.0
    for c in today_c:
        vol = c.get("v", 1) or 1
        tp  = (c["h"] + c["l"] + c["c"]) / 3.0
        pv += tp * vol
        tv += vol
    return round(pv / tv, 2) if tv else None


# ─────────────────────────────────────────────────────────────────────────────
# Signal Engine
# ─────────────────────────────────────────────────────────────────────────────

class _SignalEngine:
    def __init__(self):
        self._lock     = threading.Lock()
        self._model    = None
        self._scaler   = None
        self._feat_num = 0          # expected feature count for the model
        self._mv       = "RULE_BASED"
        self._last_sig: dict | None = None
        self._history  = deque(maxlen=300)
        self._load_model()

    # ── Model management ─────────────────────────────────────────────────────

    def _load_model(self):
        if not _JOBLIB:
            logger.warning("SignalEngine: joblib not available — rule-based only")
            return
        try:
            mp = os.path.join(_SAVED_DIR, "best_model.pkl")
            sp = os.path.join(_SAVED_DIR, "scaler.pkl")
            if os.path.exists(mp) and os.path.exists(sp):
                model  = joblib.load(mp)
                scaler = joblib.load(sp)
                # Determine expected feature count
                if hasattr(scaler, "n_features_in_"):
                    n = scaler.n_features_in_
                elif hasattr(scaler, "scale_"):
                    n = len(scaler.scale_)
                else:
                    n = 12  # fallback
                mv_f = os.path.join(_SAVED_DIR, "model_version.txt")
                mv   = open(mv_f).read().strip() if os.path.exists(mv_f) else "ML_v1"
                with self._lock:
                    self._model    = model
                    self._scaler   = scaler
                    self._feat_num = n
                    self._mv       = mv
                logger.info(f"SignalEngine: ML model loaded ({mv}, {n} features)")
            else:
                logger.info("SignalEngine: no saved model — rule-based mode")
        except Exception as e:
            logger.warning(f"SignalEngine: model load error — {e}")

    def reload_model(self):
        """Hot-reload after training. Thread-safe."""
        with self._lock:
            self._model  = None
            self._scaler = None
        self._load_model()

    # ── Public ───────────────────────────────────────────────────────────────

    def generate(self, candles: list, current_price: float) -> dict:
        """
        Generate a trading signal from the latest candle buffer.

        Parameters
        ----------
        candles       : list of dicts with keys t, o, h, l, c, v (1-min candles)
        current_price : latest tick price

        Returns
        -------
        dict with keys: signal, confidence, tier, model_ver,
                        ema9, ema21, rsi, atr, vwap, price, reasons, timestamp
        """
        if not candles or current_price <= 0:
            return self._hold("No candle data available")

        closes = [c["c"] for c in candles]
        ema9   = _ema(closes, 9)
        ema21  = _ema(closes, 21)
        rsi    = _rsi(closes, 14)
        atr    = _atr(candles, 14)
        vwap   = _vwap(candles)

        # ── Tier 1: rule-based ────────────────────────────────────────────
        bull = bear = 0
        reasons: list[str] = []

        if ema9 is not None and ema21 is not None:
            if ema9 > ema21:
                bull += 2
                reasons.append(f"EMA9 {ema9} > EMA21 {ema21} (bull momentum)")
            else:
                bear += 2
                reasons.append(f"EMA9 {ema9} < EMA21 {ema21} (bear momentum)")

        if rsi < 38:
            bull += 1
            reasons.append(f"RSI {rsi} — oversold zone (potential bounce)")
        elif rsi > 62:
            bear += 1
            reasons.append(f"RSI {rsi} — overbought zone (potential fade)")
        elif 44 <= rsi <= 56:
            bull += 1
            reasons.append(f"RSI {rsi} — neutral-bullish range")

        if vwap:
            if current_price > vwap * 1.0008:
                bull += 1
                reasons.append(f"Price {current_price} above VWAP {vwap}")
            elif current_price < vwap * 0.9992:
                bear += 1
                reasons.append(f"Price {current_price} below VWAP {vwap}")

        if len(closes) >= 5:
            roc5 = (closes[-1] - closes[-5]) / closes[-5] * 100
            if roc5 > 0.18:
                bull += 1
                reasons.append(f"5-candle ROC +{roc5:.2f}% (upward push)")
            elif roc5 < -0.18:
                bear += 1
                reasons.append(f"5-candle ROC {roc5:.2f}% (downward push)")

        # Higher-highs / lower-lows check (last 4 candles)
        if len(candles) >= 4:
            highs = [c["h"] for c in candles[-4:]]
            lows  = [c["l"] for c in candles[-4:]]
            if highs[-1] > highs[-2] > highs[-3]:
                bull += 1
                reasons.append("Higher highs forming (bullish structure)")
            elif lows[-1] < lows[-2] < lows[-3]:
                bear += 1
                reasons.append("Lower lows forming (bearish structure)")

        rule_sig  = "HOLD"
        rule_conf = 50
        if bull >= 3 and bull > bear + 1:
            rule_sig  = "BUY"
            rule_conf = min(50 + bull * 5, 74)
        elif bear >= 3 and bear > bull + 1:
            rule_sig  = "SELL"
            rule_conf = min(50 + bear * 5, 74)

        # ── Tier 2: ML model ─────────────────────────────────────────────
        with self._lock:
            model  = self._model
            scaler = self._scaler
            n_feat = self._feat_num
            mv     = self._mv

        ml_sig  = None
        ml_prob = 0.5
        if model and scaler and len(closes) >= 21:
            try:
                feat = self._features(candles, current_price, ema9, ema21,
                                      rsi, atr, vwap, n_feat)
                if feat is not None:
                    fs   = scaler.transform([feat])
                    prob = model.predict_proba(fs)[0]
                    ml_prob = float(prob[1]) if len(prob) > 1 else float(prob[0])
                    if ml_prob >= 0.55:
                        ml_sig = "BUY"
                    elif ml_prob <= 0.45:
                        ml_sig = "SELL"
                    else:
                        ml_sig = "HOLD"
            except Exception as e:
                logger.debug(f"ML predict error: {e}")

        # ── Ensemble decision ─────────────────────────────────────────────
        final_sig  = rule_sig
        final_conf = rule_conf
        tier       = "RULE_BASED"

        if ml_sig and ml_sig not in ("HOLD",):
            if ml_sig == rule_sig and rule_sig != "HOLD":
                boost      = int(abs(ml_prob - 0.5) * 100)
                final_conf = min(rule_conf + boost, 90)
                tier       = "ENSEMBLE"
                reasons.append(f"ML confirms {ml_sig} ({ml_prob:.0%})")
            else:
                # ML disagrees — stay with rules at lower confidence
                final_conf = max(rule_conf - 10, 40)
                tier       = "RULE_BASED"
                reasons.append(f"ML says {ml_sig or 'HOLD'} ({ml_prob:.0%}) — keeping rules")
        elif ml_sig == "HOLD" and model:
            reasons.append(f"ML neutral ({ml_prob:.0%})")

        sig = {
            "signal":     final_sig,
            "confidence": final_conf,
            "tier":       tier,
            "model_ver":  mv,
            "ema9":       ema9,
            "ema21":      ema21,
            "rsi":        round(rsi, 1),
            "atr":        atr,
            "vwap":       vwap,
            "bull_score": bull,
            "bear_score": bear,
            "price":      round(current_price, 2),
            "reasons":    reasons,
            "timestamp":  datetime.now().isoformat(),
        }
        # ── Embed SL / Target / Trailing-SL in every action signal ───────────
        if final_sig in ("BUY", "SELL") and atr and atr > 0:
            if final_sig == "BUY":
                sig["sl"]          = round(current_price - atr * SL_MULT,    2)
                sig["target"]      = round(current_price + atr * TG_MULT,    2)
                sig["trailing_sl"] = round(current_price - atr * TRAIL_MULT, 2)
            else:
                sig["sl"]          = round(current_price + atr * SL_MULT,    2)
                sig["target"]      = round(current_price - atr * TG_MULT,    2)
                sig["trailing_sl"] = round(current_price + atr * TRAIL_MULT, 2)
            sig["rr_ratio"] = round(TG_MULT / SL_MULT, 2)   # always 1.67
        else:
            sig["sl"] = sig["target"] = sig["trailing_sl"] = None
            sig["rr_ratio"] = None
        self._history.append(sig)
        with self._lock:
            self._last_sig = sig
        return sig

    def get_last(self) -> dict | None:
        with self._lock:
            return dict(self._last_sig) if self._last_sig else None

    def get_history(self, n: int = 30) -> list:
        with self._lock:
            return list(self._history)[-n:]

    def model_info(self) -> dict:
        with self._lock:
            has = self._model is not None
        return {"model_loaded": has, "version": self._mv}

    # ── Private ───────────────────────────────────────────────────────────

    def _features(self, candles, price, ema9, ema21, rsi, atr, vwap, n_feat) -> list | None:
        """
        Build a fixed-width feature vector.
        If the model expects more features than we generate,
        we pad with zeros (safe for tree-based models and scaled linear models).
        """
        try:
            closes = [c["c"] for c in candles]
            ema5   = _ema(closes, 5)  or price
            ema50  = _ema(closes, 50) or price

            vwap_v = vwap or price
            base = [
                price,
                ema9   or price,
                ema21  or price,
                ema5,
                ema50,
                rsi,
                atr or 0.0,
                vwap_v,
                round((price - vwap_v) / vwap_v * 100, 4),          # % vs VWAP
                round((ema9 or price) - (ema21 or price), 2),        # EMA spread
                round((closes[-1] - closes[-5]) / closes[-5] * 100, 4) if len(closes) >= 5  else 0.0,
                round((closes[-1] - closes[-10]) / closes[-10] * 100, 4) if len(closes) >= 10 else 0.0,
                round((closes[-1] - closes[-20]) / closes[-20] * 100, 4) if len(closes) >= 20 else 0.0,
                atr / price * 100 if price else 0.0,                 # ATR %
                max([c["h"] for c in candles[-5:]]) if len(candles) >= 5 else price,  # 5-bar high
                min([c["l"] for c in candles[-5:]]) if len(candles) >= 5 else price,  # 5-bar low
            ]
            # Pad or truncate to match n_feat
            if len(base) < n_feat:
                base.extend([0.0] * (n_feat - len(base)))
            return base[:n_feat]
        except Exception:
            return None

    @staticmethod
    def _hold(reason: str = "") -> dict:
        return {
            "signal": "HOLD", "confidence": 50, "tier": "RULE_BASED",
            "model_ver": "NONE", "reasons": [reason] if reason else [],
            "ema9": None, "ema21": None, "rsi": None, "atr": None, "vwap": None,
            "bull_score": 0, "bear_score": 0,
            "sl": None, "target": None, "trailing_sl": None, "rr_ratio": None,
            "price": 0, "timestamp": datetime.now().isoformat(),
        }


signal_engine = _SignalEngine()
