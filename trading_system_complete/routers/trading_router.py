"""
Trading Router
==============
FastAPI router for all real-time trading API endpoints.

Mounted at:  /api/trading/*
Includes:
  GET  /api/trading/ticker          — live NIFTY snapshot
  GET  /api/trading/candles         — 1-min OHLCV candles
  GET  /api/trading/signal          — current signal
  GET  /api/trading/signal/history  — last N signals
  POST /api/trading/paper/start     — start paper trading
  POST /api/trading/paper/stop      — stop paper trading
  GET  /api/trading/paper/status    — paper engine status
  GET  /api/trading/paper/trades    — today's closed paper trades
  POST /api/trading/train           — trigger model training (async)
  GET  /api/trading/model/info      — model version + training status
"""

import asyncio
import os
import sys
import json
from datetime import datetime
from fastapi import APIRouter, BackgroundTasks
from loguru import logger

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from trading.realtime_engine  import realtime_engine
from trading.signal_engine    import signal_engine, multi_signal_engine
from trading.paper_trading_engine import paper_engine
from utils.database import db

router = APIRouter(prefix="/api/trading", tags=["trading"])

# Shared training-status dict (in-process only; fine for single worker)
_training_status = {
    "running":     False,
    "last_run":    None,
    "last_result": None,
    "progress":    "",
}

# ─────────────────────────────────────────────────────────────────────────────
# Live market data
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/ticker")
def get_ticker():
    """Current NIFTY price, change, day high/low."""
    return {"status": "success", **realtime_engine.snapshot()}


@router.get("/candles")
def get_candles(n: int = 100):
    """Last N 1-minute OHLCV candles."""
    candles = realtime_engine.get_candles(n)
    return {"status": "success", "candles": candles, "count": len(candles)}


# ─────────────────────────────────────────────────────────────────────────────
# Signal endpoints
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/signal")
def get_current_signal():
    """Get (or compute) the latest signal."""
    candles = realtime_engine.get_candles(100)
    price   = realtime_engine.current_price
    if candles and price:
        sig = multi_signal_engine.generate(candles, price)
    else:
        sig = signal_engine.get_last() or {"signal": "HOLD", "confidence": 0}
    return {"status": "success", "signal": sig}


@router.get("/signal/history")
def get_signal_history(n: int = 30):
    """Last N signals generated."""
    return {"status": "success", "signals": signal_engine.get_history(n)}


# ─────────────────────────────────────────────────────────────────────────────
# Paper trading control
# ─────────────────────────────────────────────────────────────────────────────

@router.post("/paper/start")
def start_paper():
    paper_engine.start(mode="PAPER")
    return {"status": "success", "message": "Paper trading started", "state": paper_engine.status()}


@router.post("/paper/stop")
def stop_paper():
    paper_engine.stop()
    return {"status": "success", "message": "Paper trading stopped", "state": paper_engine.status()}


@router.get("/paper/status")
def get_paper_status():
    return {"status": "success", "paper": paper_engine.status()}


# ─────────────────────────────────────────────────────────────────────────────
# Pre-live safety checklist
# ─────────────────────────────────────────────────────────────────────────────

_LOT_SIZE    = 65   # NIFTY lot size changed from 75 → 65 in 2025 (verified via Zerodha instruments)
_MARGIN_RATE = 0.20  # NIFTY futures require ~20% SPAN + exposure margin


def _run_preflight() -> dict:
    """
    Runs all four pre-live safety checks.
    Returns {"go": bool, "checks": dict}.
    Each check entry: {"passed": bool, "message": str, ...extra fields}
    """
    from utils.zerodha_client import zerodha_client
    from config.settings import config

    checks: dict = {}

    # ── 1. Zerodha session ────────────────────────────────────────────────────
    z_ok = zerodha_client.is_connected
    checks["zerodha_session"] = {
        "passed":  z_ok,
        "message": "Zerodha session active" if z_ok
                   else "Zerodha not connected — run the auto-login script first",
    }

    # ── 2. instrument_master has a valid NIFTY futures row ───────────────────
    try:
        rows = db.execute_query("""
            SELECT tradingsymbol,
                   expiry_date::text AS expiry,
                   COALESCE(exchange, 'NFO') AS exchange
            FROM instrument_master
            WHERE is_active = TRUE
              AND COALESCE(underlying, symbol, name) ILIKE 'NIFTY%'
              AND instrument_type IN ('FUT', 'FUTIDX')
              AND expiry_date >= CURRENT_DATE
            ORDER BY expiry_date ASC
            LIMIT 1
        """)
        if rows:
            checks["instrument_master"] = {
                "passed":  True,
                "message": f"Found {rows[0]['tradingsymbol']} (expiry {rows[0]['expiry']})",
                "symbol":  rows[0]["tradingsymbol"],
                "expiry":  rows[0]["expiry"],
            }
        else:
            checks["instrument_master"] = {
                "passed":  False,
                "message": "No active NIFTY FUT in instrument_master — run instruments sync",
            }
    except Exception as exc:
        checks["instrument_master"] = {"passed": False, "message": f"DB error: {exc}"}

    # ── 3. Margin sufficiency for 1 lot ───────────────────────────────────────
    if z_ok:
        try:
            price    = realtime_engine.current_price or 0.0
            required = round(price * _LOT_SIZE * _MARGIN_RATE, 0) if price else 0.0
            margins  = zerodha_client.get_margins()
            available = float(
                (margins.get("equity") or {}).get("available", {}).get("live_balance", 0)
            )
            margin_ok = (required > 0) and (available >= required)
            checks["margin_sufficiency"] = {
                "passed":       margin_ok,
                "available_rs": available,
                "required_rs":  required,
                "message": (
                    f"Sufficient margin: ₹{available:,.0f} available, ₹{required:,.0f} required"
                    if margin_ok
                    else f"Insufficient margin: ₹{available:,.0f} available, ₹{required:,.0f} required for 1 NIFTY lot"
                ),
            }
        except Exception as exc:
            checks["margin_sufficiency"] = {"passed": False, "message": f"Margin fetch failed: {exc}"}
    else:
        checks["margin_sufficiency"] = {
            "passed":  False,
            "message": "Skipped — Zerodha not connected",
        }

    # ── 4. Max daily loss guard ───────────────────────────────────────────────
    try:
        rows = db.execute_query("""
            SELECT COALESCE(SUM(pnl_points * quantity), 0) AS today_pnl
            FROM trade_execution_log
            WHERE trade_status = 'CLOSED'
              AND DATE(trade_time) = CURRENT_DATE
        """)
        today_pnl   = float((rows[0] if rows else {}).get("today_pnl", 0))
        max_loss_pct = config.trading.max_daily_loss          # e.g. 5.0 (%)
        capital      = paper_engine.initial_capital
        max_loss_rs  = round(capital * max_loss_pct / 100, 2)
        already_lost = abs(today_pnl) if today_pnl < 0 else 0.0
        remaining    = round(max_loss_rs - already_lost, 2)
        dl_ok        = remaining > 0
        checks["daily_loss_guard"] = {
            "passed":                 dl_ok,
            "today_pnl_rs":           round(today_pnl, 2),
            "max_daily_loss_rs":      max_loss_rs,
            "remaining_loss_budget_rs": remaining,
            "message": (
                f"Within loss limit — lost ₹{already_lost:,.0f} of ₹{max_loss_rs:,.0f} max"
                if dl_ok
                else f"Daily loss ceiling hit — lost ₹{already_lost:,.0f} ≥ max ₹{max_loss_rs:,.0f}"
            ),
        }
    except Exception as exc:
        checks["daily_loss_guard"] = {"passed": False, "message": f"PnL check failed: {exc}"}

    all_passed = all(c.get("passed", False) for c in checks.values())
    return {
        "go":      all_passed,
        "message": "All checks passed — safe to start live trading"
                   if all_passed else "One or more checks failed — live trading blocked",
        "checks":  checks,
    }


@router.post("/live/start")
def start_live():
    pf = _run_preflight()
    if not pf["go"]:
        return {"status": "error", "message": pf["message"], "preflight": pf}
    paper_engine.start(mode="LIVE")
    return {"status": "success", "message": "Live trading started", "state": paper_engine.status()}


@router.post("/live/stop")
def stop_live():
    paper_engine.stop()
    return {"status": "success", "message": "Live trading stopped", "state": paper_engine.status()}


@router.get("/live/status")
def get_live_status():
    st = paper_engine.status()
    return {"status": "success", "live": st, "is_live_mode": st.get("mode") == "LIVE"}


@router.get("/live/preflight")
def live_preflight():
    """
    Run all pre-live safety checks and return a structured go/no-go report.
    Checks: Zerodha session, instrument_master, margin sufficiency, daily loss guard.
    """
    return {"status": "success", **_run_preflight()}


@router.get("/paper/trades")
def get_paper_trades():
    """Today's closed paper trades."""
    return {"status": "success", "trades": paper_engine.today_trades()}


@router.get("/paper/history")
def get_paper_history(days: int = 7):
    """Historical paper trades from DB."""
    try:
        rows = db.execute_query("""
            SELECT
                DATE(trade_time)::text      AS trade_date,
                trade_direction,
                entry_price,
                exit_price,
                quantity,
                pnl_points,
                pnl_points * quantity       AS pnl_rs,
                confidence_score,
                trade_status,
                exit_reason,
                model_version,
                trade_time::text            AS opened_at,
                updated_at::text            AS closed_at
            FROM trade_execution_log
            WHERE strategy_name = 'PAPER_TRADING'
              AND DATE(trade_time) >= CURRENT_DATE - INTERVAL %s
            ORDER BY trade_time DESC
        """, (f"{days} days",))
        return {"status": "success", "trades": rows or [], "count": len(rows or [])}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@router.get("/paper/pnl-summary")
def get_paper_pnl_summary(days: int = 7):
    """Daily P&L summary for paper trades."""
    try:
        rows = db.execute_query("""
            SELECT
                DATE(trade_time)::text              AS trade_date,
                COUNT(*)                            AS total_trades,
                SUM(CASE WHEN pnl_points > 0 THEN 1 ELSE 0 END) AS wins,
                SUM(CASE WHEN pnl_points < 0 THEN 1 ELSE 0 END) AS losses,
                COALESCE(SUM(pnl_points * quantity), 0)          AS total_pnl_rs,
                COALESCE(MAX(pnl_points * quantity), 0)          AS best_trade,
                COALESCE(MIN(pnl_points * quantity), 0)          AS worst_trade
            FROM trade_execution_log
            WHERE strategy_name = 'PAPER_TRADING'
              AND trade_status   = 'CLOSED'
              AND DATE(trade_time) >= CURRENT_DATE - INTERVAL %s
            GROUP BY DATE(trade_time)
            ORDER BY trade_date DESC
        """, (f"{days} days",))
        return {"status": "success", "summary": rows or []}
    except Exception as e:
        return {"status": "error", "message": str(e)}


# ─────────────────────────────────────────────────────────────────────────────
# Model training
# ─────────────────────────────────────────────────────────────────────────────

@router.post("/train")
async def trigger_training(background_tasks: BackgroundTasks, days_back: int = 30):
    """
    Start model training in the background.
    Training uses master_trading_feature_table data for the last N days.
    Best model (by test accuracy) is saved to models/saved/best_model.pkl
    and SignalEngine hot-reloads it automatically.
    """
    if _training_status["running"]:
        return {"status": "busy", "message": "Training already in progress"}

    data_check = db.execute_query(
        "SELECT COUNT(*) AS cnt FROM master_trading_feature_table"
    )
    row_count = int((data_check[0] if data_check else {}).get("cnt", 0))
    if row_count < 200:
        return {
            "status": "error",
            "message": f"Not enough training data ({row_count} rows). Need ≥200. "
                       "Run the historical data pipeline first.",
        }

    background_tasks.add_task(_run_training, days_back)
    return {
        "status":   "started",
        "message":  f"Training started using last {days_back} days of data ({row_count} rows)",
        "rows":     row_count,
    }


def _run_training(days_back: int):
    """Background training worker."""
    _training_status["running"]  = True
    _training_status["progress"] = "Loading data..."
    _training_status["last_run"] = datetime.now().isoformat()

    try:
        import numpy as np
        from sklearn.model_selection import train_test_split
        from sklearn.preprocessing import StandardScaler
        from sklearn.metrics import f1_score
        import xgboost as xgb
        import lightgbm as lgb
        import joblib

        # ── Load data ────────────────────────────────────────────────────
        _training_status["progress"] = "Loading master feature table..."
        query = f"""
            SELECT *
            FROM master_trading_feature_table
            WHERE candle_time >= CURRENT_DATE - INTERVAL '{days_back} days'
            ORDER BY candle_time ASC
        """
        df = db.read_sql(query)

        if df.empty:
            raise ValueError("No data in master_trading_feature_table")

        # ── Create target (profitable move in next 5 candles > 0.25%) ────
        _training_status["progress"] = f"Preparing {len(df)} rows..."
        df = df.sort_values("candle_time").reset_index(drop=True)
        if "close_price" in df.columns:
            df["future_ret"] = df["close_price"].shift(-5) / df["close_price"] - 1
        else:
            # try lowercase close
            close_col = next((c for c in df.columns if "close" in c.lower()), None)
            if close_col:
                df["future_ret"] = df[close_col].shift(-5) / df[close_col] - 1
            else:
                raise ValueError("Cannot find close price column in master table")

        df["target"] = (df["future_ret"] > 0.0025).astype(int)

        # ── Select numeric features ───────────────────────────────────────
        exclude = {
            "candle_time", "trade_outcome", "pnl_points", "target",
            "future_ret", "prediction_correct", "error_type",
        }
        num_cols = [
            c for c in df.select_dtypes(include=[np.number]).columns
            if c not in exclude
        ]
        df[num_cols] = df[num_cols].fillna(df[num_cols].median())
        df = df.dropna(subset=["target"])

        X = df[num_cols].values
        y = df["target"].values

        logger.info(f"Training: {X.shape[0]} samples × {X.shape[1]} features, "
                    f"target balance {np.bincount(y)}")

        # ── Split (time-based) ────────────────────────────────────────────
        split      = int(len(X) * 0.8)
        X_tr, X_te = X[:split], X[split:]
        y_tr, y_te = y[:split], y[split:]

        scaler  = StandardScaler()
        X_tr_s  = scaler.fit_transform(X_tr)
        X_te_s  = scaler.transform(X_te)

        # ── Train XGBoost ─────────────────────────────────────────────────
        _training_status["progress"] = "Training XGBoost..."
        xgb_m = xgb.XGBClassifier(
            n_estimators=300, max_depth=6, learning_rate=0.05,
            subsample=0.8, colsample_bytree=0.8, min_child_weight=3,
            use_label_encoder=False, eval_metric="logloss",
            random_state=42, verbosity=0,
        )
        xgb_m.fit(X_tr_s, y_tr, eval_set=[(X_te_s, y_te)], verbose=False)
        xgb_f1 = f1_score(y_te, xgb_m.predict(X_te_s))

        # ── Train LightGBM ────────────────────────────────────────────────
        _training_status["progress"] = "Training LightGBM..."
        lgb_m = lgb.LGBMClassifier(
            n_estimators=300, max_depth=6, learning_rate=0.05,
            subsample=0.8, colsample_bytree=0.8, min_child_samples=20,
            random_state=42, verbose=-1,
        )
        lgb_m.fit(
            X_tr_s, y_tr,
            eval_set=[(X_te_s, y_te)],
            callbacks=[lgb.early_stopping(30, verbose=False)],
        )
        lgb_f1 = f1_score(y_te, lgb_m.predict(X_te_s))

        # ── Pick best ────────────────────────────────────────────────────
        best_model, best_f1, best_name = (
            (xgb_m, xgb_f1, "XGBoost")
            if xgb_f1 >= lgb_f1
            else (lgb_m, lgb_f1, "LightGBM")
        )

        _training_status["progress"] = f"Saving {best_name} (F1={best_f1:.4f})..."

        # ── Save ─────────────────────────────────────────────────────────
        save_dir = os.path.join(
            os.path.dirname(__file__), "..", "models", "saved"
        )
        os.makedirs(save_dir, exist_ok=True)

        joblib.dump(best_model, os.path.join(save_dir, "best_model.pkl"))
        joblib.dump(scaler,     os.path.join(save_dir, "scaler.pkl"))
        with open(os.path.join(save_dir, "feature_cols.json"), "w") as f:
            json.dump(num_cols, f)
        mv = f"{best_name}_F1-{best_f1:.4f}_{datetime.now().strftime('%Y%m%d_%H%M')}"
        with open(os.path.join(save_dir, "model_version.txt"), "w") as f:
            f.write(mv)

        # ── Log to DB ────────────────────────────────────────────────────
        try:
            db.execute_update("""
                INSERT INTO model_versioning_log
                    (model_name, version, training_date, accuracy, f1_score, is_active)
                VALUES (%s, %s, NOW(), %s, %s, TRUE)
                ON CONFLICT DO NOTHING
            """, (best_name, mv, float(best_f1), float(best_f1)))
        except Exception:
            pass

        # ── Hot-reload in SignalEngine ────────────────────────────────────
        signal_engine.reload_model()

        result = {
            "best_model":  best_name,
            "f1_score":    round(best_f1, 4),
            "xgb_f1":      round(xgb_f1, 4),
            "lgb_f1":      round(lgb_f1, 4),
            "n_rows":      int(X.shape[0]),
            "n_features":  int(X.shape[1]),
            "model_version": mv,
        }
        _training_status["last_result"] = result
        _training_status["progress"]    = f"Done — {best_name} F1={best_f1:.4f}"
        logger.info(f"Training complete: {result}")

    except Exception as e:
        _training_status["progress"]    = f"ERROR: {e}"
        _training_status["last_result"] = {"error": str(e)}
        logger.error(f"Training failed: {e}")
    finally:
        _training_status["running"] = False


@router.get("/model/info")
def get_model_info():
    """Model version, training status, and signal engine state."""
    return {
        "status":          "success",
        "signal_engine":   signal_engine.model_info(),
        "training_status": dict(_training_status),
    }


# ─────────────────────────────────────────────────────────────────────────────
# One-click Daily Initialisation
# ─────────────────────────────────────────────────────────────────────────────

@router.post("/daily-init")
async def daily_init(background_tasks: BackgroundTasks):
    """
    Run every step needed to be trade-ready in a single click:

      1. Reload Zerodha client (picks up fresh access token from .env)
      2. Ensure RealtimeEngine is running
      3. Refresh paper engine capital from Zerodha margins (or DB)
      4. Reload ML model from disk (picks up any overnight retraining)
      5. If no ML model exists AND enough DB data → trigger training in background
      6. Start paper engine if not already active

    Returns a structured report of every step's outcome.
    """
    report = []

    def step(name: str, ok: bool, detail: str = ""):
        report.append({"step": name, "ok": ok, "detail": detail})

    # ── 1. Zerodha client reload ──────────────────────────────────────────
    try:
        from utils.zerodha_client import zerodha_client
        zerodha_client._reload_from_config()
        if zerodha_client.is_connected:
            profile = zerodha_client.get_profile()
            user_name = (profile or {}).get("user_name", zerodha_client._kite.api_key if zerodha_client._kite else "?")
            step("Zerodha", True, f"Connected — {user_name}")
        elif zerodha_client.is_configured:
            step("Zerodha", False,
                 "Configured but no access token. Open Zerodha Login panel and activate.")
        else:
            step("Zerodha", False,
                 "Not configured. Enter API credentials in the Zerodha panel.")
    except Exception as e:
        step("Zerodha", False, str(e))

    # ── 2. RealtimeEngine ────────────────────────────────────────────────
    try:
        if not realtime_engine.is_running:
            realtime_engine.start()
        step("RealtimeEngine", True,
             f"Running — price ₹{realtime_engine.current_price or '?'}"
             f" (source: {realtime_engine.data_source})")
    except Exception as e:
        step("RealtimeEngine", False, str(e))

    # ── 3. Refresh paper capital from Zerodha (or DB) ────────────────────
    try:
        paper_engine._load_capital()
        step("Capital", True, f"₹{paper_engine.capital:,.0f} loaded")
    except Exception as e:
        step("Capital", False, str(e))

    # ── 4. Reload ML model ───────────────────────────────────────────────
    try:
        signal_engine.reload_model()
        info = signal_engine.model_info()
        if info["model_loaded"]:
            step("ML Model", True, f"Loaded — version {info['version']}")
        else:
            step("ML Model", False, "No saved model found")
        # Also reload all-model engine
        try:
            from trading.signal_engine import multi_signal_engine
            multi_signal_engine.reload_all()
        except Exception:
            pass
    except Exception as e:
        step("ML Model", False, str(e))

    # ── 5. Auto-train if model still missing and data exists ─────────────
    model_ok = signal_engine.model_info()["model_loaded"]
    if not model_ok and not _training_status["running"]:
        try:
            data_check = db.execute_query(
                "SELECT COUNT(*) AS cnt FROM master_trading_feature_table"
            )
            row_count = int((data_check[0] if data_check else {}).get("cnt", 0))
            if row_count >= 200:
                background_tasks.add_task(_run_training, 30)
                step("Auto-Train", True,
                     f"Training queued ({row_count} rows). Will hot-reload when done.")
            else:
                step("Auto-Train", False,
                     f"Skipped — only {row_count} rows (need ≥200). "
                     "Run historical data pipeline first.")
        except Exception as e:
            step("Auto-Train", False, str(e))
    elif model_ok:
        step("Auto-Train", True, "Skipped — model already loaded")
    else:
        step("Auto-Train", False, "Skipped — training already in progress")

    # ── 6. Start paper engine ────────────────────────────────────────────
    try:
        if not paper_engine.is_active:
            paper_engine.start()
            step("PaperEngine", True, f"Started — capital ₹{paper_engine.capital:,.0f}")
        else:
            step("PaperEngine", True, f"Already running — capital ₹{paper_engine.capital:,.0f}")
    except Exception as e:
        step("PaperEngine", False, str(e))

    all_ok = all(r["ok"] for r in report)
    summary = f"{sum(r['ok'] for r in report)}/{len(report)} steps successful"

    return {
        "status":  "ready" if all_ok else "partial",
        "summary": summary,
        "steps":   report,
    }
