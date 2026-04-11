"""
Manual Data Router
==================
All API endpoints for the Manual Data tab:
- Table status checks (what's empty / filled today)
- Auto-fill triggers (run auto_daily_data.py logic inline)
- Manual form submission (pre-market, FII/DII, capital, events)
- News feed (NSE RSS + Yahoo Finance headlines)
- Upcoming events auto-fetch and auto-save
"""

import os
import sys
import time
import asyncio
import requests
from datetime import date, datetime, timedelta
from typing import Optional

from fastapi import APIRouter, BackgroundTasks
from loguru import logger

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.database import db

router = APIRouter(prefix="/api/manual", tags=["manual-data"])

# ─────────────────────────────────────────────────────────────
# HELPERS
# ─────────────────────────────────────────────────────────────

def _q(sql: str, params=None):
    """Quick DB query helper."""
    try:
        return db.execute_query(sql, params or [])
    except Exception as e:
        logger.error(f"DB query failed: {e} | SQL: {sql[:120]}")
        return []


def _ex(sql: str, params=None):
    """Execute (insert/update) helper."""
    try:
        db.execute_query(sql, params or [])
        return True
    except Exception as e:
        logger.error(f"DB execute failed: {e}")
        return False


# ─────────────────────────────────────────────────────────────
# 1. TABLE STATUS  — which tables have today's data
# ─────────────────────────────────────────────────────────────

@router.get("/status")
async def get_table_status():
    """
    Returns fill status for all 11 manual tables.
    Red = missing required data, Yellow = partial, Green = complete.
    """
    today = date.today().isoformat()

    def has_row(table: str, date_col: str, d: str = today) -> bool:
        r = _q(f"SELECT 1 FROM {table} WHERE {date_col}::date = %s LIMIT 1", [d])
        return bool(r)

    def count_rows(table: str) -> int:
        r = _q(f"SELECT COUNT(*) as c FROM {table}")
        return int(r[0]["c"]) if r else 0

    def days_ahead_count(table: str, date_col: str, days: int = 7) -> int:
        r = _q(f"""
            SELECT COUNT(*) as c FROM {table}
            WHERE {date_col}::date BETWEEN CURRENT_DATE AND CURRENT_DATE + INTERVAL '{days} days'
        """)
        return int(r[0]["c"]) if r else 0

    pre_market_today  = has_row("pre_market_sentiment", "trade_date")
    fii_dii_today     = has_row("fii_dii_data_daily", "trade_date")
    # trading_calendar: check if current month has rows
    cal_this_month    = _q("SELECT COUNT(*) c FROM trading_calendar WHERE DATE_TRUNC('month',trade_date)=DATE_TRUNC('month',CURRENT_DATE)")
    cal_ok            = int(cal_this_month[0]["c"]) > 15 if cal_this_month else False

    user_ok           = _q("SELECT 1 FROM user_master WHERE user_name NOT LIKE '%Your%' LIMIT 1")
    account_ok        = _q("SELECT 1 FROM trading_account_master WHERE broker_client_id NOT IN ('YOUR_ZERODHA_CLIENT_ID','') LIMIT 1")
    risk_profile_ok   = count_rows("user_risk_profiles") > 0
    risk_config_ok    = count_rows("risk_management_config") > 0

    corp_events_count = days_ahead_count("nifty_corporate_events", "event_date", 30)
    macro_ahead       = days_ahead_count("budget_and_macro_events", "event_date", 30)
    global_ahead      = days_ahead_count("global_market_events", "event_date", 30)

    billing_count     = _q("SELECT COUNT(*) c FROM subscription_and_billing WHERE DATE_TRUNC('month',billing_date)=DATE_TRUNC('month',CURRENT_DATE)")
    billing_ok        = int(billing_count[0]["c"]) > 0 if billing_count else False

    capital_count     = count_rows("capital_and_fund_flow")

    return {
        "today": today,
        "tables": [
            # DAILY CRITICAL
            {
                "name": "Pre-Market Sentiment",
                "table": "pre_market_sentiment",
                "status": "green" if pre_market_today else "red",
                "message": "Today's data present" if pre_market_today else "MISSING — Fill before 9:15 AM",
                "priority": "critical",
                "action": "auto_fill_daily"
            },
            {
                "name": "FII / DII Data",
                "table": "fii_dii_data_daily",
                "status": "green" if fii_dii_today else "red",
                "message": "Today's data present" if fii_dii_today else "MISSING — Fill after 5 PM",
                "priority": "critical",
                "action": "auto_fill_daily"
            },
            # SETUP
            {
                "name": "User Account",
                "table": "user_master",
                "status": "green" if user_ok else "red",
                "message": "Profile complete" if user_ok else "Set your name, email, capital",
                "priority": "setup",
                "action": "open_user_form"
            },
            {
                "name": "Zerodha Account",
                "table": "trading_account_master",
                "status": "green" if account_ok else "yellow",
                "message": "Account linked" if account_ok else "Add Zerodha Client ID (needed for live trading)",
                "priority": "setup",
                "action": "open_account_form"
            },
            {
                "name": "Risk Profile",
                "table": "user_risk_profiles",
                "status": "green" if risk_profile_ok else "red",
                "message": "Risk rules active" if risk_profile_ok else "Set max risk per trade",
                "priority": "setup",
                "action": "open_risk_form"
            },
            {
                "name": "Risk Config",
                "table": "risk_management_config",
                "status": "green" if risk_config_ok else "red",
                "message": "Rules configured" if risk_config_ok else "Configure daily loss limits",
                "priority": "setup",
                "action": "open_risk_form"
            },
            {
                "name": "Trading Calendar",
                "table": "trading_calendar",
                "status": "green" if cal_ok else "yellow",
                "message": "Calendar loaded" if cal_ok else "Run Initial Setup to generate calendar",
                "priority": "monthly",
                "action": "fill_calendar"
            },
            # EVENTS
            {
                "name": "Corporate Events",
                "table": "nifty_corporate_events",
                "status": "green" if corp_events_count > 0 else "yellow",
                "message": f"{corp_events_count} events in next 30 days" if corp_events_count else "No upcoming corporate events loaded",
                "priority": "weekly",
                "action": "auto_fill_events"
            },
            {
                "name": "Macro / Budget Events",
                "table": "budget_and_macro_events",
                "status": "green" if macro_ahead > 0 else "yellow",
                "message": f"{macro_ahead} events in next 30 days" if macro_ahead else "Add RBI, CPI, Budget dates",
                "priority": "weekly",
                "action": "auto_fill_events"
            },
            {
                "name": "Global Market Events",
                "table": "global_market_events",
                "status": "green" if global_ahead > 0 else "yellow",
                "message": f"{global_ahead} events in next 30 days" if global_ahead else "Add US Fed, global events",
                "priority": "weekly",
                "action": "auto_fill_events"
            },
            {
                "name": "Subscriptions / Billing",
                "table": "subscription_and_billing",
                "status": "green" if billing_ok else "yellow",
                "message": "This month logged" if billing_ok else "Log trading costs for this month",
                "priority": "monthly",
                "action": "open_billing_form"
            },
        ]
    }


# ─────────────────────────────────────────────────────────────
# 2. AUTO-FILL DAILY  (pre_market_sentiment + fii_dii)
# ─────────────────────────────────────────────────────────────

def _do_auto_fill_daily(target_date: str):
    """Sync worker: fetch market data from Yahoo Finance + NSE and insert."""
    from scripts.auto_daily_data import (
        fill_pre_market_sentiment, fill_fii_dii_data, get_db_connection
    )
    import psycopg2
    from datetime import date as _date

    d = _date.fromisoformat(target_date)
    try:
        conn = get_db_connection()
        conn.autocommit = False
        fill_pre_market_sentiment(conn, d)
        time.sleep(2)
        fill_fii_dii_data(conn, d)
        conn.commit()
        conn.close()
        return {"status": "success", "message": f"Auto-filled pre-market + FII/DII for {target_date}"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@router.post("/auto-fill-daily")
async def auto_fill_daily(background_tasks: BackgroundTasks, target_date: Optional[str] = None):
    """Trigger auto-fill of pre_market_sentiment + fii_dii_data_daily."""
    d = target_date or date.today().isoformat()
    background_tasks.add_task(_do_auto_fill_daily, d)
    return {"status": "started", "message": f"Fetching market data for {d} in background..."}


# ─────────────────────────────────────────────────────────────
# 3. MANUAL FORM SAVES
# ─────────────────────────────────────────────────────────────

@router.post("/save-pre-market")
async def save_pre_market(data: dict):
    """Save pre_market_sentiment row (from manual form)."""
    required = ["trade_date", "sgx_nifty", "pre_open_trend"]
    missing  = [f for f in required if not data.get(f)]
    if missing:
        return {"status": "error", "missing_fields": missing,
                "message": f"Required fields missing: {', '.join(missing)}"}

    ok = _ex("""
        INSERT INTO pre_market_sentiment
            (trade_date, sgx_nifty, sgx_return, gap_up_down_points, gap_up_down_percent,
             pre_open_trend, news_sentiment_score, fii_net_position, dii_net_position,
             predicted_open_price, predicted_trend)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (trade_date) DO UPDATE SET
            sgx_nifty            = EXCLUDED.sgx_nifty,
            sgx_return           = EXCLUDED.sgx_return,
            gap_up_down_points   = EXCLUDED.gap_up_down_points,
            gap_up_down_percent  = EXCLUDED.gap_up_down_percent,
            pre_open_trend       = EXCLUDED.pre_open_trend,
            news_sentiment_score = EXCLUDED.news_sentiment_score,
            fii_net_position     = EXCLUDED.fii_net_position,
            dii_net_position     = EXCLUDED.dii_net_position,
            predicted_open_price = EXCLUDED.predicted_open_price,
            predicted_trend      = EXCLUDED.predicted_trend
    """, [
        data["trade_date"],
        data.get("sgx_nifty"),   data.get("sgx_return", 0),
        data.get("gap_points", 0), data.get("gap_pct", 0),
        data["pre_open_trend"],  data.get("sentiment_score", 5),
        data.get("fii_net", 0),  data.get("dii_net", 0),
        data.get("predicted_open"), data.get("predicted_trend", "NEUTRAL")
    ])
    return {"status": "success" if ok else "error",
            "message": "Pre-market data saved" if ok else "DB insert failed"}


@router.post("/save-fii-dii")
async def save_fii_dii(data: dict):
    """Save fii_dii_data_daily row (manual override)."""
    required = ["trade_date", "fii_buy", "fii_sell", "dii_buy", "dii_sell"]
    missing  = [f for f in required if data.get(f) is None]
    if missing:
        return {"status": "error", "missing_fields": missing,
                "message": f"Required: {', '.join(missing)}"}

    net = float(data["fii_buy"]) - float(data["fii_sell"]) + float(data["dii_buy"]) - float(data["dii_sell"])
    ok = _ex("""
        INSERT INTO fii_dii_data_daily (trade_date, fii_buy, fii_sell, dii_buy, dii_sell, net_flow)
        VALUES (%s,%s,%s,%s,%s,%s)
        ON CONFLICT (trade_date) DO UPDATE SET
            fii_buy=EXCLUDED.fii_buy, fii_sell=EXCLUDED.fii_sell,
            dii_buy=EXCLUDED.dii_buy, dii_sell=EXCLUDED.dii_sell,
            net_flow=EXCLUDED.net_flow
    """, [data["trade_date"], data["fii_buy"], data["fii_sell"],
          data["dii_buy"], data["dii_sell"], net])
    return {"status": "success" if ok else "error",
            "message": f"FII/DII saved (net: ₹{net:,.0f} Cr)" if ok else "DB insert failed"}


@router.post("/save-corporate-event")
async def save_corporate_event(data: dict):
    required = ["symbol", "event_type", "event_date"]
    missing  = [f for f in required if not data.get(f)]
    if missing:
        return {"status": "error", "missing_fields": missing,
                "message": f"Required: {', '.join(missing)}"}
    ok = _ex("""
        INSERT INTO nifty_corporate_events (symbol, event_type, event_date, impact, description)
        VALUES (%s,%s,%s,%s,%s)
        ON CONFLICT DO NOTHING
    """, [data["symbol"], data["event_type"], data["event_date"],
          data.get("impact", "MEDIUM"), data.get("description", "")])
    return {"status": "success" if ok else "error",
            "message": "Corporate event saved" if ok else "DB insert failed"}


@router.post("/save-macro-event")
async def save_macro_event(data: dict):
    required = ["event_date", "event_name", "event_type", "impact_level"]
    missing  = [f for f in required if not data.get(f)]
    if missing:
        return {"status": "error", "missing_fields": missing,
                "message": f"Required: {', '.join(missing)}"}
    ok = _ex("""
        INSERT INTO budget_and_macro_events
            (event_date, event_name, event_type, impact_level, previous_value, consensus_estimate)
        VALUES (%s,%s,%s,%s,%s,%s)
        ON CONFLICT DO NOTHING
    """, [data["event_date"], data["event_name"], data["event_type"],
          data["impact_level"], data.get("previous_value"), data.get("consensus_estimate")])
    return {"status": "success" if ok else "error",
            "message": "Macro event saved" if ok else "DB insert failed"}


@router.post("/save-global-event")
async def save_global_event(data: dict):
    required = ["event_date", "event_name", "country"]
    missing  = [f for f in required if not data.get(f)]
    if missing:
        return {"status": "error", "missing_fields": missing,
                "message": f"Required: {', '.join(missing)}"}
    ok = _ex("""
        INSERT INTO global_market_events (event_date, event_name, country, impact_on_india, description)
        VALUES (%s,%s,%s,%s,%s)
        ON CONFLICT DO NOTHING
    """, [data["event_date"], data["event_name"], data["country"],
          data.get("impact_on_india", "MEDIUM"), data.get("description", "")])
    return {"status": "success" if ok else "error",
            "message": "Global event saved" if ok else "DB insert failed"}


@router.post("/save-capital-flow")
async def save_capital_flow(data: dict):
    required = ["transaction_type", "amount"]
    missing  = [f for f in required if not data.get(f)]
    if missing:
        return {"status": "error", "missing_fields": missing}
    ok = _ex("""
        INSERT INTO capital_and_fund_flow (user_id, account_id, transaction_type, amount, notes)
        VALUES (1, 1, %s, %s, %s)
    """, [data["transaction_type"], data["amount"], data.get("notes", "")])
    return {"status": "success" if ok else "error",
            "message": "Capital flow recorded" if ok else "DB insert failed"}


# ─────────────────────────────────────────────────────────────
# 4. UPCOMING EVENTS (from DB for calendar widget)
# ─────────────────────────────────────────────────────────────

@router.get("/upcoming-events")
async def get_upcoming_events(days: int = 14):
    """Get all upcoming events from DB for the next N days."""
    macro = _q("""
        SELECT event_date::text as date, event_name as title,
               event_type as category, impact_level as severity, 'MACRO' as source
        FROM budget_and_macro_events
        WHERE event_date BETWEEN CURRENT_DATE AND CURRENT_DATE + INTERVAL %s
        ORDER BY event_date
    """, [f"{days} days"])

    global_ev = _q("""
        SELECT event_date::text as date, event_name as title,
               country as category, impact_on_india as severity, 'GLOBAL' as source
        FROM global_market_events
        WHERE event_date BETWEEN CURRENT_DATE AND CURRENT_DATE + INTERVAL %s
        ORDER BY event_date
    """, [f"{days} days"])

    corp = _q("""
        SELECT event_date::text as date,
               symbol || ' — ' || event_type as title,
               event_type as category, impact as severity, 'CORP' as source
        FROM nifty_corporate_events
        WHERE event_date BETWEEN CURRENT_DATE AND CURRENT_DATE + INTERVAL %s
        ORDER BY event_date
    """, [f"{days} days"])

    cal = _q("""
        SELECT trade_date::text as date,
               CASE WHEN expiry_type='MONTHLY' THEN 'Monthly Expiry'
                    WHEN expiry_type='WEEKLY' THEN 'Weekly Expiry'
                    ELSE holiday_name END as title,
               CASE WHEN is_holiday THEN 'HOLIDAY' ELSE expiry_type END as category,
               'CRITICAL' as severity, 'CALENDAR' as source
        FROM trading_calendar
        WHERE trade_date BETWEEN CURRENT_DATE AND CURRENT_DATE + INTERVAL %s
          AND (is_expiry_day = TRUE OR is_holiday = TRUE)
        ORDER BY trade_date
    """, [f"{days} days"])

    events = (macro or []) + (global_ev or []) + (corp or []) + (cal or [])
    events.sort(key=lambda x: x.get("date", ""))
    return {"status": "success", "events": events, "count": len(events)}


# ─────────────────────────────────────────────────────────────
# 5. NEWS FEED — NSE headlines + Yahoo Finance RSS
# ─────────────────────────────────────────────────────────────

def _fetch_yahoo_rss() -> list:
    """Fetch NIFTY/India market news from Yahoo Finance RSS — no API key needed."""
    feeds = [
        ("https://feeds.finance.yahoo.com/rss/2.0/headline?s=^NSEI&region=IN&lang=en-IN",
         "Yahoo Finance India"),
        ("https://feeds.finance.yahoo.com/rss/2.0/headline?s=^BSESN&region=IN&lang=en-IN",
         "Yahoo Finance BSE"),
    ]
    articles = []
    for url, src in feeds:
        try:
            resp = requests.get(url, timeout=8, headers={"User-Agent": "Mozilla/5.0"})
            if resp.status_code == 200:
                import xml.etree.ElementTree as ET
                root = ET.fromstring(resp.text)
                for item in root.findall(".//item")[:8]:
                    title = item.findtext("title", "")
                    link  = item.findtext("link", "#")
                    pubdate = item.findtext("pubDate", "")
                    articles.append({"title": title, "link": link,
                                     "published": pubdate, "source": src,
                                     "sentiment": _score_headline(title)})
        except Exception as e:
            logger.debug(f"RSS feed {src} failed: {e}")
    return articles


def _fetch_nse_corp_actions() -> list:
    """Fetch upcoming NSE corporate actions and store in DB."""
    events = []
    try:
        session = requests.Session()
        session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
            "Accept": "application/json",
            "Referer": "https://www.nseindia.com/",
        })
        # Warm up session
        session.get("https://www.nseindia.com", timeout=8)
        time.sleep(0.5)

        resp = session.get(
            "https://www.nseindia.com/api/corporates-corporateActions?index=equities",
            timeout=10
        )
        if resp.status_code == 200:
            data = resp.json()
            for row in (data.get("data") or [])[:20]:
                symbol   = row.get("symbol", "")
                purpose  = row.get("purpose", "")
                ex_date  = row.get("exDate", "") or row.get("ex_date", "")
                if symbol and ex_date:
                    events.append({
                        "symbol": symbol,
                        "event_type": _classify_corp_action(purpose),
                        "event_date": ex_date,
                        "impact": "HIGH" if symbol in _nifty50_top() else "MEDIUM",
                        "description": purpose,
                        "source": "NSE"
                    })
    except Exception as e:
        logger.debug(f"NSE corp actions fetch failed: {e}")
    return events


def _classify_corp_action(purpose: str) -> str:
    p = (purpose or "").upper()
    if "DIVIDEND" in p:      return "DIVIDEND"
    if "SPLIT" in p:         return "STOCK_SPLIT"
    if "BONUS" in p:         return "BONUS"
    if "RESULT" in p or "QUARTERLY" in p: return "EARNINGS"
    if "AGM" in p:           return "AGM"
    if "RIGHT" in p:         return "RIGHTS_ISSUE"
    return "OTHER"


def _score_headline(title: str) -> str:
    """Simple keyword-based sentiment scoring."""
    t = title.lower()
    bull = ["gain", "rise", "surge", "jump", "bull", "up", "high", "record",
            "strong", "growth", "positive", "rally", "buy"]
    bear = ["fall", "drop", "crash", "bear", "down", "low", "weak", "sell",
            "loss", "decline", "negative", "fear", "cut"]
    b = sum(1 for w in bull if w in t)
    s = sum(1 for w in bear if w in t)
    if b > s:   return "BULLISH"
    if s > b:   return "BEARISH"
    return "NEUTRAL"


def _nifty50_top() -> set:
    return {
        "RELIANCE", "TCS", "HDFCBANK", "INFY", "ICICIBANK",
        "KOTAKBANK", "SBIN", "BHARTIARTL", "ITC", "BAJFINANCE",
        "HINDUNILVR", "AXISBANK", "LT", "HCLTECH", "WIPRO",
        "MARUTI", "SUNPHARMA", "TATAMOTORS", "NESTLEIND", "TITAN"
    }


@router.get("/news-feed")
async def get_news_feed():
    """Get latest NIFTY-related news from Yahoo Finance RSS."""
    articles = _fetch_yahoo_rss()
    # Sort by sentiment priority: BEARISH first (traders care most)
    articles.sort(key=lambda x: ["BEARISH", "BULLISH", "NEUTRAL"].index(x.get("sentiment", "NEUTRAL")))
    return {"status": "success", "articles": articles, "count": len(articles),
            "fetched_at": datetime.now().isoformat()}


# ─────────────────────────────────────────────────────────────
# 6. AUTO-FILL EVENTS from NSE  (corporate + macro)
# ─────────────────────────────────────────────────────────────

@router.post("/auto-fill-events")
async def auto_fill_events(background_tasks: BackgroundTasks):
    """
    Fetch upcoming corporate events from NSE API and save to DB.
    Non-destructive — uses ON CONFLICT DO NOTHING.
    """
    def _worker():
        events = _fetch_nse_corp_actions()
        saved  = 0
        for ev in events:
            try:
                ok = _ex("""
                    INSERT INTO nifty_corporate_events
                        (symbol, event_type, event_date, impact, description)
                    VALUES (%s,%s,%s,%s,%s)
                    ON CONFLICT DO NOTHING
                """, [ev["symbol"], ev["event_type"], ev["event_date"],
                      ev["impact"], ev["description"]])
                if ok:
                    saved += 1
            except Exception as e:
                logger.debug(f"Corp event insert skipped: {e}")
        logger.info(f"Auto-fill events: {saved}/{len(events)} corporate actions saved")

    background_tasks.add_task(_worker)
    return {"status": "started",
            "message": "Fetching NSE corporate actions in background..."}


# ─────────────────────────────────────────────────────────────
# 7. PRE-FILLED FORM DATA (for populating edit forms)
# ─────────────────────────────────────────────────────────────

@router.get("/form-data/pre-market")
async def get_premarket_form_data():
    """Get today's pre-market data for the edit form."""
    r = _q("SELECT * FROM pre_market_sentiment WHERE trade_date = CURRENT_DATE LIMIT 1")
    if r:
        row = dict(r[0])
        for k, v in row.items():
            if hasattr(v, "isoformat"):
                row[k] = v.isoformat()
        return {"status": "found", "data": row}
    return {"status": "empty", "data": {}}


@router.get("/form-data/fii-dii")
async def get_fiidii_form_data():
    """Get today's FII/DII data for the edit form."""
    r = _q("SELECT * FROM fii_dii_data_daily WHERE trade_date = CURRENT_DATE LIMIT 1")
    if r:
        row = dict(r[0])
        for k, v in row.items():
            if hasattr(v, "isoformat"):
                row[k] = v.isoformat()
        return {"status": "found", "data": row}
    return {"status": "empty", "data": {}}


@router.get("/form-data/user")
async def get_user_form_data():
    """Get current user master data."""
    r = _q("SELECT user_id, user_name, email, mobile_number, risk_profile, default_capital, max_drawdown_limit FROM user_master WHERE user_id=1 LIMIT 1")
    if r:
        row = dict(r[0])
        return {"status": "found", "data": row}
    return {"status": "empty", "data": {}}


@router.post("/save-user")
async def save_user(data: dict):
    required = ["user_name", "email"]
    missing  = [f for f in required if not data.get(f)]
    if missing:
        return {"status": "error", "missing_fields": missing,
                "message": f"Required: {', '.join(missing)}"}
    ok = _ex("""
        UPDATE user_master SET
            user_name=%s, email=%s, mobile_number=%s,
            risk_profile=%s, default_capital=%s, max_drawdown_limit=%s,
            updated_at=NOW()
        WHERE user_id=1
    """, [data["user_name"], data["email"], data.get("mobile_number",""),
          data.get("risk_profile","MODERATE"),
          data.get("default_capital", 500000),
          data.get("max_drawdown_limit", 10)])
    return {"status": "success" if ok else "error",
            "message": "User profile updated" if ok else "Update failed"}


@router.get("/history/pre-market")
async def get_premarket_history(days: int = 7):
    rows = _q("""
        SELECT trade_date::text, sgx_nifty, gap_up_down_points, gap_up_down_percent,
               pre_open_trend, news_sentiment_score
        FROM pre_market_sentiment
        ORDER BY trade_date DESC LIMIT %s
    """, [days])
    return {"status": "success", "rows": rows or []}


@router.get("/history/fii-dii")
async def get_fiidii_history(days: int = 7):
    rows = _q("""
        SELECT trade_date::text, fii_buy, fii_sell,
               (fii_buy - fii_sell) as fii_net,
               dii_buy, dii_sell,
               (dii_buy - dii_sell) as dii_net,
               net_flow
        FROM fii_dii_data_daily
        ORDER BY trade_date DESC LIMIT %s
    """, [days])
    return {"status": "success", "rows": rows or []}


@router.post("/save-risk-config")
async def save_risk_config(data: dict):
    """Upsert risk management rules — UPDATE existing row or INSERT new one."""
    rule_name = data.get("rule_name", "Default Rules")
    params = [
        data.get("max_risk_per_trade_percent", 2.0),
        data.get("max_daily_loss_percent", 5.0),
        data.get("max_open_positions", 5),
        data.get("min_r_r_ratio", 1.5),
        rule_name,
    ]
    # Try update first
    updated = _ex("""
        UPDATE risk_management_config SET
            max_risk_per_trade_percent = %s,
            max_daily_loss_percent     = %s,
            max_open_positions         = %s,
            kill_switch_drawdown_percent = %s,
            updated_at                 = NOW()
        WHERE rule_name = %s
    """, params)
    if not updated:
        # No existing row — insert one
        _ex("""
            INSERT INTO risk_management_config
                (rule_name, max_risk_per_trade_percent, max_daily_loss_percent,
                 max_open_positions, kill_switch_drawdown_percent)
            VALUES (%s,%s,%s,%s,%s)
        """, [
            rule_name,
            data.get("max_risk_per_trade_percent", 2.0),
            data.get("max_daily_loss_percent", 5.0),
            data.get("max_open_positions", 5),
            data.get("min_r_r_ratio", 1.5),
        ])
    return {"status": "success", "message": "Risk rules updated"}
