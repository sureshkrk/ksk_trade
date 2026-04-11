# TRADING SYSTEM — OPERATIONS GUIDE
**NIFTY Options | FastAPI + PostgreSQL + Zerodha KiteConnect**
**Dashboard: http://localhost:8000**

---

## EVERY DAY — DO THIS IN ORDER

### Step 1 — Terminal (9:00–9:14 AM IST)
```powershell
# 1. Activate venv
cd C:\Users\USER\OneDrive\Desktop\TRADING_SYSTEM_PRODUCTION
.venv\Scripts\Activate.ps1

# 2. Get fresh Zerodha access token (expires daily at midnight)
cd trading_system_complete
python scripts/zerodha_auto_login.py

# 3. Start the app (if not already running)
python app.py
```

### Step 2 — Browser: http://localhost:8000 (9:00–9:14 AM IST)

| Order | Page | Button | What it does |
|---|---|---|---|
| 1 | **Paper Trading** tab | **🚀 Make Trade-Ready (1-Click)** | Reloads Zerodha token, starts live price feed, loads ML model, sets capital |
| 2 | **Dashboard** tab → Pipeline Control | **▶ Start** (under "Real-Time Data") | Starts 3-min cycle: fills nifty_3m_candle + master_trading_feature_table every 3 min, pre_market_sentiment at 09:15, nifty_daywise_data at 15:31 |
| 3 | **Paper Trading** tab | **▶ Start Paper Trading** | Starts paper trading engine |

### Step 3 — Wait for "Make Trade-Ready" to show all ✅
| Check | Expected result |
|---|---|
| Zerodha | ✅ Connected — your user name |
| RealtimeEngine | ✅ Running — price ₹XXXXX |
| Capital | ✅ ₹X,XX,XXX loaded |
| ML Model | ✅ Loaded — version X |

If any check shows ❌ — fix it before starting paper trading (see Troubleshooting below).

### End of Day (optional, after 15:31 IST)
- `nifty_daywise_data` fills automatically at 15:31 IST — no action needed.
- After 5:00 PM: manually insert FII/DII data into DB (see `data/DB_GUIDE.md`).

---

## WEEKLY TASKS

| When | Action |
|---|---|
| Every Monday | Verify trading calendar has next week's expiry dates marked |
| Every Friday EOD | Click **Check Health** on Dashboard → verify `master_table_rows` is growing |
| When model accuracy drops < 60% | Click **Train on 30 Sessions** to retrain |

---

## MONTHLY TASKS

| Task | Where |
|---|---|
| Add next month's trading calendar rows | DB — see `data/DB_GUIDE.md` Monthly section |
| Refresh instrument_master | Dashboard → Historical Data → Fetch 30 Sessions |

---

## FIRST-TIME SETUP (already done — for reference only)

```powershell
# 1. Create DB and apply schema
createdb -U postgres trading_db
psql -U postgres -d trading_db -f sql/COMPLETE_TRADING_SYSTEM_SCHEMA.sql
psql -U postgres -d trading_db -f sql/fix_trigger.sql

# 2. Fill 30 days of historical training data
python scripts/populate_training_data.py --no-zerodha --days 30

# 3. Train initial ML model
# Dashboard → Train on 30 Sessions
```

---

## SYSTEM ARCHITECTURE

```
Zerodha API (KiteConnect)
    |
    +-- realtime_data_pipeline.py  (every 3 min during market hours)
    |       fills: nifty_3m_candle (all 70 cols)
    |               master_trading_feature_table (333 cols)
    |       fills: pre_market_sentiment (once at 09:15)
    |       fills: nifty_daywise_data (once at 15:31)
    |
    +-- historical_data_pipeline.py  (one-time / manual refresh)
    |       fills: nifty_3m_candle, nifty_daywise_data, instrument_master,
    |               trading_calendar, nifty_sr_actuals, nifty_metrics_daily,
    |               pre_market_sentiment
    |
    v
master_trading_feature_table (333 columns)  ← DB trigger auto-calculates on every INSERT
    |
    v
model_trainer.py  →  models/saved/best_model.pkl
    |
    v
Paper Trading  →  Live Trading (confidence-gated)
    |
    v
trade_execution_log  →  prediction_failure_analyzer.py  →  model retraining
```

---

## KEY FILES

| File | Purpose |
|---|---|
| `app.py` | FastAPI app — start this to run the system |
| `.env` | All secrets: DB password, Zerodha keys, API tokens |
| `config/settings.py` | Reads .env, all configuration |
| `pipelines/realtime_data_pipeline.py` | Live 3-min data + pre-market + EOD |
| `pipelines/historical_data_pipeline.py` | 30-day historical backfill |
| `pipelines/critical_feature_calculator.py` | Pivot points, Fibonacci, gap analysis |
| `pipelines/enhanced_feature_calculator.py` | S/R, max pain, institutional activity |
| `utils/master_feature_updater.py` | Batch-update master table features |
| `models/model_trainer.py` | Train RF/XGBoost/LGB |
| `models/multi_model_trainer.py` | Ensemble training |
| `models/adaptive_model_trainer.py` | Auto-retrain on drift |
| `trading/intelligent_trade_executor.py` | Trade execution (paper + live) |
| `strategies/strategy_generator.py` | 17 strategy signals |
| `scripts/zerodha_auto_login.py` | Get fresh daily access token |
| `scripts/populate_training_data.py` | Fill all DB tables from Zerodha |
| `sql/COMPLETE_TRADING_SYSTEM_SCHEMA.sql` | Full DB schema (75 tables) |
| `sql/fix_trigger.sql` | master_trading_feature_table trigger |
| `data/DB_GUIDE.md` | **Database reference — all manual SQL, table list, column names** |

---

## ENVIRONMENT (.env) — KEY SETTINGS

```bash
# Database
DB_HOST=localhost
DB_PORT=5432
DB_NAME=trading_db
DB_USER=postgres
DB_PASSWORD=kskraju

# Zerodha (update token daily via zerodha_auto_login.py)
ZERODHA_API_KEY=z9mcqlnfg1hjd2mt
ZERODHA_API_SECRET=<your_secret>
ZERODHA_USER_ID=PBF816
ZERODHA_ACCESS_TOKEN=<refreshed_daily>

# Trading mode — keep PAPER until model accuracy > 65%
TRADING_MODE=PAPER
MODEL_CONFIDENCE_THRESHOLD=0.75
```

---

## DASHBOARD BUTTON REFERENCE

### Dashboard → Pipeline Control

| Section | Button | What it does |
|---|---|---|
| DATA PIPELINES | **▶ Start** (Real-Time Data) | Starts 3-min live ingestion |
| DATA PIPELINES | **■ Stop** (Real-Time Data) | Stops live ingestion |
| DATA PIPELINES | **Fetch 30 Sessions** | Downloads 30 days history from Zerodha |
| DATA PIPELINES | **Fetch Today's Levels** | Chrome → Google → S/R predictions |
| DATA PIPELINES | **Run Feature Calc** | Recomputes features on historical rows |
| ML PIPELINE | **Train on 30 Sessions** | Trains RF + XGBoost + LightGBM |
| ML PIPELINE | **▶ Start Paper Trade** | Starts paper engine |
| ML PIPELINE | **Start Live** | Live trading (confidence-gated, needs confirmation) |
| SYSTEM | **Check Health** | Checks row counts, model state, readiness |
| SYSTEM | **Run Maintenance** | Manual nightly maintenance |

### Paper Trading Tab

| Button | What it does |
|---|---|
| **🚀 Make Trade-Ready (1-Click)** | Reloads Zerodha + price feed + ML model + capital in one click |
| **Configure Zerodha** | Expand to enter API credentials or paste access token |
| **Open Zerodha Login** | Opens Zerodha login page in browser |
| **Activate** | Completes session with request_token from redirect URL |
| **Set Token** | Shortcut: paste access token directly |
| **▶ Start Paper Trading** | Starts paper engine |
| **■ Stop & Square-Off** | Stops paper engine, closes open positions |

---

## GOING FROM PAPER TO LIVE TRADING

**Minimum prerequisites before enabling live:**
- Minimum 20 paper trades completed
- Win rate > 55%
- No streak of > 5 consecutive losses
- Max drawdown < 15%
- Model accuracy consistently > 65%

**Steps:**
1. Set `.env` → `TRADING_MODE=LIVE`
2. Set `.env` → `ENABLE_LIVE_TRADING=true`
3. Recommended confidence threshold: 75–80%
4. Dashboard → set "Min Confidence %" → click **Start Live**

**Risk levels:**
| Level | Min Confidence | Max Risk/Trade | Max Daily Loss |
|---|---|---|---|
| Conservative | 80% | 1% | 3% |
| Moderate | 75% | 2% | 5% |
| Aggressive | 65% | 3% | 8% |

---

## TROUBLESHOOTING

### "Make Trade-Ready" shows ❌ Zerodha
→ Access token expired. Run `python scripts/zerodha_auto_login.py` in terminal, then retry.
→ OR: Paper Trading tab → Configure Zerodha → paste fresh access token → Set Token.

### "Make Trade-Ready" shows ❌ ML Model
→ No trained model saved yet. Dashboard → **Train on 30 Sessions**.
→ If that fails: need ≥ 200 rows in master table → run **Fetch 30 Sessions** first.

### Real-Time pipeline not filling nifty_3m_candle
→ Zerodha token missing. Restart pipeline after running `zerodha_auto_login.py`.
→ Market may be closed (pipeline checks `is_market_open()` before each cycle — normal).

### PostgreSQL connection error
```powershell
psql -U postgres -d trading_db -c "SELECT 1;"
# If Postgres is not running:
net start postgresql-x64-16
```

### Features not calculating in master_trading_feature_table
```sql
-- Check trigger is active
SELECT tgname, tgenabled FROM pg_trigger
WHERE tgrelid = 'master_trading_feature_table'::regclass;
-- tgenabled should = 'O'

-- If missing:
\i sql/fix_trigger.sql
```

### Model accuracy < 50%
→ Need more diverse training data (more market conditions / sessions).
→ Try: `python models/adaptive_model_trainer.py`
→ Check: `SELECT * FROM vw_feature_quality;`

### Chrome automation (S/R level fetch) fails
→ Set `LLM_BROWSER_HEADLESS=false` in `.env` to see what Chrome is doing.
→ Ensure Chrome is installed and not blocked by antivirus.

---

## 17 ACTIVE STRATEGIES

| ID | Strategy | Type | Min Confidence |
|---|---|---|---|
| 1 | Momentum Breakout | INTRADAY | 70% |
| 2 | Mean Reversion | INTRADAY | 65% |
| 3 | Trend Following | SWING | 70% |
| 7 | Opening Range Breakout | INTRADAY | 72% |
| 8 | VWAP Trend Following | INTRADAY | 68% |
| 9 | Moving Average Crossover | SWING | 65% |
| 10 | Supertrend Strategy | INTRADAY | 70% |
| 11 | VWAP Mean Reversion | INTRADAY | 65% |
| 12 | Bollinger Band Reversal | SWING | 68% |
| 13 | RSI Mean Reversion | INTRADAY | 70% |
| 14 | Support Resistance Bounce | INTRADAY | 72% |
| 15 | PCR OI Strategy | OPTIONS | 75% |
| 16 | Options OI Buildup | OPTIONS | 72% |
| 17 | Gamma Scalping | OPTIONS | 78% |
| 18 | Market Regime Adaptive | ALGO | 70% |
| 19 | Volatility Expansion Breakout | ALGO | 73% |
| 20 | Liquidity Sweep Strategy | SMART_MONEY | 75% |

Strategy selection is automatic via `models/intelligent_model_selector.py`
based on current market regime, time of day, and signal confidence.
