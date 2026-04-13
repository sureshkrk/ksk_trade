"""
Daily Model Selector
====================
Selects the best ML model + trading strategy combination for today
based on paper-trade performance history.

Scoring formula (per (model, strategy) combination):
    score = 0.40 * win_rate_pct
          + 0.35 * avg_net_pnl_normalised  (scaled to 0-100)
          + 0.25 * sample_weight           (log-scaled, capped at 100)

Day-of-week boost: rows matching today's weekday get 2× weight in the
aggregation so recent same-weekday patterns dominate.

Minimum qualification: ≥ 3 paper trades for a combo to be eligible.

If no qualifying paper-trade data exist (table empty / fresh install),
the selector falls back to model training F1 scores from
model_versioning_log.  If that table is also empty the ensemble model is
returned as a safe default.

DB table created automatically:
    daily_model_selection(
        selection_date  DATE   PRIMARY KEY,
        model_name      VARCHAR,
        strategy_name   VARCHAR,
        selection_score NUMERIC,
        win_rate        NUMERIC,
        avg_net_pnl     NUMERIC,
        trade_count     INTEGER,
        confidence      VARCHAR,   -- HIGH / MEDIUM / LOW / FALLBACK
        is_manual       BOOLEAN    DEFAULT FALSE,
        created_at      TIMESTAMP  DEFAULT NOW()
    )
"""

import os
import sys
from datetime import date, datetime
from loguru import logger

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from utils.database import db

# ── constants ───────────────────────────────────────────────────────────────
_ALL_MODELS = [
    'xgboost', 'lightgbm', 'random_forest',
    'gradient_boost', 'logistic_regression', 'ensemble', 'lstm',
]
_MODEL_DISPLAY = {
    'xgboost':          'XGBoost',
    'lightgbm':         'LightGBM',
    'random_forest':    'Random Forest',
    'gradient_boost':   'Gradient Boost',
    'logistic_regression': 'Logistic Regression',
    'ensemble':         'Ensemble',
    'lstm':             'LSTM (GPU)',
}
_MIN_TRADES   = 3     # minimum trades to qualify as a recommendation
_LOOKBACK_DAYS = 20   # rolling window for performance aggregation


class DailyModelSelector:
    """
    Selects the best (model, strategy) pair for today's trading session,
    persists the selection in the DB, and handles manual overrides.
    """

    def __init__(self):
        self.db    = db
        self._ensure_table()

    # ── DB setup ─────────────────────────────────────────────────────────────

    def _ensure_table(self):
        """Create daily_model_selection if it doesn't exist yet."""
        try:
            self.db.execute_update("""
                CREATE TABLE IF NOT EXISTS daily_model_selection (
                    selection_date  DATE           NOT NULL,
                    model_name      VARCHAR(50)    NOT NULL,
                    strategy_name   VARCHAR(100),
                    selection_score NUMERIC(6,2)   DEFAULT 0,
                    win_rate        NUMERIC(5,2)   DEFAULT 0,
                    avg_net_pnl     NUMERIC(10,2)  DEFAULT 0,
                    trade_count     INTEGER        DEFAULT 0,
                    confidence      VARCHAR(20)    DEFAULT 'FALLBACK',
                    is_manual       BOOLEAN        DEFAULT FALSE,
                    created_at      TIMESTAMP      DEFAULT NOW(),
                    updated_at      TIMESTAMP      DEFAULT NOW(),
                    PRIMARY KEY (selection_date)
                )
            """)
        except Exception as e:
            logger.warning(f"DailyModelSelector._ensure_table: {e}")

    # ── Core public API ───────────────────────────────────────────────────────

    def get_todays_selection(self) -> dict:
        """
        Return today's best (model, strategy) pair.

        Priority:
          1. Manual override stored for today  → returned as-is
          2. Auto-computed from paper trade history
          3. Fallback: highest F1 from model_versioning_log
          4. Hard default: 'ensemble' + None
        """
        today = date.today()

        # Check if today already has a selection
        existing = self._load_today()
        if existing:
            return existing

        # Compute from paper trade data then persist
        result = self._compute_best()
        self._store_selection(result, is_manual=False)
        return result

    def get_current_active(self) -> dict:
        """Return today's selection from DB (may be None if not yet computed)."""
        return self._load_today() or self.get_todays_selection()

    def set_manual_override(self, model_name: str, strategy_name: str = None) -> dict:
        """Manually set the active model (+strategy) for today."""
        if model_name not in _ALL_MODELS:
            raise ValueError(f"Unknown model: {model_name}. Valid: {_ALL_MODELS}")
        result = {
            "model":          model_name,
            "model_display":  _MODEL_DISPLAY.get(model_name, model_name),
            "strategy":       strategy_name,
            "score":          0.0,
            "win_rate":       0.0,
            "avg_net_pnl":    0.0,
            "trade_count":    0,
            "confidence":     "MANUAL",
            "is_manual":      True,
            "selection_date": date.today().isoformat(),
        }
        self._store_selection(result, is_manual=True)
        logger.info(f"DailyModelSelector: manual override → {model_name} / {strategy_name}")
        return result

    def get_all_model_stats(self) -> list:
        """
        Return performance stats for ALL models (last _LOOKBACK_DAYS days).
        Used by the Model Arena UI tab.
        Returns list of dicts sorted by score descending.
        """
        try:
            rows = self.db.execute_query("""
                SELECT
                    model_name,
                    SUM(trades)                                                AS total_trades,
                    SUM(wins)                                                  AS total_wins,
                    SUM(losses)                                                AS total_losses,
                    ROUND(AVG(win_rate)::numeric,    2)                        AS avg_win_rate,
                    ROUND(AVG(avg_net_pnl)::numeric, 2)                        AS avg_pnl,
                    ROUND(SUM(total_net_pnl)::numeric, 2)                      AS cum_pnl,
                    ROUND(AVG(avg_confidence)::numeric, 1)                     AS avg_confidence
                FROM model_strategy_daily_performance
                WHERE trade_date >= CURRENT_DATE - INTERVAL '%s days'
                GROUP BY model_name
                ORDER BY cum_pnl DESC
            """, (_LOOKBACK_DAYS,))
        except Exception:
            rows = []

        # Merge with F1 scores from versioning log
        f1_map = self._get_latest_f1_by_model()
        today_sel = self._load_today()
        active_model = today_sel.get('model') if today_sel else None

        stats = []
        for m in _ALL_MODELS:
            paper = next((r for r in (rows or []) if r.get('model_name') == m), {})
            total = int(paper.get('total_trades') or 0)
            wins  = int(paper.get('total_wins')   or 0)
            wr    = float(paper.get('avg_win_rate') or 0)
            pnl   = float(paper.get('avg_pnl')      or 0)
            f1    = f1_map.get(m, 0.0)
            score = self._score(wr, pnl, total)
            stats.append({
                "model":         m,
                "display_name":  _MODEL_DISPLAY.get(m, m),
                "is_active":     (m == active_model),
                "total_trades":  total,
                "win_rate":      round(wr, 1),
                "avg_pnl":       round(pnl, 2),
                "cum_pnl":       float(paper.get('cum_pnl') or 0),
                "trained_f1":    round(f1 * 100, 1),    # 0-100 scale
                "score":         round(score, 1),
                "status":        "ACTIVE" if m == active_model else ("READY" if f1 > 0 else "NO DATA"),
            })

        stats.sort(key=lambda x: x['score'], reverse=True)
        return stats

    def get_model_by_weekday(self) -> dict:
        """
        For each weekday (Mon–Fri), return which model had the highest
        average win rate over the last _LOOKBACK_DAYS days.
        Returns: {0: 'xgboost', 1: 'lightgbm', ...}  (0=Mon, 6=Sun)
        """
        try:
            rows = self.db.execute_query("""
                SELECT
                    EXTRACT(DOW FROM trade_date)::int AS dow,
                    model_name,
                    ROUND(AVG(win_rate)::numeric, 2)  AS avg_wr,
                    SUM(trades)                        AS total
                FROM model_strategy_daily_performance
                WHERE trade_date >= CURRENT_DATE - INTERVAL '%s days'
                  AND trades >= %s
                GROUP BY dow, model_name
                ORDER BY dow, avg_wr DESC
            """, (_LOOKBACK_DAYS, _MIN_TRADES))
        except Exception:
            rows = []

        dow_map = {}
        seen = set()
        for r in (rows or []):
            d = int(r.get('dow', 99))
            if d not in seen:
                dow_map[d] = {
                    "model":        r.get('model_name', 'ensemble'),
                    "win_rate":     float(r.get('avg_wr') or 0),
                    "total_trades": int(r.get('total') or 0),
                }
                seen.add(d)
        return dow_map

    def get_model_strategy_matrix(self) -> list:
        """
        Returns a list of {model, strategy, win_rate, avg_pnl, trades}
        for the heatmap in the Model Arena UI.
        """
        try:
            rows = self.db.execute_query("""
                SELECT
                    model_name,
                    strategy_name,
                    SUM(trades)                                 AS total_trades,
                    SUM(wins)                                   AS total_wins,
                    ROUND(AVG(win_rate)::numeric,  2)           AS avg_win_rate,
                    ROUND(AVG(avg_net_pnl)::numeric, 2)         AS avg_pnl,
                    ROUND(SUM(total_net_pnl)::numeric, 2)       AS cum_pnl
                FROM model_strategy_daily_performance
                WHERE trade_date >= CURRENT_DATE - INTERVAL '%s days'
                GROUP BY model_name, strategy_name
                HAVING SUM(trades) >= %s
                ORDER BY avg_win_rate DESC
                LIMIT 100
            """, (_LOOKBACK_DAYS, _MIN_TRADES))
            return [dict(r) for r in rows] if rows else []
        except Exception:
            return []

    # ── Internal helpers ─────────────────────────────────────────────────────

    def _compute_best(self) -> dict:
        """Compute best (model, strategy) from paper trade history."""
        today_dow = date.today().weekday()  # 0=Mon

        try:
            rows = self.db.execute_query("""
                SELECT
                    model_name,
                    strategy_name,
                    trade_date,
                    EXTRACT(DOW FROM trade_date)::int AS dow,
                    trades,
                    wins,
                    win_rate,
                    avg_net_pnl,
                    total_net_pnl
                FROM model_strategy_daily_performance
                WHERE trade_date >= CURRENT_DATE - INTERVAL '%s days'
                ORDER BY trade_date DESC
            """, (_LOOKBACK_DAYS,))
        except Exception:
            rows = []

        if not rows:
            return self._fallback_from_f1()

        # Aggregate with day-of-week 2× boost for matching weekday
        combos: dict = {}
        for r in rows:
            key   = (r.get('model_name', ''), r.get('strategy_name', ''))
            dow   = int(r.get('dow') or 0)
            t     = int(r.get('trades') or 0)
            w     = int(r.get('wins')   or 0)
            pnl   = float(r.get('avg_net_pnl') or 0)
            mult  = 2 if dow == today_dow else 1

            if key not in combos:
                combos[key] = {'weighted_t': 0, 'weighted_w': 0, 'pnl_sum': 0, 'n': 0}
            combos[key]['weighted_t'] += t * mult
            combos[key]['weighted_w'] += w * mult
            combos[key]['pnl_sum']    += pnl * mult
            combos[key]['n']          += mult

        eligible = []
        for (model, strategy), v in combos.items():
            if v['weighted_t'] < _MIN_TRADES:
                continue
            wr     = 100 * v['weighted_w'] / v['weighted_t'] if v['weighted_t'] else 0
            avg_p  = v['pnl_sum'] / v['n'] if v['n'] else 0
            score  = self._score(wr, avg_p, v['weighted_t'])
            eligible.append({
                "model":          model,
                "model_display":  _MODEL_DISPLAY.get(model, model),
                "strategy":       strategy,
                "score":          round(score, 2),
                "win_rate":       round(wr, 1),
                "avg_net_pnl":    round(avg_p, 2),
                "trade_count":    v['weighted_t'],
                "confidence":     self._confidence_label(score, v['weighted_t']),
                "is_manual":      False,
                "selection_date": date.today().isoformat(),
            })

        if not eligible:
            return self._fallback_from_f1()

        best = max(eligible, key=lambda x: x['score'])
        logger.info(
            f"DailyModelSelector: today → {best['model']} / {best['strategy']} "
            f"score={best['score']} conf={best['confidence']}"
        )
        return best

    @staticmethod
    def _score(win_rate: float, avg_pnl: float, sample: int) -> float:
        """Composite score 0–100."""
        import math
        wr_part  = 0.40 * min(win_rate, 100)
        pnl_norm = max(0, min(avg_pnl / 50.0 * 100, 100))   # normalise: ₹50 pnl = 100 pts
        pnl_part = 0.35 * pnl_norm
        samp_w   = min(math.log1p(sample) / math.log1p(100) * 100, 100)
        samp_part = 0.25 * samp_w
        return wr_part + pnl_part + samp_part

    @staticmethod
    def _confidence_label(score: float, trades: int) -> str:
        if trades >= 20 and score >= 60: return "HIGH"
        if trades >= 10 and score >= 45: return "MEDIUM"
        if trades >= _MIN_TRADES:        return "LOW"
        return "FALLBACK"

    def _fallback_from_f1(self) -> dict:
        """Fall back to the model with best F1 in model_versioning_log."""
        f1_map = self._get_latest_f1_by_model()
        if f1_map:
            best_model = max(f1_map, key=lambda k: f1_map[k])
            f1_pct     = round(f1_map[best_model] * 100, 1)
        else:
            best_model = 'ensemble'
            f1_pct     = 0.0

        logger.info(f"DailyModelSelector: falling back to F1 leader → {best_model} (F1={f1_pct}%)")
        return {
            "model":          best_model,
            "model_display":  _MODEL_DISPLAY.get(best_model, best_model),
            "strategy":       None,
            "score":          f1_pct,
            "win_rate":       0.0,
            "avg_net_pnl":    0.0,
            "trade_count":    0,
            "confidence":     "FALLBACK",
            "is_manual":      False,
            "selection_date": date.today().isoformat(),
        }

    def _get_latest_f1_by_model(self) -> dict:
        """
        Returns {model_short_name: f1_float} from model_versioning_log.
        version_name format: 'XGBOOST_20241201_1430'
        """
        try:
            rows = self.db.execute_query("""
                SELECT LOWER(SPLIT_PART(version_name, '_', 1)) AS model_key,
                       model_parameters_json->>'f1'            AS f1_str
                FROM model_versioning_log
                ORDER BY created_at DESC
                LIMIT 20
            """)
        except Exception:
            return {}

        f1_map = {}
        _name_map = {
            'xgboost':         'xgboost',
            'lightgbm':        'lightgbm',
            'randomforest':    'random_forest',
            'random':          'random_forest',
            'gradientboost':   'gradient_boost',
            'gradient':        'gradient_boost',
            'logisticregression': 'logistic_regression',
            'logistic':        'logistic_regression',
            'ensemble':        'ensemble',
            'lstm':            'lstm',
        }
        for r in (rows or []):
            mk  = (r.get('model_key') or '').replace('_', '')
            key = _name_map.get(mk, mk)
            try:
                f1 = float(r.get('f1_str') or 0)
            except (ValueError, TypeError):
                f1 = 0.0
            if key and f1 > 0:
                f1_map[key] = max(f1_map.get(key, 0), f1)
        return f1_map

    def _load_today(self) -> dict | None:
        """Load today's selection from DB (returns None if not found)."""
        try:
            rows = self.db.execute_query("""
                SELECT model_name, strategy_name, selection_score,
                       win_rate, avg_net_pnl, trade_count,
                       confidence, is_manual, selection_date
                FROM daily_model_selection
                WHERE selection_date = CURRENT_DATE
            """)
        except Exception:
            return None
        if not rows:
            return None
        r = rows[0]
        return {
            "model":          r['model_name'],
            "model_display":  _MODEL_DISPLAY.get(r['model_name'], r['model_name']),
            "strategy":       r.get('strategy_name'),
            "score":          float(r.get('selection_score') or 0),
            "win_rate":       float(r.get('win_rate')      or 0),
            "avg_net_pnl":    float(r.get('avg_net_pnl')   or 0),
            "trade_count":    int(r.get('trade_count')      or 0),
            "confidence":     r.get('confidence', 'FALLBACK'),
            "is_manual":      bool(r.get('is_manual')),
            "selection_date": str(r.get('selection_date')),
        }

    def _store_selection(self, result: dict, is_manual: bool = False):
        """Upsert today's selection into daily_model_selection."""
        try:
            self.db.execute_update("""
                INSERT INTO daily_model_selection
                    (selection_date, model_name, strategy_name, selection_score,
                     win_rate, avg_net_pnl, trade_count, confidence, is_manual, updated_at)
                VALUES (CURRENT_DATE, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
                ON CONFLICT (selection_date) DO UPDATE SET
                    model_name      = EXCLUDED.model_name,
                    strategy_name   = EXCLUDED.strategy_name,
                    selection_score = EXCLUDED.selection_score,
                    win_rate        = EXCLUDED.win_rate,
                    avg_net_pnl     = EXCLUDED.avg_net_pnl,
                    trade_count     = EXCLUDED.trade_count,
                    confidence      = EXCLUDED.confidence,
                    is_manual       = EXCLUDED.is_manual,
                    updated_at      = NOW()
            """, (
                result.get('model', 'ensemble'),
                result.get('strategy'),
                result.get('score', 0),
                result.get('win_rate', 0),
                result.get('avg_net_pnl', 0),
                result.get('trade_count', 0),
                result.get('confidence', 'FALLBACK'),
                is_manual,
            ))
        except Exception as e:
            logger.warning(f"DailyModelSelector._store_selection: {e}")


# module-level singleton
daily_model_selector = DailyModelSelector()
