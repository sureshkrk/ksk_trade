"""
Insert missing trading days April 13–15, 2026 into trading_calendar.

April 13 (Mon) — expiry day (NIFTY weekly expiry moved from Good Friday Apr 10)
April 14 (Tue) — normal trading day
April 15 (Wed) — normal trading day
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from utils.database import db

rows = [
    # (trade_date, is_holiday, is_expiry_day, weekly_expiry_date, monthly_expiry_date)
    ("2026-04-13", False, True,  "2026-04-13", None),
    ("2026-04-14", False, False, None,         None),
    ("2026-04-15", False, False, None,         None),
]

for (trade_date, is_holiday, is_expiry, weekly_expiry, monthly_expiry) in rows:
    # Check if row already exists
    exists = db.execute_query(
        "SELECT 1 FROM trading_calendar WHERE trade_date = %s", (trade_date,)
    )
    if exists:
        print(f"  SKIP {trade_date} — already exists")
        continue

    db.execute_update(
        """INSERT INTO trading_calendar
             (trade_date, is_holiday, is_expiry_day)
           VALUES (%s, %s, %s)""",
        (trade_date, is_holiday, is_expiry)
    )
    print(f"  INSERTED {trade_date}: is_holiday={is_holiday}, is_expiry_day={is_expiry}")

# Verify
print()
print("Verification — calendar Apr 11–17:")
r = db.execute_query(
    "SELECT trade_date, is_holiday, is_expiry_day FROM trading_calendar "
    "WHERE trade_date BETWEEN '2026-04-11' AND '2026-04-17' ORDER BY trade_date"
)
for row in r:
    print(" ", row)
