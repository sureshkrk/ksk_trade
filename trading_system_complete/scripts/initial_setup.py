"""
INITIAL SETUP WIZARD
====================
Run this ONCE before starting the trading system.
Fills 5 critical tables with your personal details and auto-generates trading calendar.

Usage:
    python scripts/initial_setup.py

Tables filled:
    1. user_master             - Your name, email, capital
    2. trading_account_master  - Your Zerodha client ID
    3. user_risk_profiles      - Risk tolerance settings
    4. risk_management_config  - Trade risk rules
    5. trading_calendar        - Full year (all trading days + NSE holidays)
"""

import sys
import os

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import psycopg2
from datetime import date, timedelta
from dotenv import load_dotenv

load_dotenv()


# ─── NSE HOLIDAYS 2025-2026 ────────────────────────────────────────────────
# Source: NSE India official holiday list
# Update this list at the start of each year
NSE_HOLIDAYS = {
    # 2025
    date(2025, 1, 26): "Republic Day",
    date(2025, 2, 26): "Mahashivratri",
    date(2025, 3, 14): "Holi",
    date(2025, 3, 31): "Id-ul-Fitr",
    date(2025, 4, 14): "Dr. Baba Saheb Ambedkar Jayanti",
    date(2025, 4, 18): "Good Friday",
    date(2025, 5, 1):  "Maharashtra Day",
    date(2025, 8, 15): "Independence Day",
    date(2025, 8, 27): "Ganesh Chaturthi",
    date(2025, 10, 2): "Gandhi Jayanti",
    date(2025, 10, 2): "Dussehra",
    date(2025, 10, 24): "Diwali (Laxmi Pujan)",
    date(2025, 10, 25): "Diwali (Balipratipada)",
    date(2025, 11, 5):  "Prakash Gurpurb",
    date(2025, 12, 25): "Christmas",
    # 2026
    date(2026, 1, 26): "Republic Day",
    date(2026, 3, 20): "Holi",
    date(2026, 4, 3):  "Good Friday",
    date(2026, 4, 14): "Dr. Baba Saheb Ambedkar Jayanti",
    date(2026, 4, 30): "Id-ul-Fitr",
    date(2026, 5, 1):  "Maharashtra Day",
    date(2026, 8, 15): "Independence Day",
    date(2026, 10, 2): "Gandhi Jayanti",
    date(2026, 11, 13): "Diwali (Laxmi Pujan)",
    date(2026, 12, 25): "Christmas",
}


def get_db_connection():
    return psycopg2.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=os.getenv("DB_PORT", "5432"),
        dbname=os.getenv("DB_NAME", "trading_db"),
        user=os.getenv("DB_USER", "postgres"),
        password=os.getenv("DB_PASSWORD", ""),
    )


def prompt(label, default=None, required=True):
    """Prompt user for input with a default value."""
    suffix = f" [{default}]" if default is not None else ""
    while True:
        val = input(f"  {label}{suffix}: ").strip()
        if val == "" and default is not None:
            return default
        if val == "" and required:
            print(f"  ⚠  This field is required.")
            continue
        return val if val else default


def prompt_float(label, default):
    while True:
        val = prompt(label, default)
        try:
            return float(val)
        except ValueError:
            print("  ⚠  Enter a number (e.g. 500000)")


def prompt_int(label, default):
    while True:
        val = prompt(label, default)
        try:
            return int(val)
        except ValueError:
            print("  ⚠  Enter a whole number (e.g. 5)")


# ─── STEP 1: user_master ───────────────────────────────────────────────────
def setup_user(cur):
    print("\n" + "─" * 60)
    print("STEP 1 / 5 — YOUR USER ACCOUNT (user_master)")
    print("─" * 60)

    # Check if already filled (non-placeholder)
    cur.execute("SELECT user_id, user_name, email FROM user_master WHERE user_id = 1")
    row = cur.fetchone()
    if row and row[1] and "Your" not in row[1]:
        print(f"  Already filled: {row[1]} ({row[2]})")
        update = input("  Update? (y/N): ").strip().lower()
        if update != "y":
            return row[0]

    name   = prompt("Full Name (your real name)")
    email  = prompt("Email address")
    mobile = prompt("Mobile number (10 digits)", "9999999999")
    risk   = prompt("Risk level", "MODERATE",
                    required=False)  # CONSERVATIVE / MODERATE / AGGRESSIVE
    risk   = risk.upper() if risk else "MODERATE"
    capital = prompt_float("Trading capital (INR)", 500000)
    max_dd  = prompt_float("Max drawdown limit % (e.g. 10 for 10%)", 10.0)

    cur.execute("""
        UPDATE user_master
        SET user_name = %s, email = %s, mobile_number = %s,
            risk_profile = %s, default_capital = %s,
            max_drawdown_limit = %s, user_status = 'ACTIVE',
            is_algo_enabled = TRUE, is_paper_trading = TRUE,
            updated_at = NOW()
        WHERE user_id = 1
    """, (name, email, mobile, risk, capital, max_dd))

    print(f"  ✓ user_master updated for: {name}")
    return 1


# ─── STEP 2: trading_account_master ────────────────────────────────────────
def setup_account(cur, user_id):
    print("\n" + "─" * 60)
    print("STEP 2 / 5 — ZERODHA ACCOUNT (trading_account_master)")
    print("─" * 60)
    print("  (You can skip this now and fill later when you get Zerodha API keys)")

    cur.execute("SELECT account_id, broker_client_id FROM trading_account_master WHERE user_id = %s LIMIT 1", (user_id,))
    row = cur.fetchone()

    skip = input("  Do you have your Zerodha Client ID? (Y/n): ").strip().lower()
    if skip == "n":
        print("  ⚡ Skipped. Fill later: UPDATE trading_account_master SET broker_client_id='XXXX' WHERE user_id=1;")
        return

    client_id  = prompt("Zerodha Client ID (e.g. AB1234)")
    api_key    = prompt("Zerodha API Key (leave blank if not yet)", "", required=False)
    account_name = prompt("Account label", "Zerodha Main", required=False)

    if row:
        cur.execute("""
            UPDATE trading_account_master
            SET broker_client_id = %s, api_key = %s, account_name = %s,
                broker_name = 'ZERODHA', is_active = TRUE
            WHERE account_id = %s
        """, (client_id, api_key or None, account_name, row[0]))
    else:
        cur.execute("""
            INSERT INTO trading_account_master
                (user_id, account_name, broker_name, broker_client_id, api_key, account_type, is_active)
            VALUES (%s, %s, 'ZERODHA', %s, %s, 'TRADING', TRUE)
        """, (user_id, account_name, client_id, api_key or None))

    print(f"  ✓ trading_account_master updated: {client_id}")


# ─── STEP 3: user_risk_profiles ────────────────────────────────────────────
def setup_risk_profile(cur, user_id):
    print("\n" + "─" * 60)
    print("STEP 3 / 5 — RISK PROFILE (user_risk_profiles)")
    print("─" * 60)
    print("  Defaults shown are sensible starting points for most traders.")

    capital      = prompt_float("Trading capital (INR)", 500000)
    risk_pct     = prompt_float("Max risk per trade % (e.g. 2 = 2%)", 2.0)
    max_drawdown = prompt_float("Max drawdown % before pause (e.g. 10)", 10.0)
    max_pos      = prompt_int("Max open positions at once", 5)
    risk_level   = prompt("Risk level", "MODERATE", required=False).upper() or "MODERATE"

    cur.execute("""
        INSERT INTO user_risk_profiles
            (user_id, risk_level, max_capital, max_risk_per_trade_pct,
             max_drawdown_allowed, max_open_positions, risk_score)
        VALUES (%s, %s, %s, %s, %s, %s, 50)
        ON CONFLICT (user_id) DO UPDATE
            SET risk_level = EXCLUDED.risk_level,
                max_capital = EXCLUDED.max_capital,
                max_risk_per_trade_pct = EXCLUDED.max_risk_per_trade_pct,
                max_drawdown_allowed = EXCLUDED.max_drawdown_allowed,
                max_open_positions = EXCLUDED.max_open_positions
    """, (user_id, risk_level, capital, risk_pct, max_drawdown, max_pos))

    print(f"  ✓ user_risk_profiles set: {risk_pct}% risk/trade, {max_drawdown}% max drawdown, {max_pos} max positions")


# ─── STEP 4: risk_management_config ────────────────────────────────────────
def setup_risk_config(cur, user_id):
    print("\n" + "─" * 60)
    print("STEP 4 / 5 — RISK MANAGEMENT RULES (risk_management_config)")
    print("─" * 60)

    risk_pct     = prompt_float("Max risk per trade % (same as above, e.g. 2)", 2.0)
    daily_loss   = prompt_float("Stop trading if daily loss > % (e.g. 5)", 5.0)
    max_pos      = prompt_int("Max open positions", 5)
    min_conf     = prompt_float("Min model confidence to allow trade (e.g. 70)", 70.0)
    min_rr       = prompt_float("Min Risk:Reward ratio (e.g. 1.5 means 1:1.5)", 1.5)

    cur.execute("""
        INSERT INTO risk_management_config
            (user_id, rule_name, max_risk_per_trade_percent, max_daily_loss_percent,
             max_open_positions, min_confidence_to_trade, min_r_r_ratio)
        VALUES (%s, 'Default Rules', %s, %s, %s, %s, %s)
        ON CONFLICT DO NOTHING
    """, (user_id, risk_pct, daily_loss, max_pos, min_conf, min_rr))

    # Update if already exists
    cur.execute("""
        UPDATE risk_management_config
        SET max_risk_per_trade_percent = %s,
            max_daily_loss_percent = %s,
            max_open_positions = %s,
            min_confidence_to_trade = %s,
            min_r_r_ratio = %s
        WHERE rule_name = 'Default Rules'
    """, (risk_pct, daily_loss, max_pos, min_conf, min_rr))

    print(f"  ✓ risk_management_config set: {risk_pct}% risk, {daily_loss}% daily loss limit, {min_conf}% min confidence")


# ─── STEP 5: trading_calendar ──────────────────────────────────────────────
def setup_trading_calendar(cur):
    print("\n" + "─" * 60)
    print("STEP 5 / 5 — TRADING CALENDAR (trading_calendar)")
    print("─" * 60)

    # Check existing rows
    cur.execute("SELECT COUNT(*) FROM trading_calendar")
    existing = cur.fetchone()[0]
    if existing > 0:
        print(f"  Already has {existing} rows.")
        regenerate = input("  Re-generate for 2025 + 2026? (y/N): ").strip().lower()
        if regenerate != "y":
            print("  Skipped.")
            return

    print("  Generating all trading days for 2025 and 2026...")

    inserted = 0
    start = date(2025, 1, 1)
    end   = date(2026, 12, 31)

    current = start
    while current <= end:
        # Skip weekends (Saturday=5, Sunday=6)
        if current.weekday() >= 5:
            current += timedelta(days=1)
            continue

        is_holiday = current in NSE_HOLIDAYS
        holiday_name = NSE_HOLIDAYS.get(current)

        # Determine if it's an expiry day
        # Weekly expiry: every Thursday
        # Monthly expiry: last Thursday of month
        is_weekly_expiry = (current.weekday() == 3) and not is_holiday  # Thursday
        is_monthly_expiry = False
        if is_weekly_expiry:
            # Check if it's the last Thursday of the month
            next_thursday = current + timedelta(days=7)
            if next_thursday.month != current.month:
                is_monthly_expiry = True

        expiry_type = None
        if is_monthly_expiry:
            expiry_type = "MONTHLY"
        elif is_weekly_expiry:
            expiry_type = "WEEKLY"

        cur.execute("""
            INSERT INTO trading_calendar
                (trade_date, is_trading_day, is_holiday, is_expiry_day, expiry_type,
                 market_open_time, market_close_time, pre_open_start, pre_open_end, holiday_name)
            VALUES (%s, %s, %s, %s, %s,
                    CASE WHEN %s THEN NULL ELSE '09:15:00'::time END,
                    CASE WHEN %s THEN NULL ELSE '15:30:00'::time END,
                    CASE WHEN %s THEN NULL ELSE '09:00:00'::time END,
                    CASE WHEN %s THEN NULL ELSE '09:08:00'::time END,
                    %s)
            ON CONFLICT (trade_date) DO NOTHING
        """, (
            current,
            not is_holiday,   # is_trading_day
            is_holiday,
            is_weekly_expiry or is_monthly_expiry,
            expiry_type,
            is_holiday, is_holiday, is_holiday, is_holiday,  # CASE WHEN conditions
            holiday_name,
        ))
        inserted += 1
        current += timedelta(days=1)

    print(f"  ✓ trading_calendar: {inserted} rows inserted (2025-01-01 to 2026-12-31)")
    print(f"  ✓ {len(NSE_HOLIDAYS)} holidays marked, weekly+monthly expiries auto-set (every Thursday)")


# ─── MAIN ──────────────────────────────────────────────────────────────────
def main():
    print("\n" + "=" * 60)
    print("  TRADING SYSTEM — INITIAL SETUP WIZARD")
    print("=" * 60)
    print("  This fills your personal details into the database.")
    print("  You only need to run this ONCE.")
    print("=" * 60)

    try:
        conn = get_db_connection()
        conn.autocommit = False
        cur = conn.cursor()

        user_id = setup_user(cur)
        setup_account(cur, user_id)
        setup_risk_profile(cur, user_id)
        setup_risk_config(cur, user_id)
        setup_trading_calendar(cur)

        conn.commit()
        cur.close()
        conn.close()

        print("\n" + "=" * 60)
        print("  ✓ SETUP COMPLETE!")
        print("=" * 60)
        print("""
  NEXT STEPS:
  ─────────────────────────────────────────────────────────
  1. Add Zerodha API keys to .env file:
       ZERODHA_API_KEY=your_key
       ZERODHA_API_SECRET=your_secret
       ZERODHA_USER_ID=your_client_id

  2. Start the app:
       python app.py

  3. Open dashboard: http://localhost:8000
       → Click "Fetch 30 Sessions" to get historical data
       → Click "Run Feature Calc" to calculate features
       → Click "Train on 30 Sessions" to train ML model

  4. For daily data (pre-market + FII/DII), run at 9 AM:
       python scripts/auto_daily_data.py
       (Or it auto-runs if you start: python scripts/daily_nifty_job.py)
  ─────────────────────────────────────────────────────────
""")

    except psycopg2.Error as e:
        print(f"\n  ✗ Database error: {e}")
        print("  Check your .env file has correct DB_PASSWORD")
        sys.exit(1)
    except KeyboardInterrupt:
        print("\n\n  Setup cancelled.")
        sys.exit(0)


if __name__ == "__main__":
    main()
