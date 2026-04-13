"""Quick DB check for trading day readiness."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from utils.database import db

print("=" * 60)
print("TRADING CALENDAR (next 5 days from 2026-04-13):")
r = db.execute_query(
    "SELECT trade_date, is_holiday, is_expiry_day "
    "FROM trading_calendar WHERE trade_date >= '2026-04-13' "
    "ORDER BY trade_date LIMIT 5"
)
if r:
    for row in r:
        print(" ", row)
else:
    print("  *** NO ROWS FOUND — trading_calendar is missing April 13+ dates! ***")

print()
print("NIFTY 50 SPOT in instrument_master:")
r2 = db.execute_query(
    "SELECT instrument_token, tradingsymbol, exchange "
    "FROM instrument_master WHERE tradingsymbol = 'NIFTY 50' AND exchange = 'NSE' LIMIT 1"
)
print(" ", r2 if r2 else "*** MISSING ***")

print()
print("nifty_3m_candle columns:")
r3 = db.execute_query(
    "SELECT column_name FROM information_schema.columns "
    "WHERE table_name='nifty_3m_candle' ORDER BY ordinal_position"
)
cols = [x['column_name'] for x in r3]
print(f"  Count: {len(cols)}")
print(f"  Cols: {cols}")

print()
print("master_trading_feature_table column count:")
r4 = db.execute_query(
    "SELECT COUNT(*) as cnt FROM information_schema.columns "
    "WHERE table_name='master_trading_feature_table'"
)
print(" ", r4)

print()
print("pre_market_sentiment columns:")
r5 = db.execute_query(
    "SELECT column_name FROM information_schema.columns "
    "WHERE table_name='pre_market_sentiment' ORDER BY ordinal_position"
)
print("  Count:", len(r5), "| Cols:", [x['column_name'] for x in r5])

print()
print("nifty_daywise_data columns:")
r6 = db.execute_query(
    "SELECT column_name FROM information_schema.columns "
    "WHERE table_name='nifty_daywise_data' ORDER BY ordinal_position"
)
print("  Count:", len(r6), "| Cols:", [x['column_name'] for x in r6])

print()
print("Latest nifty_3m_candle row:")
r7 = db.execute_query(
    "SELECT candle_time, close_price FROM nifty_3m_candle "
    "ORDER BY candle_time DESC LIMIT 1"
)
print(" ", r7)

print()
print("Latest nifty_daywise_data row:")
r8 = db.execute_query(
    "SELECT candle_date, close_price FROM nifty_daywise_data "
    "ORDER BY candle_date DESC LIMIT 1"
)
print(" ", r8)

print("=" * 60)
