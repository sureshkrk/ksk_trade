"""
Trade Outcome Analyzer — Full Automatic Pipeline
=================================================
Automatically runs after every trade closes.  No manual commands needed.

Pipeline
--------
  1. Trade closes  →  `trigger_async(trade_id, signal_ctx)` called by paper engine
  2. Fetch full trade record + 5-candle OHLCV window centred on entry
  3. Fetch S/R levels, all model predictions, indicator values at signal time
  4. Build a prompt-engineered LLM request (150+ data points per trade)
  5. Query LLM: Perplexity (real-time web) → ChatGPT → Claude → offline fallback
  6. Quality gate: score response 0–100; reject if score < 50
  7. Save TEXT + confidence_score to trade_execution_log
  8. EOD batch (3:15 PM IST): auto-analyse all remaining un-analysed trades

Columns written to trade_execution_log
  analysis                  TEXT
  analysis_generated_at     TIMESTAMP
  analysis_provider         VARCHAR(30)
  analysis_confidence_score NUMERIC(5,2)    0–100 quality score
  sr_context                JSONB           S/R + indicators snapshot
"""

import os
import re
import json
import math
import threading
from datetime import datetime, timedelta, time as dtime
from typing import Optional, List
from decimal import Decimal
from loguru import logger
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from utils.database import db


# ─────────────────────────────────────────────────────────────────────────────
# Value helpers
# ─────────────────────────────────────────────────────────────────────────────

def _safe(v):
    """Convert DB value to a plain Python scalar (None for NaN/Inf/null)."""
    if v is None:
        return None
    if isinstance(v, Decimal):
        v = float(v)
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    if isinstance(v, datetime):
        return v.isoformat()
    return v


def _fmt(v, decimals: int = 2) -> str:
    """Return a human-readable numeric string, or '—' when missing."""
    s = _safe(v)
    if s is None:
        return '—'
    try:
        return f"{float(s):.{decimals}f}"
    except (TypeError, ValueError):
        return str(s)


def _clean_ctx(d: dict) -> dict:
    """Strip None / NaN / Inf so the dict survives json.dumps → JSONB."""
    return {k: _safe(v) for k, v in d.items() if _safe(v) is not None}


def _row(rows) -> dict:
    """Convert the first result row to a plain dict."""
    if not rows:
        return {}
    r = rows[0]
    return dict(r) if hasattr(r, 'keys') else r


# ─────────────────────────────────────────────────────────────────────────────
# Context fetcher — gathers ALL data for one trade from the DB
# ─────────────────────────────────────────────────────────────────────────────

class TradeContextFetcher:

    def fetch(self, trade_id: int, signal_ctx: Optional[dict] = None) -> dict:
        """
        Returns a dict with keys: trade, candles, sr, model_signals,
        prev_day, signal_ctx.  Empty dict if trade not found.
        `signal_ctx` is an optional dict passed by the paper engine at close
        (e.g. the last SignalEngine output).
        """
        trade = self._trade(trade_id)
        if not trade:
            return {}

        trade_time = trade.get('trade_time') or datetime.utcnow()

        return {
            'trade':         trade,
            'candles':       self._candles(trade_time),
            'sr':            self._sr_context(trade_time),
            'model_signals': self._model_signals(trade_time),
            'prev_day':      self._prev_day(trade_time),
            'signal_ctx':    signal_ctx or {},
        }

    # ── individual fetchers ──────────────────────────────────────────────

    def _trade(self, trade_id: int) -> Optional[dict]:
        rows = db.execute_query(
            "SELECT * FROM trade_execution_log WHERE trade_id = %s",
            (trade_id,)
        )
        return _row(rows) or None

    def _candles(self, trade_time: datetime) -> List[dict]:
        """5 candles centred on entry (2 before, entry, 2 after)."""
        try:
            rows = db.execute_query("""
                SELECT candle_time, open_price, high_price, low_price, close_price,
                       volume, rsi_14, adx_14, atr_14, ema_5, ema_20, vwap,
                       pcr, vix_index, buy_volume, sell_volume
                FROM nifty_3m_candle
                WHERE candle_time BETWEEN %s AND %s
                ORDER BY candle_time ASC
            """, (
                trade_time - timedelta(minutes=9),
                trade_time + timedelta(minutes=9),
            ))
            return [_clean_ctx(dict(r)) for r in (rows or [])]
        except Exception as e:
            logger.debug(f"TradeContextFetcher._candles: {e}")
            return []

    def _sr_context(self, trade_time: datetime) -> dict:
        """
        Richest S/R + indicator set from master_trading_feature_table at the
        nearest candle <= trade time.  Computes pivot from prev-day OHLC when
        the table has no data.
        """
        ctx: dict = {}
        try:
            rows = db.execute_query("""
                SELECT
                    pivot_point, resistance_1, resistance_2, resistance_3,
                    support_1, support_2, support_3,
                    rsi_14, adx_14, atr_14, ema_5, ema_20, ema_50, vwap,
                    pcr, vix_index, volatility_regime, trend_strength_score,
                    gap_up_down_percent, news_sentiment_score, days_to_expiry,
                    close_price, signal_direction, signal_confidence,
                    model_prediction, model_probability, recommended_strike,
                    recommended_option_type, entry_price_expected,
                    stop_loss_expected, target_expected, risk_reward_ratio,
                    breakout_probability, mean_reversion_probability,
                    regime_confidence, time_block, minutes_since_open,
                    is_expiry, fib_618, fib_382, fib_50,
                    opening_range_high, opening_range_low
                FROM master_trading_feature_table
                WHERE candle_time <= %s AND close_price IS NOT NULL
                ORDER BY candle_time DESC LIMIT 1
            """, (trade_time,))
            if rows:
                ctx.update(_clean_ctx(dict(_row(rows))))
        except Exception as e:
            logger.debug(f"TradeContextFetcher._sr_context master: {e}")

        # Fallback: compute pivot from prev-day
        if not ctx.get('pivot_point'):
            try:
                rows = db.execute_query("""
                    SELECT high_price, low_price, close_price
                    FROM nifty_daywise_data
                    WHERE candle_date < %s::date
                    ORDER BY candle_date DESC LIMIT 1
                """, (trade_time,))
                if rows:
                    ph = float(rows[0]['high_price'])
                    pl = float(rows[0]['low_price'])
                    pc = float(rows[0]['close_price'])
                    p  = round((ph + pl + pc) / 3, 2)
                    ctx.update({
                        'pivot_point':  p,
                        'resistance_1': round(2*p - pl, 2),
                        'resistance_2': round(p + (ph - pl), 2),
                        'resistance_3': round(ph + 2*(p - pl), 2),
                        'support_1':    round(2*p - ph, 2),
                        'support_2':    round(p - (ph - pl), 2),
                        'support_3':    round(pl - 2*(ph - p), 2),
                    })
                    logger.debug("TradeContextFetcher: pivot computed from prev-day OHLC")
            except Exception as e:
                logger.debug(f"TradeContextFetcher._sr_context pivot fallback: {e}")
        return ctx

    def _model_signals(self, trade_time: datetime) -> dict:
        """Latest model prediction record just before trade time."""
        try:
            rows = db.execute_query("""
                SELECT signal_direction, signal_confidence, predicted_move_points,
                       predicted_move_percent, recommended_strike, recommended_option_type,
                       entry_price_expected, stop_loss_expected, target_expected,
                       risk_reward_expected, volatility_regime, market_regime,
                       trend_strength_score, vix_index, pcr, iv_skewness,
                       oi_momentum_ce, oi_momentum_pe, global_sentiment_score,
                       news_sentiment_score, model_version, execution_decision
                FROM live_trade_predictions_execution
                WHERE candle_time <= %s
                ORDER BY candle_time DESC LIMIT 1
            """, (trade_time,))
            if rows:
                return _clean_ctx(dict(_row(rows)))
        except Exception as e:
            logger.debug(f"TradeContextFetcher._model_signals: {e}")
        return {}

    def _prev_day(self, trade_time: datetime) -> dict:
        """Previous day OHLCV for daily context (only confirmed columns)."""
        try:
            rows = db.execute_query("""
                SELECT open_price, high_price, low_price, close_price,
                       volume, vix_index, daily_return, pre_open_gap, atr_14, rsi_14
                FROM nifty_daywise_data
                WHERE candle_date < %s::date
                ORDER BY candle_date DESC LIMIT 1
            """, (trade_time,))
            if rows:
                return _clean_ctx(dict(_row(rows)))
        except Exception as e:
            logger.debug(f"TradeContextFetcher._prev_day: {e}")
        return {}


# ─────────────────────────────────────────────────────────────────────────────
# Prompt builder — full prompt engineering
# ─────────────────────────────────────────────────────────────────────────────

class TradePromptBuilder:

    @staticmethod
    def build(ctx: dict) -> str:
        trade   = ctx.get('trade',         {})
        sr      = ctx.get('sr',            {})
        msig    = ctx.get('model_signals', {})
        candles = ctx.get('candles',       [])
        prev    = ctx.get('prev_day',      {})
        sig_ctx = ctx.get('signal_ctx',    {})

        # ── trade basics ────────────────────────────────────────
        direction   = trade.get('trade_direction',  '?')
        entry       = _fmt(trade.get('entry_price'))
        exit_price  = _fmt(trade.get('exit_price'))
        sl          = _fmt(trade.get('sl_price'))
        target      = _fmt(trade.get('target_price'))
        pnl_pts     = _safe(trade.get('pnl_points'))
        net_pnl     = _fmt(trade.get('net_pnl'), 0)
        exit_reason = trade.get('exit_reason', '?')
        model_ver   = trade.get('model_version', '?')
        strategy    = trade.get('strategy_name', '?')
        time_slot   = trade.get('time_slot', '?')
        confidence  = _fmt(trade.get('confidence_score'), 1)
        trade_time  = _safe(trade.get('trade_time'))
        option_type = trade.get('option_type', 'FUTURE')
        strike      = _fmt(trade.get('strike_price'), 0)
        brokerage   = _fmt(trade.get('brokerage_charge'), 0)
        mfe         = _fmt(trade.get('max_favourable_excursion'), 1)
        outcome_lbl = "PROFITABLE ✅" if (pnl_pts and float(pnl_pts) > 0) else "LOSS ❌"

        # ── S/R ─────────────────────────────────────────────────
        pivot  = _fmt(sr.get('pivot_point'),  0)
        r1 = _fmt(sr.get('resistance_1'), 0); r2 = _fmt(sr.get('resistance_2'), 0); r3 = _fmt(sr.get('resistance_3'), 0)
        s1 = _fmt(sr.get('support_1'),    0); s2 = _fmt(sr.get('support_2'),    0); s3 = _fmt(sr.get('support_3'),    0)
        fib618 = _fmt(sr.get('fib_618'), 0); fib382 = _fmt(sr.get('fib_382'), 0); fib50 = _fmt(sr.get('fib_50'), 0)
        orh    = _fmt(sr.get('opening_range_high'), 0); orl = _fmt(sr.get('opening_range_low'), 0)

        # ── Indicators ──────────────────────────────────────────
        rsi   = _fmt(sr.get('rsi_14'),       1); adx = _fmt(sr.get('adx_14'), 1); atr = _fmt(sr.get('atr_14'), 1)
        ema5  = _fmt(sr.get('ema_5'),        0); ema20 = _fmt(sr.get('ema_20'), 0); ema50 = _fmt(sr.get('ema_50'), 0)
        vwap  = _fmt(sr.get('vwap'),         0); pcr  = _fmt(sr.get('pcr'),   2); vix  = _fmt(sr.get('vix_index'), 1)
        regime= sr.get('volatility_regime',  '?'); trend = _fmt(sr.get('trend_strength_score'), 1)
        brk   = _fmt(sr.get('breakout_probability'), 1); mrv = _fmt(sr.get('mean_reversion_probability'), 1)
        gap   = _fmt(sr.get('gap_up_down_percent'), 2); news = _fmt(sr.get('news_sentiment_score'), 2)
        dte   = _fmt(sr.get('days_to_expiry'), 0); isexp = sr.get('is_expiry', False)
        tb    = sr.get('time_block', '?'); mso = _fmt(sr.get('minutes_since_open'), 0)
        sig_dir = sr.get('signal_direction', '?'); sig_conf = _fmt(sr.get('signal_confidence'), 1)
        entry_exp = _fmt(sr.get('entry_price_expected'), 0); sl_exp = _fmt(sr.get('stop_loss_expected'), 0)
        tgt_exp   = _fmt(sr.get('target_expected'), 0); rr = _fmt(sr.get('risk_reward_ratio'), 2)
        regime_cf = _fmt(sr.get('regime_confidence'), 1)

        # ── Model signal (live_trade_predictions_execution) ──────
        m_dir  = msig.get('signal_direction', sig_dir)
        m_conf = _fmt(msig.get('signal_confidence', _safe(sr.get('signal_confidence'))), 1)
        m_move = _fmt(msig.get('predicted_move_points'), 1)
        m_mver = msig.get('model_version', model_ver)
        m_exec = msig.get('execution_decision', '?')
        m_vix  = _fmt(msig.get('vix_index', _safe(sr.get('vix_index'))), 1)
        m_pcr  = _fmt(msig.get('pcr', _safe(sr.get('pcr'))), 2)
        m_iv   = _fmt(msig.get('iv_skewness'), 3)
        m_oice = _fmt(msig.get('oi_momentum_ce'), 1); m_oipe = _fmt(msig.get('oi_momentum_pe'), 1)
        m_mrkt = msig.get('market_regime', regime)
        m_gs   = _fmt(msig.get('global_sentiment_score'), 2)
        m_rr   = _fmt(msig.get('risk_reward_expected'), 2)

        # ── Signal context passed by the engine at close time ────
        passed_model  = sig_ctx.get('model', '?')
        passed_signal = sig_ctx.get('signal', '?')
        passed_price  = _fmt(sig_ctx.get('price'))
        passed_regime = sig_ctx.get('volatility_regime', regime)
        passed_conf   = _fmt(sig_ctx.get('confidence'))

        # ── Prev-day global context ──────────────────────────────
        pd_cls    = _fmt(prev.get('close_price'),   0)
        pd_vix    = _fmt(prev.get('vix_index'),     1)
        pd_ret    = _fmt(prev.get('daily_return'),  2)
        pd_gap    = _fmt(prev.get('pre_open_gap'),  2)
        pd_atr    = _fmt(prev.get('atr_14'),        1)

        # ── Candle table ─────────────────────────────────────────
        candle_rows = ""
        for c in candles:
            ct = str(c.get('candle_time', ''))[-8:-3]
            candle_rows += (
                f"  {ct}  O={_fmt(c.get('open_price'),0)} "
                f"H={_fmt(c.get('high_price'),0)} "
                f"L={_fmt(c.get('low_price'),0)} "
                f"C={_fmt(c.get('close_price'),0)} "
                f"Vol={c.get('volume','—')} "
                f"RSI={_fmt(c.get('rsi_14'),1)} "
                f"BuyV={c.get('buy_volume','—')} "
                f"SellV={c.get('sell_volume','—')}\n"
            )
        if not candle_rows:
            candle_rows = "  (no intraday candle data available in DB for this time)\n"

        # ── Trade date for web-search context ────────────────────
        trade_date = str(trade_time)[:10] if trade_time else '?'

        prompt = f"""\
╔══════════════════════════════════════════════════════════════════════╗
║      NIFTY INTRADAY TRADE POST-MORTEM — LLM ANALYSIS REQUEST        ║
╠══════════════════════════════════════════════════════════════════════╣
║  You are a senior quant analyst specialised in NIFTY Futures & F&O. ║
║  Use real documented market facts (search if needed).               ║
║  Be factual, specific, and under 500 words total.                   ║
╚══════════════════════════════════════════════════════════════════════╝

━━━━━━━━━━━━━━━━  TRADE SUMMARY  ━━━━━━━━━━━━━━━━
Timestamp        : {trade_time}
Outcome          : {outcome_lbl}
Direction        : {direction}   Instrument: NIFTY {option_type}  Strike: {strike}
Entry Price      : {entry}       Exit Price : {exit_price}
Stop Loss        : {sl}          Target     : {target}
MFE (best tick)  : {mfe} pts
PnL (points)     : {pnl_pts}     Net PnL (INR): {net_pnl}   Brokerage: {brokerage}
Exit Trigger     : {exit_reason}
Model Version    : {model_ver}   Strategy: {strategy}   Slot: {time_slot}
Model Confidence : {confidence}%

━━━━━━━━━━━━━━━━  MODEL INPUT AT SIGNAL TIME  ━━━━━━━━━━━━━━━━
(Exact values the model received when it fired the signal)

Signal Direction     : {m_dir}   Confidence : {m_conf}%
Predicted Move       : {m_move} pts
Model Version Used   : {m_mver}   Execution Decision: {m_exec}
Market Regime        : {m_mrkt}   Vol Regime: {regime}  Regime Confidence: {regime_cf}%
Trend Strength Score : {trend}/100   Breakout Prob: {brk}%   Mean-Rev Prob: {mrv}%
Risk/Reward          : {m_rr}   (expected: entry={entry_exp} sl={sl_exp} tgt={tgt_exp})
VIX at signal        : {m_vix}   PCR: {m_pcr}   IV Skewness: {m_iv}
OI Momentum CE       : {m_oice}  OI Momentum PE: {m_oipe}
Global Sentiment     : {m_gs}   News Sentiment: {news}
Time Block           : {tb}   Mins since open: {mso}
Days to Expiry       : {dte}   Expiry Day: {isexp}
Gap (pre-market)     : {gap}%
Engine signal passed : model={passed_model} signal={passed_signal} price={passed_price} conf={passed_conf}% regime={passed_regime}

━━━━━━━━━━━━━━━━  S/R LEVELS AT SIGNAL TIME  ━━━━━━━━━━━━━━━━
  R3 = {r3}      R2 = {r2}      R1 = {r1}
  ── entry zone: {entry} ──
  Pivot = {pivot}
  S1 = {s1}      S2 = {s2}      S3 = {s3}

Fibonacci: 38.2%={fib382}   50%={fib50}   61.8%={fib618}
Opening Range: High={orh}  Low={orl}
VWAP={vwap}   EMA5={ema5}  EMA20={ema20}  EMA50={ema50}
RSI(14)={rsi}   ADX(14)={adx}   ATR(14)={atr}

━━━━━━━━━━━━━━━━  3-MIN CANDLES AROUND ENTRY (2 before + entry + 2 after)  ━━━━━━━━━━
  Time   Open  High  Low   Close  Vol    RSI    BuyVol  SellVol
{candle_rows}
━━━━━━━━━━━━━━━━  PRIOR DAY CONTEXT  ━━━━━━━━━━━━━━━━
Prev Close={pd_cls}  VIX={pd_vix}  Daily Return={pd_ret}%  Pre-market Gap={pd_gap}%  ATR={pd_atr}

━━━━━━━━━━━━━━━━  YOUR 6-SECTION ANALYSIS  ━━━━━━━━━━━━━━━━
Use ONLY these section headers exactly (the quality gate checks for them).
Write "INSUFFICIENT DATA" for any section where information is not available.

**1. S/R ZONE VERDICT**
Was entry at {entry} at a valid S/R, Fib, VWAP, or EMA zone?
Which exact level acted as support/resistance?  Did price respect or break it?

**2. MODEL SIGNAL ACCURACY**
Was the {m_dir} signal at {m_conf}% confidence correct?
Were RSI={rsi}, ADX={adx}, PCR={m_pcr} correctly read for a {direction} in {regime} volatility?

**3. CANDLE PATTERN ANALYSIS**
Describe the 5-candle price action above.  Were there entry-confirmation signals
(strong candle body, volume surge, buy/sell imbalance)?  Was exit timed correctly?

**4. MARKET CONTEXT ON {trade_date} (search the web)**
Real market sentiment that day: news, FII/DII flows, global cues, OI events.
Was NIFTY trending, ranging, or reversing at this hour?

**5. EXIT ANALYSIS**
Was exit_reason={exit_reason} optimal given S/R levels?
Was the target realistic?  Was SL too tight?  What capped the MFE at {mfe} pts?

**6. MODEL LEARNING**
3–5 bullet points:
- Patterns the model should INCREASE weight on
- Conditions where model should SKIP similar setups
- Any specific indicator combination that signalled warning

━━━━━━━━━━━━━━━━  FINAL LINE (mandatory)  ━━━━━━━━━━━━━━━━
End your response with exactly this line:
  ANALYSIS_CONFIDENCE: <0-100>
  (100=web-confirmed facts; 50=partial data; 0=insufficient to analyse)
"""
        return prompt.strip()


# ─────────────────────────────────────────────────────────────────────────────
# Quality gate — scores an LLM response 0–100
# ─────────────────────────────────────────────────────────────────────────────

class AnalysisQualityGate:
    """
    Scores a response before it is stored.  Responses below MIN_SCORE_TO_STORE
    are rejected (never hit the DB).  Offline analysis bypasses the gate.
    """

    MIN_SCORE_TO_STORE = 50

    _SECTIONS = [
        r's/r zone',
        r'model signal',
        r'candle pattern',
        r'market context',
        r'exit analysis',
        r'model learning',
    ]

    @staticmethod
    def score(text: str, trade: dict) -> tuple:
        """Returns (score_0_100: float, reason: str)."""
        if not text or len(text.strip()) < 150:
            return 0.0, "Response too short"

        score  = 0.0
        notes  = []

        # 1. LLM self-declared confidence  (up to 50 pts)
        m = re.search(r'ANALYSIS_CONFIDENCE\s*:\s*(\d+)', text)
        if m:
            declared = min(int(m.group(1)), 100)
            score   += declared * 0.50
            notes.append(f"self_score={declared}")
        else:
            score += 20
            notes.append("no_self_score(+20)")

        # 2. Required section headers  (4 pts each, up to 24)
        covered = sum(
            1 for pat in AnalysisQualityGate._SECTIONS
            if re.search(pat, text, re.IGNORECASE)
        )
        score += covered * 4
        notes.append(f"sections={covered}/6")

        # 3. Mentions real price values  (5 pts each)
        entry = str(trade.get('entry_price', ''))
        pnl   = str(trade.get('pnl_points',  ''))
        if entry not in ('None', '') and entry in text:
            score += 5; notes.append("entry_found")
        if pnl   not in ('None', '') and pnl.split('.')[0] in text:
            score += 5; notes.append("pnl_found")

        # 4. Minimum-length bonus  (+6)
        if len(text) > 600:
            score += 6; notes.append("len>600")

        # 5. Boilerplate / refusal penalty  (−15 each, max 1 hit)
        for ph in ("as an ai", "i cannot", "i don't have access",
                   "please consult", "hypothetical scenario"):
            if ph in text.lower():
                score -= 15; notes.append(f"boilerplate:'{ph}'"); break

        score = max(0.0, min(100.0, round(score, 1)))
        return score, " | ".join(notes)

    @classmethod
    def passes(cls, score: float) -> bool:
        return score >= cls.MIN_SCORE_TO_STORE


# ─────────────────────────────────────────────────────────────────────────────
# Offline analysis — rule-based, zero hallucination, always stores something
# ─────────────────────────────────────────────────────────────────────────────

class OfflineAnalyzer:

    @staticmethod
    def run(ctx: dict) -> tuple:
        """Returns (analysis_text: str, confidence_score: float)."""
        trade   = ctx.get('trade',         {})
        sr      = ctx.get('sr',            {})
        msig    = ctx.get('model_signals', {})
        candles = ctx.get('candles',       [])

        direction  = trade.get('trade_direction', '?')
        entry      = float(_safe(trade.get('entry_price')) or 0)
        exit_price = float(_safe(trade.get('exit_price'))  or 0)
        pnl_pts    = float(_safe(trade.get('pnl_points'))  or 0)
        exit_rsn   = trade.get('exit_reason', '?')
        mfe        = float(_safe(trade.get('max_favourable_excursion')) or 0)

        pivot  = float(_safe(sr.get('pivot_point'))  or 0)
        r1     = float(_safe(sr.get('resistance_1')) or 0)
        r2     = float(_safe(sr.get('resistance_2')) or 0)
        s1     = float(_safe(sr.get('support_1'))    or 0)
        s2     = float(_safe(sr.get('support_2'))    or 0)
        rsi    = float(_safe(sr.get('rsi_14'))       or 0)
        adx    = float(_safe(sr.get('adx_14'))       or 0)
        pcr    = float(_safe(sr.get('pcr'))          or 0)
        vix    = float(_safe(sr.get('vix_index'))    or 0)
        trend  = float(_safe(sr.get('trend_strength_score')) or 0)
        regime = sr.get('volatility_regime', '?')
        m_conf = float(
            _safe(msig.get('signal_confidence') or sr.get('signal_confidence')) or 0
        )
        rr_val = float(_safe(sr.get('risk_reward_ratio')) or 0)

        outcome = "PROFITABLE" if pnl_pts > 0 else "LOSS"
        lines = [
            "=== POST-TRADE OFFLINE ANALYSIS (LLM not configured) ===",
            f"Outcome : {outcome}   Direction: {direction}",
            f"Entry   : {entry:.0f}   Exit: {exit_price:.0f}   PnL: {pnl_pts:+.1f} pts   MFE: {mfe:.1f} pts",
            f"Exit    : {exit_rsn}",
            "",
        ]

        # 1. S/R Zone
        lines.append("**1. S/R ZONE VERDICT**")
        if pivot:
            dist_p = entry - pivot
            levels = {'R2': r2, 'R1': r1, 'Pivot': pivot, 'S1': s1, 'S2': s2}
            nearest = min((nm for nm, lv in levels.items() if lv),
                          key=lambda k: abs(entry - levels[k]), default=None)
            lines.append(f"   Levels: R1={r1:.0f} Pivot={pivot:.0f} S1={s1:.0f}")
            lines.append(f"   Entry {entry:.0f} is {abs(dist_p):.0f} pts {'above' if dist_p > 0 else 'below'} Pivot.")
            if nearest:
                lines.append(f"   Nearest level: {nearest} at {levels[nearest]:.0f} (distance {abs(entry - levels[nearest]):.0f} pts)")
            if direction == 'BUY':
                lines.append("   " + ("✔ Entry below R1 — room to target." if r1 and entry < r1
                                       else "⚠ Entry near/above R1 — entering resistance."))
            else:
                lines.append("   " + ("✔ Entry above S1 — room to target." if s1 and entry > s1
                                       else "⚠ Entry near/below S1 — entering support."))
        else:
            lines.append("   INSUFFICIENT DATA — No S/R levels in DB for this trade time.")
        lines.append("")

        # 2. Model signal
        lines.append("**2. MODEL SIGNAL ACCURACY**")
        ok, bad = [], []
        if rsi:
            if direction == 'BUY'  and rsi < 65: ok.append(f"RSI={rsi:.1f} not overbought")
            if direction == 'BUY'  and rsi > 70: bad.append(f"RSI={rsi:.1f} overbought at BUY")
            if direction == 'SELL' and rsi > 35: ok.append(f"RSI={rsi:.1f} not oversold")
            if direction == 'SELL' and rsi < 30: bad.append(f"RSI={rsi:.1f} oversold at SELL")
        if adx:
            if adx > 25: ok.append(f"ADX={adx:.1f} strong trend")
            else: bad.append(f"ADX={adx:.1f} weak/ranging")
        if pcr:
            if direction == 'BUY'  and pcr < 1.0: ok.append(f"PCR={pcr:.2f} bullish bias")
            if direction == 'BUY'  and pcr > 1.2: bad.append(f"PCR={pcr:.2f} bearish vs BUY")
            if direction == 'SELL' and pcr > 1.0: ok.append(f"PCR={pcr:.2f} bearish bias")
            if direction == 'SELL' and pcr < 0.8: bad.append(f"PCR={pcr:.2f} bullish vs SELL")
        if vix:
            if vix > 22: bad.append(f"VIX={vix:.1f} elevated")
            else: ok.append(f"VIX={vix:.1f} normal")
        if m_conf:
            lines.append(f"   Confidence: {m_conf:.1f}% — {'High ✔' if m_conf >= 65 else 'Moderate' if m_conf >= 50 else 'Low ⚠'}")
        if ok:  lines.append("   Aligned    : " + ", ".join(ok))
        if bad: lines.append("   Conflicting: " + ", ".join(bad))
        lines.append("")

        # 3. Candle pattern
        lines.append("**3. CANDLE PATTERN ANALYSIS**")
        if candles:
            for c in candles:
                ct = str(c.get('candle_time', ''))[-8:-3]
                op = float(_safe(c.get('open_price'))  or 0)
                cl = float(_safe(c.get('close_price')) or 0)
                bv = _safe(c.get('buy_volume')); sv = _safe(c.get('sell_volume'))
                body = abs(cl - op)
                bias = "bull" if cl > op else "bear"
                vol_note = ""
                if bv and sv:
                    try:
                        t = float(bv) + float(sv)
                        if t > 0: vol_note = f" buy%={float(bv)/t*100:.0f}"
                    except Exception:
                        pass
                lines.append(f"   {ct}  {bias} body={body:.0f}pts{vol_note}")
        else:
            lines.append("   INSUFFICIENT DATA — No 3-min candle data for this trade.")
        lines.append("")

        # 4. Market context
        lines.append("**4. MARKET CONTEXT**")
        lines.append(f"   VIX={vix:.1f}  PCR={pcr:.2f}  TrendStrength={trend:.0f}  Regime={regime}")
        lines.append("   NOTE: For real news/FII/global context, configure LLM API keys in .env")
        lines.append("")

        # 5. Exit analysis
        lines.append("**5. EXIT ANALYSIS**")
        if rr_val:
            lines.append(f"   R:R={rr_val:.2f}  ({'≥1.5 acceptable ✔' if rr_val >= 1.5 else '<1.5 — review ⚠'})")
        if mfe:
            lines.append(f"   MFE={mfe:.1f} pts — {'profitable exit before reversal ✔' if pnl_pts > 0 else 'trade reversed before reaching MFE potential'}")
        lines.append(f"   Exit reason: {exit_rsn}")
        lines.append("")

        # 6. Learning
        lines.append("**6. MODEL LEARNING**")
        if bad:
            for b in bad: lines.append(f"   • Skip when: {b}")
        if not bad: lines.append("   • No major conflicting signals at entry.")
        if adx and adx < 20:
            lines.append("   • Low ADX (<20) — avoid directional trades in ranging markets.")
        if pnl_pts < 0 and r1 and entry > r1 and direction == 'BUY':
            lines.append("   • BUY entered above R1 — entry was inside resistance zone.")
        lines.append("")
        lines.append(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | Provider: offline")
        lines.append("ANALYSIS_CONFIDENCE: 45")

        text = "\n".join(lines)

        # Offline confidence: based on data richness (capped at 47 — just below gate)
        data_pts = sum([
            bool(pivot), bool(rsi), bool(adx), bool(pcr), bool(vix),
            bool(candles), bool(r1), bool(s1), bool(trend), bool(mfe),
        ])
        offline_confidence = min(47.0, data_pts * 5.0)
        return text, offline_confidence


# ─────────────────────────────────────────────────────────────────────────────
# Main analyzer — ties everything together
# ─────────────────────────────────────────────────────────────────────────────

class TradeAnalyzer:

    def __init__(self):
        self._fetcher = TradeContextFetcher()
        self.provider = os.getenv('LLM_PRIMARY_PROVIDER',  'perplexity')
        self.fallback = os.getenv('LLM_FALLBACK_PROVIDER', 'chatgpt')
        self.enabled  = os.getenv('LLM_ENABLED', 'true').lower() == 'true'

    # ── LLM query ────────────────────────────────────────────────────────

    def _query_llm(self, prompt: str, provider: str) -> Optional[str]:
        try:
            from utils.llm_automation import LLMAutomation
            llm = LLMAutomation()
            llm.init_browser()
            try:
                if provider == 'perplexity':
                    llm.open_llm_page('perplexity')
                    try: llm.login_google_account()
                    except Exception: pass
                    response = llm.query_perplexity(prompt)
                elif provider == 'chatgpt':
                    llm.open_llm_page('chatgpt')
                    try: llm.login_google_account()
                    except Exception: pass
                    response = llm.query_chatgpt(prompt)
                elif provider == 'claude':
                    llm.open_llm_page('claude')
                    response = llm.query_claude(prompt)
                else:
                    return None

                if response and len(response.strip()) > 150:
                    return response.strip()
                return None
            finally:
                try: llm.close_browser()
                except Exception: pass
        except ImportError:
            logger.debug("TradeAnalyzer: LLMAutomation not available")
        except Exception as e:
            logger.error(f"TradeAnalyzer: LLM({provider}) error — {e}")
        return None

    # ── Save ─────────────────────────────────────────────────────────────

    def _save(self, trade_id: int, text: str, provider: str,
              sr_ctx: dict, confidence: float):
        db.execute_update("""
            UPDATE trade_execution_log SET
                analysis                  = %s,
                analysis_generated_at     = NOW(),
                analysis_provider         = %s,
                analysis_confidence_score = %s,
                sr_context                = %s::jsonb
            WHERE trade_id = %s
        """, (
            text,
            provider,
            round(confidence, 2),
            json.dumps(_clean_ctx(sr_ctx)),
            trade_id,
        ))
        logger.info(
            f"TradeAnalyzer: saved trade_id={trade_id} "
            f"provider={provider} confidence={confidence:.1f}"
        )

    # ── Core per-trade pipeline ───────────────────────────────────────────

    def analyze_trade(self, trade_id: int,
                      signal_ctx: Optional[dict] = None) -> Optional[str]:
        """
        Full pipeline: fetch → prompt → LLM → quality gate → save.
        Returns analysis text on success, None if trade not ready or error.
        """
        ctx = self._fetcher.fetch(trade_id, signal_ctx)
        if not ctx:
            logger.warning(f"TradeAnalyzer: no DB data for trade {trade_id}")
            return None

        trade = ctx['trade']

        # Only analyse closed trades
        if trade.get('trade_status') != 'CLOSED' or trade.get('exit_price') is None:
            logger.info(f"TradeAnalyzer: trade {trade_id} not closed yet — skip")
            return None

        # Skip if already analysed with a decent score
        existing_score = _safe(trade.get('analysis_confidence_score'))
        if trade.get('analysis') and existing_score is not None:
            logger.info(f"TradeAnalyzer: trade {trade_id} already analysed (score={existing_score})")
            return trade['analysis']

        sr_ctx = ctx.get('sr', {})

        # ── Try LLM chain ─────────────────────────────────────────
        analysis_text = None
        provider_used = 'offline'
        confidence    = 0.0

        if self.enabled:
            prompt = TradePromptBuilder.build(ctx)
            for prov in [self.provider, self.fallback, 'claude']:
                if prov not in ('chatgpt', 'perplexity', 'claude'):
                    continue
                logger.info(f"TradeAnalyzer: querying {prov} for trade {trade_id}…")
                raw = self._query_llm(prompt, prov)
                if not raw:
                    continue

                score, reason = AnalysisQualityGate.score(raw, trade)
                logger.info(f"TradeAnalyzer: {prov} score={score:.1f}  [{reason}]")

                if AnalysisQualityGate.passes(score):
                    analysis_text = raw
                    provider_used = prov
                    confidence    = score
                    break
                else:
                    logger.info(
                        f"TradeAnalyzer: {prov} REJECTED "
                        f"(score={score:.1f} < {AnalysisQualityGate.MIN_SCORE_TO_STORE})"
                    )

        # ── Offline fallback ──────────────────────────────────────
        if not analysis_text:
            analysis_text, confidence = OfflineAnalyzer.run(ctx)
            provider_used = 'offline'
            logger.info(
                f"TradeAnalyzer: offline analysis trade {trade_id} "
                f"confidence={confidence:.1f}"
            )

        self._save(trade_id, analysis_text, provider_used, sr_ctx, confidence)
        return analysis_text

    # ── Batch ─────────────────────────────────────────────────────────────

    def analyze_all_pending(self, limit: int = 20) -> int:
        """
        Analyse all closed trades that still have no analysis.
        Called automatically by EOD scheduler at 15:15 IST.
        Returns number of trades processed.
        """
        rows = db.execute_query("""
            SELECT trade_id FROM trade_execution_log
            WHERE trade_status  = 'CLOSED'
              AND exit_price    IS NOT NULL
              AND (analysis IS NULL OR analysis_confidence_score IS NULL)
            ORDER BY updated_at ASC NULLS LAST
            LIMIT %s
        """, (limit,))

        if not rows:
            logger.info("TradeAnalyzer.batch: no pending trades")
            return 0

        count = 0
        for row in rows:
            tid = row['trade_id'] if hasattr(row, '__getitem__') else row[0]
            try:
                if self.analyze_trade(int(tid)):
                    count += 1
            except Exception as e:
                logger.error(f"TradeAnalyzer.batch: trade {tid} error — {e}")

        logger.info(f"TradeAnalyzer.batch: {count}/{len(rows)} trades analysed")
        return count

    # ── Fire-and-forget ───────────────────────────────────────────────────

    def trigger_async(self, trade_id: int,
                      signal_ctx: Optional[dict] = None):
        """
        Start analysis in a daemon thread — called by paper engine on close.
        Returns immediately; analysis runs in background.
        """
        def _run():
            try:
                self.analyze_trade(trade_id, signal_ctx)
            except Exception as e:
                logger.error(f"TradeAnalyzer.async: trade {trade_id} — {e}")

        threading.Thread(
            target=_run,
            name=f"trade-analyzer-{trade_id}",
            daemon=True,
        ).start()
        logger.info(f"TradeAnalyzer: background analysis queued trade_id={trade_id}")


# ── Singleton ──────────────────────────────────────────────────────────────
trade_analyzer = TradeAnalyzer()
