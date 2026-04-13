"""
Strategy Generator — New Architecture
======================================
Ported from strategies/strategy_generator.py.
Uses DatabaseService instead of raw db import.
"""

import json
from datetime import datetime, timedelta
from typing import Dict, List, Tuple, Optional

import pandas as pd
from loguru import logger

from app.services.database_service import db


class StrategyGenerator:
    """Generates trading strategies and backtests them."""

    def __init__(self):
        self.db = db
        self.strategies = self.load_strategies_from_db()

    # ── Load ──────────────────────────────────────────────────────────────

    def load_strategies_from_db(self) -> Dict:
        """Load active strategies from the database."""
        query = """
            SELECT * FROM strategy_library
            WHERE is_active = TRUE
            ORDER BY win_rate DESC NULLS LAST
        """
        results = self.db.execute_query(query)

        strategies: Dict = {}
        for row in results:
            strategies[row["strategy_id"]] = {
                "name":        row["strategy_name"],
                "type":        row["strategy_type"],
                "timeframe":   row["timeframe"],
                "regime":      row["market_regime"],
                "entry_rules": row["entry_rules"],
                "exit_rules":  row["exit_rules"],
                "win_rate":    float(row["win_rate"] or 0),
            }

        logger.info(f"Loaded {len(strategies)} strategies from database")
        return strategies

    # ── Generate ──────────────────────────────────────────────────────────

    def generate_new_strategy(self, strategy_type: str, market_regime: str) -> Dict:
        """Generate a new strategy from a template."""
        templates = {
            "momentum": {
                "entry_rules": {
                    "rsi_14":              {"operator": ">", "value": 60},
                    "close_price":         {"operator": ">", "value": "ema_20"},
                    "volume":              {"operator": ">", "value": "rolling_avg_volume"},
                    "adx_14":              {"operator": ">", "value": 25},
                },
                "exit_rules": {
                    "profit_target": 1.5,
                    "stop_loss":     0.8,
                    "trailing_stop": True,
                    "time_exit":     60,
                },
            },
            "mean_reversion": {
                "entry_rules": {
                    "rsi_14":                        {"operator": "<", "value": 40},
                    "distance_to_support_percent":   {"operator": "<", "value": 1.0},
                    "adx_14":                        {"operator": "<", "value": 25},
                    "bollinger_band_position":       {"operator": "==", "value": "lower"},
                },
                "exit_rules": {
                    "profit_target":        1.0,
                    "stop_loss":            0.5,
                    "mean_reversion_target": True,
                    "time_exit":            45,
                },
            },
            "breakout": {
                "entry_rules": {
                    "close_price": {"operator": ">", "value": "nearest_resistance_level"},
                    "volume":      {"operator": ">", "value": 1.5, "multiplier": "avg_volume"},
                    "atr_14":      {"operator": ">", "value": "rolling_avg_atr"},
                },
                "exit_rules": {
                    "profit_target": 2.0,
                    "stop_loss":     1.0,
                    "trailing_stop": True,
                    "time_exit":     90,
                },
            },
            "scalping": {
                "entry_rules": {
                    "spread":                      {"operator": "<", "value": 0.1},
                    "liquidity_score":             {"operator": ">", "value": 75},
                    "quick_momentum":              {"operator": ">", "value": 0},
                    "execution_confidence_score":  {"operator": ">", "value": 80},
                },
                "exit_rules": {
                    "profit_target": 0.3,
                    "stop_loss":     0.15,
                    "time_exit":     10,
                },
            },
        }

        template = templates.get(strategy_type, templates["momentum"])
        return {
            "name":         f"{strategy_type.title()}_{market_regime}_{datetime.now().strftime('%Y%m%d')}",
            "type":         strategy_type,
            "market_regime": market_regime,
            "entry_rules":  template["entry_rules"],
            "exit_rules":   template["exit_rules"],
            "timeframe":    "3min",
        }

    # ── Evaluate ─────────────────────────────────────────────────────────

    def evaluate_entry_conditions(
        self, strategy: Dict, features: pd.DataFrame
    ) -> Tuple[bool, float]:
        """Return (should_enter, confidence_score)."""
        entry_rules = strategy["entry_rules"]
        conditions_met = 0
        total = len(entry_rules)

        for feature, rule in entry_rules.items():
            if feature not in features.columns:
                continue

            val = features[feature].iloc[0]
            op  = rule["operator"]
            thr = rule["value"]

            if isinstance(thr, str) and thr in features.columns:
                thr = features[thr].iloc[0]

            if   op == ">"  and val >  thr: conditions_met += 1
            elif op == "<"  and val <  thr: conditions_met += 1
            elif op == "==" and val == thr: conditions_met += 1
            elif op == ">=" and val >= thr: conditions_met += 1
            elif op == "<=" and val <= thr: conditions_met += 1

        confidence = conditions_met / total if total > 0 else 0.0
        return confidence >= 0.7, confidence

    # ── Backtest ──────────────────────────────────────────────────────────

    def backtest_strategy(
        self, strategy: Dict, start_date: datetime, end_date: datetime
    ) -> Dict:
        """Backtest a strategy over a historical date range."""
        logger.info(f"Backtesting {strategy['name']} from {start_date} to {end_date}")

        query = """
            SELECT * FROM master_trading_feature_table
            WHERE candle_time >= %(start)s AND candle_time <= %(end)s
            ORDER BY candle_time ASC
        """
        data = self.db.read_sql(query, params={"start": start_date, "end": end_date})

        if data is None or data.empty:
            return {"status": "no_data"}

        trades: List[Dict] = []
        position: Optional[Dict] = None

        for _, row in data.iterrows():
            features = pd.DataFrame([row])
            close = row["close_price"]

            if position is None:
                should_enter, confidence = self.evaluate_entry_conditions(strategy, features)
                if should_enter:
                    position = {
                        "entry_time":  row["candle_time"],
                        "entry_price": close,
                        "confidence":  confidence,
                        "stop_loss":   close * (1 - strategy["exit_rules"]["stop_loss"] / 100),
                        "target":      close * (1 + strategy["exit_rules"]["profit_target"] / 100),
                    }
            else:
                entry = position["entry_price"]
                exit_reason = None

                if close <= position["stop_loss"]:
                    exit_reason = "stop_loss"
                elif close >= position["target"]:
                    exit_reason = "target"
                elif "time_exit" in strategy["exit_rules"]:
                    mins_in = (row["candle_time"] - position["entry_time"]).total_seconds() / 60
                    if mins_in >= strategy["exit_rules"]["time_exit"]:
                        exit_reason = "time_exit"

                if exit_reason:
                    pnl = (close - entry) / entry * 100
                    trades.append({
                        "entry_time":  position["entry_time"],
                        "exit_time":   row["candle_time"],
                        "entry_price": entry,
                        "exit_price":  close,
                        "pnl_percent": pnl,
                        "exit_reason": exit_reason,
                    })
                    position = None

        if not trades:
            return {"status": "no_trades"}

        df = pd.DataFrame(trades)
        wins  = len(df[df["pnl_percent"] > 0])
        total = len(df)
        losses = total - wins

        win_rate      = wins / total
        avg_profit    = df[df["pnl_percent"] > 0]["pnl_percent"].mean() if wins   > 0 else 0.0
        avg_loss      = abs(df[df["pnl_percent"] <= 0]["pnl_percent"].mean()) if losses > 0 else 0.0
        profit_factor = (avg_profit * wins) / (avg_loss * losses) if losses > 0 else 0.0
        total_pnl     = df["pnl_percent"].sum()

        cumulative   = df["pnl_percent"].cumsum()
        running_max  = cumulative.expanding().max()
        max_drawdown = (running_max - cumulative).max()

        return {
            "status":         "success",
            "total_trades":   total,
            "winning_trades": wins,
            "losing_trades":  losses,
            "win_rate":       round(win_rate,      4),
            "avg_profit":     round(avg_profit,    2),
            "avg_loss":       round(avg_loss,      2),
            "profit_factor":  round(profit_factor, 2),
            "total_pnl":      round(total_pnl,     2),
            "max_drawdown":   round(max_drawdown,  2),
            "trades":         trades,
        }

    # ── Save ──────────────────────────────────────────────────────────────

    def save_strategy_to_db(self, strategy: Dict, backtest_results: Optional[Dict] = None) -> None:
        """Upsert a strategy into strategy_library."""
        sql = """
            INSERT INTO strategy_library
                (strategy_name, strategy_type, timeframe, market_regime,
                 entry_rules, exit_rules, risk_parameters,
                 backtested, backtest_results, win_rate, profit_factor, is_active)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (strategy_name) DO UPDATE
            SET backtest_results = EXCLUDED.backtest_results,
                win_rate         = EXCLUDED.win_rate,
                profit_factor    = EXCLUDED.profit_factor,
                updated_at       = CURRENT_TIMESTAMP
        """
        self.db.execute_command(sql, (
            strategy["name"],
            strategy["type"],
            strategy["timeframe"],
            strategy["market_regime"],
            json.dumps(strategy["entry_rules"]),
            json.dumps(strategy["exit_rules"]),
            json.dumps(strategy.get("risk_parameters", {})),
            backtest_results is not None,
            json.dumps(backtest_results) if backtest_results else None,
            backtest_results.get("win_rate")      if backtest_results else None,
            backtest_results.get("profit_factor") if backtest_results else None,
            True,
        ))
        logger.info(f"Strategy saved: {strategy['name']}")

    # ── Recommend ─────────────────────────────────────────────────────────

    def recommend_strategy(self, market_regime: str, time_of_day: str) -> Optional[Dict]:
        """Return best strategy for current market conditions."""
        query = """
            SELECT sl.*,
                   AVG(msp.performance_score) AS avg_performance
            FROM strategy_library sl
            LEFT JOIN model_strategy_performance msp ON sl.strategy_id = msp.strategy_id
            WHERE sl.is_active = TRUE
              AND sl.market_regime = %s
              AND (msp.time_of_day = %s OR msp.time_of_day IS NULL)
            GROUP BY sl.strategy_id
            ORDER BY sl.win_rate DESC, avg_performance DESC NULLS LAST
            LIMIT 1
        """
        result = self.db.execute_query(query, (market_regime, time_of_day))
        if not result:
            logger.warning(f"No strategy for {market_regime} / {time_of_day}")
            return None

        row = result[0]
        return {
            "strategy_id": row["strategy_id"],
            "name":        row["strategy_name"],
            "type":        row["strategy_type"],
            "win_rate":    float(row["win_rate"] or 0),
            "entry_rules": row["entry_rules"],
            "exit_rules":  row["exit_rules"],
        }


# ── Singleton ─────────────────────────────────────────────────────────────────

strategy_generator = StrategyGenerator()
