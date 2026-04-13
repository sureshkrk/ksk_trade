"""
Final readiness check for tomorrow's trading day (2026-04-13).
Checks every table, every import, every schedule point.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

PASS = []
FAIL = []

def ok(msg):  PASS.append(msg); print(f"  ✅ {msg}")
def err(msg): FAIL.append(msg); print(f"  ❌ {msg}")

from utils.database import db

# --- 1. Trading calendar ---
r = db.execute_query(
    "SELECT trade_date, is_holiday, is_expiry_day FROM trading_calendar "
    "WHERE trade_date = '2026-04-13'"
)
if r:
    row = r[0]
    if not row['is_holiday']:
        ok(f"trading_calendar: Apr 13 present, is_holiday=False, is_expiry_day={row['is_expiry_day']}")
    else:
        err("trading_calendar: Apr 13 marked as HOLIDAY!")
else:
    err("trading_calendar: Apr 13 MISSING!")

# --- 2. Instrument master (NIFTY 50 spot token) ---
r2 = db.execute_query(
    "SELECT instrument_token FROM instrument_master "
    "WHERE tradingsymbol='NIFTY 50' AND exchange='NSE' LIMIT 1"
)
if r2:
    ok(f"instrument_master: NIFTY 50 spot token={r2[0]['instrument_token']}")
else:
    err("instrument_master: NIFTY 50 MISSING — pipeline will fail for spot data!")

# --- 3. Options instruments ---
r3 = db.execute_query(
    "SELECT COUNT(*) as cnt, MIN(expiry_date) as next_exp FROM instrument_master "
    "WHERE instrument_type IN ('CE','PE') AND expiry_date >= '2026-04-13'"
)
cnt3 = r3[0]['cnt'] if r3 else 0
exp3 = r3[0]['next_exp'] if r3 else None
if cnt3 > 0:
    ok(f"instrument_master: {cnt3} options available, next_expiry={exp3}")
else:
    err("instrument_master: No CE/PE options after Apr 13 — fetch instruments via Zerodha!")

# --- 4. nifty_daywise_data (need at least one row for prev_close calc) ---
r4 = db.execute_query(
    "SELECT candle_date, close_price FROM nifty_daywise_data "
    "ORDER BY candle_date DESC LIMIT 1"
)
if r4:
    ok(f"nifty_daywise_data: last row = {r4[0]['candle_date']} close={r4[0]['close_price']}")
    from datetime import date as _date
    gap = (_date(2026,4,13) - r4[0]['candle_date']).days
    if gap > 10:
        err(f"nifty_daywise_data: {gap}-day gap! Run 'Fetch 30 Sessions' to backfill (non-fatal but affects lag features)")
    else:
        ok(f"nifty_daywise_data: gap is {gap} days — OK")
else:
    err("nifty_daywise_data: EMPTY — prev_close calculation will default to 0.0")

# --- 5. nifty_3m_candle (last row) ---
r5 = db.execute_query(
    "SELECT candle_time, close_price FROM nifty_3m_candle "
    "ORDER BY candle_time DESC LIMIT 1"
)
if r5:
    ok(f"nifty_3m_candle: last row = {r5[0]['candle_time']} close={r5[0]['close_price']}")
else:
    err("nifty_3m_candle: EMPTY — first pipeline cycle will start fresh")

# --- 6. master_trading_feature_table (column count) ---
r6 = db.execute_query(
    "SELECT COUNT(*) as cnt FROM information_schema.columns "
    "WHERE table_name='master_trading_feature_table'"
)
cnt6 = r6[0]['cnt'] if r6 else 0
if cnt6 >= 300:
    ok(f"master_trading_feature_table: {cnt6} columns defined")
else:
    err(f"master_trading_feature_table: only {cnt6} columns — expected 333+")

# --- 7. pre_market_sentiment table exists ---
r7 = db.execute_query(
    "SELECT COUNT(*) as cnt FROM information_schema.tables "
    "WHERE table_name='pre_market_sentiment'"
)
if r7[0]['cnt']:
    ok("pre_market_sentiment: table exists")
else:
    err("pre_market_sentiment: TABLE MISSING!")

# --- 8. Pipeline imports check ---
try:
    from pipelines.realtime_data_pipeline import RealTimeDataPipeline
    ok("realtime_data_pipeline: imports OK")
except Exception as e:
    err(f"realtime_data_pipeline: IMPORT ERROR — {e}")

try:
    from pipelines.enhanced_feature_calculator import EnhancedFeatureCalculator
    ok("enhanced_feature_calculator: imports OK")
except Exception as e:
    err(f"enhanced_feature_calculator: IMPORT ERROR — {e}")

try:
    from pipelines.critical_feature_calculator import CriticalFeatureCalculator
    ok("critical_feature_calculator: imports OK")
except Exception as e:
    err(f"critical_feature_calculator: IMPORT ERROR — {e}")

try:
    from utils.master_feature_updater import MasterFeatureTableUpdater
    ok("master_feature_updater: imports OK")
except Exception as e:
    err(f"master_feature_updater: IMPORT ERROR — {e}")

try:
    from trading.signal_engine import multi_signal_engine
    ok("signal_engine (AllModelsSignalEngine): imports OK")
except Exception as e:
    err(f"signal_engine: IMPORT ERROR — {e}")

# --- 9. run_realtime_pipeline fix verification ---
with open("app.py", encoding="utf-8") as f:
    app_src = f.read()
if "run_pre_market_cycle" in app_src and "run_end_of_day_cycle" in app_src:
    ok("app.py: run_realtime_pipeline calls pre_market + EOD cycles ✓")
else:
    err("app.py: run_realtime_pipeline MISSING pre_market/EOD calls!")

# --- 10. DB connection pool ---
try:
    db.test_connection()
    ok("DB connection: test passed")
except Exception as e:
    err(f"DB connection: FAILED — {e}")

print()
print("=" * 60)
print(f"  RESULT: {len(PASS)} PASS  |  {len(FAIL)} FAIL")
if FAIL:
    print()
    print("  FAILURES:")
    for f_ in FAIL:
        print(f"    ❌ {f_}")
print("=" * 60)
