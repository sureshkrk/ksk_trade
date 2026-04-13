"""Check trading calendar gaps and DB health."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from utils.database import db

print("=== Calendar around April 13 ===")
r = db.execute_query(
    "SELECT trade_date, is_holiday, is_expiry_day "
    "FROM trading_calendar WHERE trade_date BETWEEN '2026-04-10' AND '2026-04-20' "
    "ORDER BY trade_date"
)
for row in r:
    print(" ", row)

print()
print("=== All calendar entries (count) ===")
r2 = db.execute_query("SELECT COUNT(*) as cnt FROM trading_calendar")
print(" Total rows:", r2[0]['cnt'])

r3 = db.execute_query(
    "SELECT MIN(trade_date) as min_d, MAX(trade_date) as max_d FROM trading_calendar"
)
print(" Date range:", r3)

print()
print("=== nifty_daywise_data row count and date range ===")
r4 = db.execute_query(
    "SELECT COUNT(*) as cnt, MIN(candle_date) as min_d, MAX(candle_date) as max_d FROM nifty_daywise_data"
)
print(" ", r4)

print()
print("=== nifty_3m_candle row count and date range ===")
r5 = db.execute_query(
    "SELECT COUNT(*) as cnt, MIN(DATE(candle_time)) as min_d, MAX(DATE(candle_time)) as max_d FROM nifty_3m_candle"
)
print(" ", r5)

print()
print("=== pre_market_sentiment date range ===")
r6 = db.execute_query(
    "SELECT COUNT(*) as cnt, MIN(trade_date) as min_d, MAX(trade_date) as max_d FROM pre_market_sentiment"
)
print(" ", r6)

print()
print("=== master_trading_feature_table row count ===")
r7 = db.execute_query("SELECT COUNT(*) as cnt FROM master_trading_feature_table")
print(" ", r7)

print()
print("=== Check Nifty futures/options availability ===")
r8 = db.execute_query(
    "SELECT COUNT(*) as cnt, MIN(expiry_date) as next_expiry FROM instrument_master "
    "WHERE instrument_type IN ('CE','PE') AND expiry_date >= '2026-04-13'"
)
print(" Options count / next expiry:", r8)
