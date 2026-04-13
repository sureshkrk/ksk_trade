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
from datetime import datetime, date, time as dt_time
from loguru import logger

try:
    from utils.database import db as _db
except Exception:
    _db = None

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


class _LiveContextAdapter:
    """
    Lightweight context calibrator that injects real-time day context
    (news/global/regime/flow) into the signal confidence.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._cache = {}
        self._cache_ts = 0.0
        self._ttl_sec = 45.0

    def _safe_float(self, value, default=0.0) -> float:
        try:
            if value is None:
                return default
            return float(value)
        except Exception:
            return default

    def _time_slot(self) -> str:
        now = datetime.now().time()
        if dt_time(9, 15) <= now < dt_time(12, 0):
            return "morning"
        if dt_time(12, 0) <= now < dt_time(14, 0):
            return "midday"
        if dt_time(14, 0) <= now <= dt_time(15, 30):
            return "afternoon"
        return "closed"

    def _get_context_row(self) -> dict:
        import time

        if _db is None:
            return {}

        now_ts = time.monotonic()
        with self._lock:
            if self._cache and (now_ts - self._cache_ts) < self._ttl_sec:
                return dict(self._cache)

        try:
            rows = _db.execute_query(
                "SELECT * FROM master_trading_feature_table ORDER BY candle_time DESC LIMIT 1"
            )
            row = dict(rows[0]) if rows else {}
        except Exception as e:
            logger.debug(f"LiveContextAdapter._get_context_row: {e}")
            row = {}

        with self._lock:
            self._cache = dict(row)
            self._cache_ts = now_ts
        return row

    def calibrate(self, signal: str, confidence: int, reasons: list[str]) -> tuple[str, int, list[str], dict]:
        """
        Return calibrated (signal, confidence, reasons, context_meta).
        """
        slot = self._time_slot()
        if slot == "closed" or signal not in ("BUY", "SELL"):
            return signal, confidence, reasons, {"slot": slot, "ctx_used": False}

        row = self._get_context_row()
        if not row:
            return signal, confidence, reasons, {"slot": slot, "ctx_used": False}

        adj = 0

        news = self._safe_float(row.get("news_sentiment_score"), 0.0)
        global_sent = self._safe_float(row.get("global_sentiment_score"), 0.0)
        pcr = self._safe_float(row.get("pcr"), 1.0)
        vix = self._safe_float(row.get("vix_index"), 0.0)
        fii = self._safe_float(row.get("fii_net_flow"), 0.0)
        dii = self._safe_float(row.get("dii_net_flow"), 0.0)
        regime = str(row.get("volatility_regime") or row.get("market_regime") or "").upper()

        # News + global tone alignment
        if signal == "BUY":
            if news > 0.15:
                adj += 4
                reasons.append(f"Context: positive news {news:.2f}")
            elif news < -0.15:
                adj -= 5
                reasons.append(f"Context: negative news {news:.2f}")

            if global_sent > 0.15:
                adj += 3
                reasons.append(f"Context: global risk-on {global_sent:.2f}")
            elif global_sent < -0.15:
                adj -= 4
                reasons.append(f"Context: global risk-off {global_sent:.2f}")

            if pcr > 1.2:
                adj -= 3
                reasons.append(f"Context: PCR high {pcr:.2f} (bearish tilt)")
            elif pcr < 0.8:
                adj += 2
                reasons.append(f"Context: PCR low {pcr:.2f} (bullish tilt)")
        else:  # SELL
            if news < -0.15:
                adj += 4
                reasons.append(f"Context: negative news {news:.2f}")
            elif news > 0.15:
                adj -= 5
                reasons.append(f"Context: positive news {news:.2f}")

            if global_sent < -0.15:
                adj += 3
                reasons.append(f"Context: global risk-off {global_sent:.2f}")
            elif global_sent > 0.15:
                adj -= 4
                reasons.append(f"Context: global risk-on {global_sent:.2f}")

            if pcr > 1.2:
                adj += 2
                reasons.append(f"Context: PCR high {pcr:.2f} (bearish tilt)")
            elif pcr < 0.8:
                adj -= 3
                reasons.append(f"Context: PCR low {pcr:.2f} (bullish tilt)")

        # Volatility and flow adjustments
        if vix >= 22:
            adj -= 4
            reasons.append(f"Context: elevated VIX {vix:.1f}")
        elif 0 < vix <= 13:
            adj += 1

        net_inst = fii + dii
        if signal == "BUY" and net_inst > 0:
            adj += 2
        elif signal == "BUY" and net_inst < 0:
            adj -= 2
        elif signal == "SELL" and net_inst < 0:
            adj += 2
        elif signal == "SELL" and net_inst > 0:
            adj -= 2

        if "TRENDING_UP" in regime and signal == "BUY":
            adj += 2
        elif "TRENDING_DOWN" in regime and signal == "SELL":
            adj += 2
        elif "RANGING" in regime:
            adj -= 1

        calibrated = max(35, min(95, int(confidence + adj)))

        # Session-aware minimum threshold to avoid weak morning trades
        min_conf = 68 if slot == "morning" else 62
        if calibrated < min_conf:
            reasons.append(
                f"Context gate: {slot} requires >= {min_conf}, got {calibrated}"
            )
            return "HOLD", calibrated, reasons, {
                "slot": slot,
                "ctx_used": True,
                "gate_blocked": True,
                "adj": adj,
                "min_conf": min_conf,
            }

        reasons.append(f"Context adjustment: {adj:+d} ({slot})")
        return signal, calibrated, reasons, {
            "slot": slot,
            "ctx_used": True,
            "gate_blocked": False,
            "adj": adj,
            "min_conf": min_conf,
        }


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
        self._ctx       = _LiveContextAdapter()
        self._load_model()

    # ── Model management ─────────────────────────────────────────────────────

    def _load_model(self):
        if not _JOBLIB:
            logger.warning("SignalEngine: joblib not available — rule-based only")
            return
        try:
            mp = os.path.join(_SAVED_DIR, "best_model.pkl")
            if not os.path.exists(mp):
                logger.info("SignalEngine: no saved model — rule-based mode")
                return

            payload = joblib.load(mp)

            # multi_model_trainer saves a dict; old format saves the model directly
            if isinstance(payload, dict):
                model  = payload["model"]
                scaler = payload["scaler"]
            else:
                # Legacy: best_model.pkl is the raw classifier, load scaler separately
                model  = payload
                sp = os.path.join(_SAVED_DIR, "scaler.pkl")
                scaler = joblib.load(sp) if os.path.exists(sp) else None

            if scaler is None:
                logger.warning("SignalEngine: scaler not found — rule-based mode")
                return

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
        # Inject same-day context so models can react to live regime/news/global flow
        calibrated_sig, calibrated_conf, reasons, ctx_meta = self._ctx.calibrate(
            sig["signal"],
            sig["confidence"],
            sig.get("reasons", []),
        )
        sig["signal"] = calibrated_sig
        sig["confidence"] = calibrated_conf
        sig["reasons"] = reasons
        sig["context"] = ctx_meta

        # ── Embed SL / Target / Trailing-SL in every action signal ───────────
        if sig["signal"] in ("BUY", "SELL") and atr and atr > 0:
            if sig["signal"] == "BUY":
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


# ─────────────────────────────────────────────────────────────────────────────
# Options Buying Strategy Evaluator
# Evaluates the 15 new CE/PE directional buying strategies against a
# feature-row dict (from master_trading_feature_table) or candle data.
# ─────────────────────────────────────────────────────────────────────────────

class OptionsBuyingStrategyEngine:
    """
    Evaluates which (if any) of the 15 new OPTIONS_BUYING strategies are
    triggered for the current market snapshot.

    Parameters
    ----------
    features : dict
        A dict mapping column names → values from master_trading_feature_table
        for the current 3-min candle (or computed on the fly).
    candles : list[dict]
        Raw OHLCV candle list (for indicator re-computation if needed).
    current_price : float

    Returns
    -------
    list[dict]
        Each triggered strategy as:
        {"strategy_id": int, "strategy_name": str,
         "signal": "CE_BUY" | "PE_BUY", "confidence": int,
         "reason": str, "strike_hint": str}
    """

    # Proximity tolerance for VWAP retest (in absolute points)
    VWAP_PROXIMITY = 15.0

    def evaluate(self, features: dict, candles: list, current_price: float) -> list:
        if not candles or current_price <= 0:
            return []

        closes = [c["c"] for c in candles]
        highs  = [c["h"] for c in candles]
        lows   = [c["l"] for c in candles]

        # Indicator helpers
        ema9   = _ema(closes, 9)  or current_price
        ema21  = _ema(closes, 21) or current_price
        rsi    = _rsi(closes)
        atr    = _atr(candles)
        vwap_v = _vwap(candles) or current_price

        # Feature aliases (fall back to computed values if not in dict)
        f = features or {}
        def fv(key, default=0.0):
            v = f.get(key)
            return float(v) if v is not None else default

        supertrend    = fv('supertrend_value', current_price)
        pcr           = fv('put_call_volume_ratio', 1.0)
        iv_rank       = fv('iv_rank', 50.0)
        gap_pct       = fv('gap_percentage', 0.0)
        gap_type      = str(f.get('gap_type', '') or '')
        gap_filled    = bool(f.get('gap_filled', False))
        macro_impact  = fv('macro_event_impact', 0.0)
        unexpected    = fv('unexpected_news_impact', 0.0)
        days_expiry   = fv('days_to_expiry', 30.0)
        is_expiry     = bool(f.get('is_expiry', False))
        is_first15    = bool(f.get('is_first_hour', False))
        resistance    = fv('nearest_resistance_level', current_price * 1.005)
        support       = fv('nearest_support_level', current_price * 0.995)
        orb_high      = fv('opening_range_high', current_price * 1.003)
        orb_low       = fv('opening_range_low', current_price * 0.997)

        macd_bull  = ema9 > ema21
        macd_bear  = ema9 < ema21
        vol_avg    = fv('volume_vs_typical_for_time', 1.0)

        triggered = []

        # ── 21: Bull Call Spread ───────────────────────────────────────────
        if macd_bull and 45 <= rsi <= 65 and ema9 > ema21:
            triggered.append({
                'strategy_id': 21, 'strategy_name': 'Bull Call Spread',
                'signal': 'CE_BUY', 'confidence': 63,
                'reason': f'EMA9({ema9:.0f})>EMA21({ema21:.0f}), RSI {rsi:.0f} in 45-65 range',
                'strike_hint': 'ATM CE buy + ATM+100 CE sell',
            })

        # ── 22: Bear Put Spread ───────────────────────────────────────────
        if macd_bear and 35 <= rsi <= 55:
            triggered.append({
                'strategy_id': 22, 'strategy_name': 'Bear Put Spread',
                'signal': 'PE_BUY', 'confidence': 62,
                'reason': f'EMA9({ema9:.0f})<EMA21({ema21:.0f}), RSI {rsi:.0f} in 35-55 range',
                'strike_hint': 'ATM PE buy + ATM-100 PE sell',
            })

        # ── 23: Long Straddle Pre-Event ───────────────────────────────────
        if iv_rank < 30 and macro_impact > 50 and days_expiry >= 3:
            triggered.append({
                'strategy_id': 23, 'strategy_name': 'Long Straddle Pre-Event',
                'signal': 'CE_BUY_AND_PE_BUY', 'confidence': 58,
                'reason': f'IV rank {iv_rank:.0f}<30, macro_impact {macro_impact:.0f}>50, expiry in {days_expiry:.0f}d',
                'strike_hint': 'ATM CE + ATM PE (both buy)',
            })

        # ── 24: Long Strangle Wide Move ───────────────────────────────────
        if iv_rank < 25 and macro_impact > 60 and days_expiry >= 2:
            triggered.append({
                'strategy_id': 24, 'strategy_name': 'Long Strangle Wide Move',
                'signal': 'CE_BUY_AND_PE_BUY', 'confidence': 55,
                'reason': f'IV rank {iv_rank:.0f}<25, macro_impact {macro_impact:.0f}>60',
                'strike_hint': 'ATM+100 CE + ATM-100 PE (both buy)',
            })

        # ── 25: Resistance Breakout CE Buy ────────────────────────────────
        if (current_price > resistance and vol_avg > 1.3
                and atr > 0 and rsi > 55 and macd_bull):
            triggered.append({
                'strategy_id': 25, 'strategy_name': 'Resistance Breakout CE Buy',
                'signal': 'CE_BUY', 'confidence': 67,
                'reason': f'Price {current_price:.0f} broke resistance {resistance:.0f}, vol {vol_avg:.1f}x, RSI {rsi:.0f}',
                'strike_hint': 'ATM or OTM+50 CE',
            })

        # ── 26: Support Breakdown PE Buy ──────────────────────────────────
        if (current_price < support and vol_avg > 1.3
                and atr > 0 and rsi < 45 and macd_bear):
            triggered.append({
                'strategy_id': 26, 'strategy_name': 'Support Breakdown PE Buy',
                'signal': 'PE_BUY', 'confidence': 66,
                'reason': f'Price {current_price:.0f} broke support {support:.0f}, vol {vol_avg:.1f}x, RSI {rsi:.0f}',
                'strike_hint': 'ATM or OTM-50 PE',
            })

        # ── 27: Gap-Up CE Buy ─────────────────────────────────────────────
        if (gap_pct > 0.4 and gap_type.upper() in ('UP', 'GAP_UP', '')
                and not gap_filled and is_first15 and macd_bull):
            triggered.append({
                'strategy_id': 27, 'strategy_name': 'Gap-Up Momentum CE Buy',
                'signal': 'CE_BUY', 'confidence': 68,
                'reason': f'Gap-up {gap_pct:.2f}%, sustained, first 15 min, bullish momentum',
                'strike_hint': 'ATM or OTM+50 CE',
            })

        # ── 28: Gap-Down PE Buy ───────────────────────────────────────────
        if (gap_pct < -0.4 and not gap_filled and is_first15 and macd_bear):
            triggered.append({
                'strategy_id': 28, 'strategy_name': 'Gap-Down Momentum PE Buy',
                'signal': 'PE_BUY', 'confidence': 67,
                'reason': f'Gap-down {gap_pct:.2f}%, sustained, first 15 min, bearish momentum',
                'strike_hint': 'ATM or OTM-50 PE',
            })

        # ── 29: Expiry Day 0DTE ───────────────────────────────────────────
        if is_expiry:
            direction = 'CE_BUY' if macd_bull else 'PE_BUY'
            conf = 72 if (macd_bull and rsi > 55) or (macd_bear and rsi < 45) else 58
            triggered.append({
                'strategy_id': 29, 'strategy_name': 'Expiry Day 0DTE Options',
                'signal': direction, 'confidence': conf,
                'reason': f'Expiry day {"bull" if direction=="CE_BUY" else "bear"} gamma — EMA diff {ema9-ema21:.0f}',
                'strike_hint': 'ATM (max 200 premium)',
            })

        # ── 30: Max Pain Reversal ─────────────────────────────────────────
        #  (max_pain not in default features — use ATM proxy; real value from OI data)
        if days_expiry <= 1 and not is_first15:
            # Without OI data: proxy — buy toward close-of-day VWAP reversion
            mp_signal  = 'CE_BUY' if current_price < vwap_v else 'PE_BUY'
            triggered.append({
                'strategy_id': 30, 'strategy_name': 'Max Pain Reversal Options',
                'signal': mp_signal, 'confidence': 58,
                'reason': f'Near expiry ({days_expiry:.0f}d), price vs VWAP reversal proxy',
                'strike_hint': 'ATM — target VWAP level',
            })

        # ── 31: PCR Extreme Reversal ──────────────────────────────────────
        if pcr > 1.5 and rsi < 40:
            triggered.append({
                'strategy_id': 31, 'strategy_name': 'PCR Extreme Reversal Options',
                'signal': 'CE_BUY', 'confidence': 62,
                'reason': f'PCR {pcr:.2f}>1.5 (extreme bearishness), RSI {rsi:.0f} oversold',
                'strike_hint': 'ATM CE — contrarian bounce',
            })
        elif pcr < 0.7 and rsi > 60:
            triggered.append({
                'strategy_id': 31, 'strategy_name': 'PCR Extreme Reversal Options',
                'signal': 'PE_BUY', 'confidence': 62,
                'reason': f'PCR {pcr:.2f}<0.7 (extreme bullishness), RSI {rsi:.0f} overbought',
                'strike_hint': 'ATM PE — contrarian fade',
            })

        # ── 32: VWAP Retest CE/PE ─────────────────────────────────────────
        near_vwap = abs(current_price - vwap_v) <= self.VWAP_PROXIMITY
        if near_vwap:
            if current_price >= vwap_v and macd_bull and rsi > 45:
                triggered.append({
                    'strategy_id': 32, 'strategy_name': 'VWAP Retest Options',
                    'signal': 'CE_BUY', 'confidence': 64,
                    'reason': f'Price {current_price:.0f} retesting VWAP {vwap_v:.0f} from above in uptrend',
                    'strike_hint': 'ATM CE on VWAP bounce',
                })
            elif current_price <= vwap_v and macd_bear and rsi < 55:
                triggered.append({
                    'strategy_id': 32, 'strategy_name': 'VWAP Retest Options',
                    'signal': 'PE_BUY', 'confidence': 63,
                    'reason': f'Price {current_price:.0f} retesting VWAP {vwap_v:.0f} from below in downtrend',
                    'strike_hint': 'ATM PE on VWAP rejection',
                })

        # ── 33: ORB Options ───────────────────────────────────────────────
        if not is_first15 and atr > 0:
            if current_price > orb_high and vol_avg > 1.2 and macd_bull:
                triggered.append({
                    'strategy_id': 33, 'strategy_name': 'Opening Range Breakout Options',
                    'signal': 'CE_BUY', 'confidence': 66,
                    'reason': f'Price {current_price:.0f} broke ORB high {orb_high:.0f}, vol {vol_avg:.1f}x',
                    'strike_hint': 'ATM CE — ORB breakout',
                })
            elif current_price < orb_low and vol_avg > 1.2 and macd_bear:
                triggered.append({
                    'strategy_id': 33, 'strategy_name': 'Opening Range Breakout Options',
                    'signal': 'PE_BUY', 'confidence': 65,
                    'reason': f'Price {current_price:.0f} broke ORB low {orb_low:.0f}, vol {vol_avg:.1f}x',
                    'strike_hint': 'ATM PE — ORB breakdown',
                })

        # ── 34: Post-Event IV Crush ───────────────────────────────────────
        if macro_impact > 60 and unexpected < 30 and not is_first15:
            direction = 'CE_BUY' if macd_bull else 'PE_BUY'
            triggered.append({
                'strategy_id': 34, 'strategy_name': 'Post-Event IV Crush Options',
                'signal': direction, 'confidence': 65,
                'reason': f'Post-event direction clear, IV declining, macro_impact {macro_impact:.0f}',
                'strike_hint': 'Slightly ITM CE or PE (deep ITM = less IV risk)',
            })

        # ── 35: Supertrend Directional CE/PE ─────────────────────────────
        supertrend_bull = current_price > supertrend and supertrend > 0
        supertrend_bear = current_price < supertrend and supertrend > 0
        if supertrend_bull and macd_bull and rsi > 50:
            triggered.append({
                'strategy_id': 35, 'strategy_name': 'Supertrend Directional Options',
                'signal': 'CE_BUY', 'confidence': 64,
                'reason': f'Supertrend bullish ({supertrend:.0f}), EMA9>EMA21, RSI {rsi:.0f}>50',
                'strike_hint': 'ATM CE — supertrend continuation',
            })
        elif supertrend_bear and macd_bear and rsi < 50:
            triggered.append({
                'strategy_id': 35, 'strategy_name': 'Supertrend Directional Options',
                'signal': 'PE_BUY', 'confidence': 63,
                'reason': f'Supertrend bearish ({supertrend:.0f}), EMA9<EMA21, RSI {rsi:.0f}<50',
                'strike_hint': 'ATM PE — supertrend breakdown',
            })

        return triggered


options_strategy_engine = OptionsBuyingStrategyEngine()


# ─────────────────────────────────────────────────────────────────────────────
# All-Models Signal Engine
# Loads every saved model PKL and generates signals from each simultaneously.
# Uses DailyModelSelector to pick today's active model.
# ─────────────────────────────────────────────────────────────────────────────

class AllModelsSignalEngine:
    """
    Multi-model signal dispatcher.

    • Loads all PKL files from models/saved/ at startup.
    • generate_all(candles, price)  → returns one signal dict per model.
    • generate(candles, price)      → signal from today's active model only
                                       (falls back to ensemble → best_model.pkl).
    • set_active(model_name)        → override today's active model (in-memory).
    • reload_all()                  → hot-reload all PKL files.
    """

    _BASE_MODELS = [
        'xgboost', 'lightgbm', 'random_forest',
        'gradient_boost', 'logistic_regression', 'ensemble',
    ]
    _OPTIONAL_MODELS = ['lstm']

    def __init__(self):
        self._lock           = threading.Lock()
        self._models: dict   = {}   # name → {model, scaler, feature_columns}
        self._active_model   = None
        self._ctx_adapter    = _LiveContextAdapter()
        self._load_all()
        self._refresh_active_from_db()

    # ── Loading ───────────────────────────────────────────────────────────────

    def _load_all(self):
        """Load all available model PKL files."""
        loaded = []
        for name in self._BASE_MODELS + self._OPTIONAL_MODELS:
            pkl = os.path.join(_SAVED_DIR, f"{name}_model.pkl")
            if not os.path.exists(pkl):
                continue
            try:
                payload = joblib.load(pkl) if _JOBLIB else None
                if payload is None:
                    continue
                if isinstance(payload, dict):
                    entry = {
                        "model":           payload.get("model"),
                        "scaler":          payload.get("scaler"),
                        "feature_columns": payload.get("feature_columns", []),
                    }
                else:
                    # Legacy raw model
                    sp = os.path.join(_SAVED_DIR, "scaler.pkl")
                    entry = {
                        "model":           payload,
                        "scaler":          joblib.load(sp) if os.path.exists(sp) and _JOBLIB else None,
                        "feature_columns": [],
                    }
                if entry["model"] and entry["scaler"]:
                    with self._lock:
                        self._models[name] = entry
                    loaded.append(name)
            except Exception as e:
                logger.warning(f"AllModelsSignalEngine: could not load {name}: {e}")

        if loaded:
            logger.info(f"AllModelsSignalEngine: loaded {len(loaded)} models → {loaded}")
        else:
            logger.info("AllModelsSignalEngine: no PKL files found — using base signal_engine")

    def reload_all(self):
        """Hot-reload all models (called after training completes)."""
        with self._lock:
            self._models.clear()
        self._load_all()
        self._refresh_active_from_db()

    def _refresh_active_from_db(self):
        """Try to read today's model selection from DailyModelSelector."""
        try:
            from models.daily_model_selector import daily_model_selector
            sel = daily_model_selector.get_current_active()
            if sel:
                model_name = sel.get("model")
                with self._lock:
                    self._active_model = model_name
                logger.info(f"AllModelsSignalEngine: active model = {model_name} "
                            f"(confidence={sel.get('confidence')})")
        except Exception as e:
            logger.debug(f"AllModelsSignalEngine._refresh_active_from_db: {e}")

    # ── Signal generation ─────────────────────────────────────────────────────

    def generate_all(self, candles: list, current_price: float) -> dict:
        """
        Generate a signal from every loaded model.
        Returns {model_name: signal_dict, ...}.
        Also includes 'rule_based' from the base signal_engine.
        """
        results = {"rule_based": signal_engine.generate(candles, current_price)}
        with self._lock:
            loaded = dict(self._models)

        closes = [c["c"] for c in candles] if candles else []
        if len(closes) < 21:
            return results

        ema9  = _ema(closes, 9)
        ema21 = _ema(closes, 21)
        rsi   = _rsi(closes)
        atr   = _atr(candles)
        vwap  = _vwap(candles)

        for name, entry in loaded.items():
            try:
                sig = self._predict_one(
                    name, entry, candles, current_price,
                    ema9, ema21, rsi, atr, vwap,
                )
                results[name] = sig
            except Exception as e:
                logger.debug(f"AllModelsSignalEngine.generate_all {name}: {e}")
        return results

    def generate(self, candles: list, current_price: float) -> dict:
        """
        Generate a signal from today's active model.
        Falls back through: active_model → loaded models → base signal_engine.
        """
        with self._lock:
            active = self._active_model
            loaded = dict(self._models)

        if not candles or current_price <= 0:
            return signal_engine.generate(candles, current_price)

        closes = [c["c"] for c in candles]
        if len(closes) < 21 or not loaded:
            return signal_engine.generate(candles, current_price)

        # Try active model first
        target = active if (active and active in loaded) else None
        if target is None and 'ensemble' in loaded:
            target = 'ensemble'

        ema9  = _ema(closes, 9)
        ema21 = _ema(closes, 21)
        rsi   = _rsi(closes)
        atr   = _atr(candles)
        vwap  = _vwap(candles)

        if target:
            try:
                return self._predict_one(
                    target, loaded[target], candles, current_price,
                    ema9, ema21, rsi, atr, vwap,
                )
            except Exception as e:
                logger.debug(f"AllModelsSignalEngine.generate {target}: {e}")

        # Final fallback
        return signal_engine.generate(candles, current_price)

    def set_active(self, model_name: str):
        """Override today's active model (in-memory, also persisted via selector)."""
        with self._lock:
            self._active_model = model_name
        logger.info(f"AllModelsSignalEngine: active model set to '{model_name}'")

    def loaded_models(self) -> list:
        with self._lock:
            return list(self._models.keys())

    def active_model(self) -> str | None:
        with self._lock:
            return self._active_model

    # ── Private ───────────────────────────────────────────────────────────────

    def _predict_one(self, name, entry, candles, price,
                     ema9, ema21, rsi, atr, vwap) -> dict:
        """Run one model and return a signal dict."""
        model  = entry["model"]
        scaler = entry["scaler"]

        if scaler and hasattr(scaler, "n_features_in_"):
            n_feat = scaler.n_features_in_
        elif scaler and hasattr(scaler, "scale_"):
            n_feat = len(scaler.scale_)
        else:
            n_feat = 16

        feat = signal_engine._features(candles, price, ema9, ema21, rsi, atr, vwap, n_feat)
        if feat is None:
            return signal_engine._hold(f"{name}: feature build failed")

        fs   = scaler.transform([feat])
        prob = model.predict_proba(fs)[0]
        ml_p = float(prob[1]) if len(prob) > 1 else float(prob[0])

        if ml_p >= 0.55:
            sig_str, conf = "BUY", min(50 + int((ml_p - 0.5) * 120), 90)
        elif ml_p <= 0.45:
            sig_str, conf = "SELL", min(50 + int((0.5 - ml_p) * 120), 90)
        else:
            sig_str, conf = "HOLD", 50

        closes = [c["c"] for c in candles]
        rule   = signal_engine.generate(candles, price)
        tier   = "ML_ONLY"
        if rule.get("signal") == sig_str and sig_str != "HOLD":
            conf  = min(conf + 8, 92)
            tier  = "ENSEMBLE"

        base = {
            "signal":     sig_str,
            "confidence": conf,
            "tier":       tier,
            "model_ver":  name,
            "ml_prob":    round(ml_p, 3),
            "ema9":       ema9, "ema21": ema21, "rsi": round(rsi, 1),
            "atr":        atr,  "vwap":  vwap,  "price": round(price, 2),
            "reasons":    [f"{name}: prob={ml_p:.0%}"],
            "timestamp":  datetime.now().isoformat(),
            "sl": None, "target": None, "trailing_sl": None, "rr_ratio": None,
        }
        calibrated_sig, calibrated_conf, reasons, ctx_meta = self._ctx_adapter.calibrate(
            base["signal"],
            base["confidence"],
            base.get("reasons", []),
        )
        base["signal"] = calibrated_sig
        base["confidence"] = calibrated_conf
        base["reasons"] = reasons
        base["context"] = ctx_meta

        if base["signal"] in ("BUY", "SELL") and atr and atr > 0:
            if base["signal"] == "BUY":
                base["sl"]          = round(price - atr * SL_MULT,    2)
                base["target"]      = round(price + atr * TG_MULT,    2)
                base["trailing_sl"] = round(price - atr * TRAIL_MULT, 2)
            else:
                base["sl"]          = round(price + atr * SL_MULT,    2)
                base["target"]      = round(price - atr * TG_MULT,    2)
                base["trailing_sl"] = round(price + atr * TRAIL_MULT, 2)
            base["rr_ratio"] = round(TG_MULT / SL_MULT, 2)
        return base


multi_signal_engine = AllModelsSignalEngine()

