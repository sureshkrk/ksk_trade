"""
Trading Application - Web Interface
Professional Dashboard with Live Updates

Run: python app.py
Then open: http://localhost:8000
"""

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request, HTTPException, BackgroundTasks
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, JSONResponse
import uvicorn
from typing import List
import asyncio
import json
from datetime import datetime, timedelta, time as dtime
from decimal import Decimal
import sys
import os

# Add current directory to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from utils.database import db
from utils.zerodha_client import zerodha_client
from config.settings import config
from loguru import logger

# Import routers
try:
    from routers.nifty_endpoints import router as nifty_router
except ImportError as e:
    logger.warning(f"Could not import NIFTY router: {e}")
    nifty_router = None

try:
    from routers.manual_data_router import router as manual_data_router
except ImportError as e:
    logger.warning(f"Could not import manual data router: {e}")
    manual_data_router = None

try:
    from routers.trading_router import router as trading_router
    from trading.realtime_engine import realtime_engine
    from trading.signal_engine import signal_engine, multi_signal_engine
    from trading.paper_trading_engine import paper_engine
except ImportError as e:
    logger.warning(f"Could not import trading modules: {e}")
    trading_router = realtime_engine = signal_engine = paper_engine = None

try:
    from routers.zerodha_router import router as zerodha_router
except ImportError as e:
    logger.warning(f"Could not import Zerodha router: {e}")
    zerodha_router = None

# Initialize FastAPI app
app = FastAPI(title="Trading Dashboard", version="1.0.0")

# Include routers
if nifty_router:
    app.include_router(nifty_router)
    logger.info("NIFTY endpoints router included")

if manual_data_router:
    app.include_router(manual_data_router)
    logger.info("Manual data router included")

if trading_router:
    app.include_router(trading_router)
    logger.info("Trading router included")

if zerodha_router:
    app.include_router(zerodha_router)
    logger.info("Zerodha router included")

# Mount static files and templates
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

# WebSocket connection manager
class ConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        self.active_connections.remove(websocket)

    async def broadcast(self, message: dict):
        for connection in self.active_connections:
            try:
                await connection.send_json(message)
            except:
                pass

manager = ConnectionManager()


def _json_safe_record(row):
    """Convert DB row values to JSON-safe primitives (handles Decimal NaN/Infinity)."""
    out = {}
    for key, value in dict(row).items():
        if isinstance(value, Decimal):
            out[key] = float(value) if value.is_finite() else None
        elif hasattr(value, "isoformat"):
            out[key] = value.isoformat()
        else:
            out[key] = value
    return out

# Global variables for pipeline control
pipeline_status = {
    'realtime': False,
    'paper_trading': False,
    'live_trading': False,
    'data_collection': False
}

# ============================================================================
# WEB ROUTES (Pages)
# ============================================================================

@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    """Main dashboard page"""
    return templates.TemplateResponse("dashboard.html", {
        "request": request,
        "title": "Trading Dashboard"
    })

@app.get("/accounts", response_class=HTMLResponse)
async def accounts_page(request: Request):
    """Account management page"""
    return templates.TemplateResponse("accounts.html", {
        "request": request,
        "title": "Account Management"
    })

@app.get("/strategies", response_class=HTMLResponse)
async def strategies_page(request: Request):
    """Strategy management page"""
    return templates.TemplateResponse("strategies.html", {
        "request": request,
        "title": "Strategies"
    })

@app.get("/portfolio", response_class=HTMLResponse)
async def portfolio_page(request: Request):
    """Portfolio & P&L page"""
    return templates.TemplateResponse("portfolio.html", {
        "request": request,
        "title": "Portfolio & P&L"
    })

@app.get("/trades", response_class=HTMLResponse)
async def trades_page(request: Request):
    """Trade history page"""
    return templates.TemplateResponse("trades.html", {
        "request": request,
        "title": "Trade History"
    })

@app.get("/charts", response_class=HTMLResponse)
async def charts_page(request: Request):
    """Live charts page"""
    return templates.TemplateResponse("charts.html", {
        "request": request,
        "title": "Live Charts"
    })

@app.get("/manual-data", response_class=HTMLResponse)
async def manual_data_page(request: Request):
    """Market Intelligence & Manual Data entry page"""
    return templates.TemplateResponse("manual_data.html", {
        "request": request,
        "title": "Market Intelligence"
    })

@app.get("/paper-trading", response_class=HTMLResponse)
async def paper_trading_page(request: Request):
    """Paper Trading Terminal page"""
    return templates.TemplateResponse("paper_trading.html", {
        "request": request,
        "title": "Paper Trading Terminal"
    })

# ============================================================================
# API ROUTES (Data)
# ============================================================================

@app.get("/api/stats")
async def get_stats():
    """Get dashboard statistics"""
    try:
        from trading.paper_trading_engine import paper_engine

        # ── Live stats straight from the in-memory paper engine ──────────
        pe = paper_engine.status()
        closed_today  = pe.get("closed_today", 0)   # int count
        open_count    = pe.get("open_count", 0)
        realized_pnl  = pe.get("realized_pnl", 0.0)
        unrealized_pnl = pe.get("unrealized_pnl", 0.0)
        total_pnl     = pe.get("total_pnl", 0.0)

        # Win rate from today's closed positions list (accurate, rupee-based)
        closed_list   = pe.get("open_positions", [])  # open_positions key holds open list
        # Re-fetch today's trades for win/loss split
        today_trades  = paper_engine.today_trades()
        winning_trades = sum(1 for t in today_trades if t.get("pnl", 0) > 0)
        losing_trades  = sum(1 for t in today_trades if t.get("pnl", 0) < 0)
        total_closed   = len(today_trades)
        win_rate = round((winning_trades / total_closed) * 100, 2) if total_closed else 0.0

        # Account balance from DB (not time-sensitive)
        balance_result = None
        try:
            balance_result = db.execute_query(
                "SELECT margin_available FROM trading_account_master "
                "ORDER BY account_id DESC LIMIT 1"
            )
        except Exception:
            pass

        return {
            "total_trades":    total_closed,
            "winning_trades":  winning_trades,
            "losing_trades":   losing_trades,
            "win_rate":        win_rate,
            "total_pnl":       round(total_pnl, 2),
            "realized_pnl":    round(realized_pnl, 2),
            "unrealized_pnl":  round(unrealized_pnl, 2),
            "avg_pnl":         round(realized_pnl / total_closed, 2) if total_closed else 0.0,
            "open_positions":  open_count,
            "margin_available": float(balance_result[0].get('margin_available') or 0) if balance_result else 0,
            "margin_used": 0.0,
            "status": "success"
        }
    except Exception as e:
        logger.error(f"Error getting stats: {e}")
        return {"status": "error", "message": str(e)}

@app.get("/api/recent-trades")
async def get_recent_trades():
    """Get recent trades"""
    try:
        query = """
            SELECT 
                trade_id,
                trade_time,
                strategy_name,
                trade_direction,
                option_type,
                strike_price,
                entry_price,
                exit_price,
                quantity,
                pnl_points,
                trade_status,
                exit_reason
            FROM trade_execution_log
            ORDER BY trade_time DESC
            LIMIT 10
        """
        trades = db.execute_query(query)
        
        return {
            "trades": trades,
            "status": "success"
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}
@app.get("/api/corporate-events")
async def get_corporate_events():
    """Get upcoming corporate events"""
    try:
        query = """
            SELECT 
                event_id,
                event_date,
                symbol,
                event_type,
                description,
                dividend_amount,
                source,
                created_at
            FROM nifty_corporate_events
            WHERE event_date >= CURRENT_DATE
            ORDER BY event_date ASC, symbol ASC
            LIMIT 100
        """
        events = db.execute_query(query)
        events = [_json_safe_record(e) for e in events]
        
        return {
            "events": events,
            "status": "success"
        }
    except Exception as e:
        logger.error(f"Error fetching corporate events: {e}")
        return {"status": "error", "message": str(e)}
@app.get("/api/open-positions")
async def get_open_positions():
    """Get current open positions"""
    try:
        query = """
            SELECT 
                tel.trade_id,
                tel.trade_time,
                tel.strategy_name,
                tel.trade_direction,
                tel.option_type,
                tel.strike_price,
                tel.entry_price,
                tel.quantity,
                tel.sl_price,
                tel.target_price,
                im.tradingsymbol
            FROM trade_execution_log tel
            LEFT JOIN instrument_master im 
                ON tel.strike_price = im.strike_price 
                AND tel.option_type = im.option_type
            WHERE tel.trade_status = 'OPEN'
            ORDER BY tel.trade_time DESC
        """
        positions = db.execute_query(query)
        
        return {
            "positions": positions,
            "status": "success"
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}

@app.get("/api/market-data")
async def get_market_data():
    """Get latest market data"""
    try:
        query = """
            SELECT 
                candle_time,
                close_price,
                volume,
                rsi_14,
                vix_index,
                pcr
            FROM master_trading_feature_table
            ORDER BY candle_time DESC
            LIMIT 1
        """
        result = db.execute_query(query)
        
        if result:
            data = result[0]
            return {
                "timestamp": str(data['candle_time']),
                "nifty": float(data['close_price']) if data['close_price'] else 0,
                "volume": int(data['volume']) if data['volume'] else 0,
                "rsi": float(data['rsi_14']) if data['rsi_14'] else 0,
                "vix": float(data['vix_index']) if data['vix_index'] else 0,
                "pcr": float(data['pcr']) if data['pcr'] else 0,
                "status": "success"
            }
        return {"status": "error", "message": "No data available"}
    except Exception as e:
        return {"status": "error", "message": str(e)}

@app.get("/api/chart-data/{symbol}/{timeframe}")
async def get_chart_data(symbol: str, timeframe: str = "3min"):
    """Get chart data for live charts"""
    try:
        # Get last 100 candles
        query = """
            SELECT 
                candle_time,
                open_price,
                high_price,
                low_price,
                close_price,
                volume
            FROM nifty_3m_candle
            ORDER BY candle_time DESC
            LIMIT 100
        """
        candles = db.execute_query(query)
        
        # Reverse to get chronological order
        candles.reverse()
        
        return {
            "symbol": symbol,
            "timeframe": timeframe,
            "candles": candles,
            "status": "success"
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}

@app.get("/api/strategies")
async def get_strategies():
    """Get all strategies"""
    try:
        query = """
            SELECT 
                sm.strategy_id,
                sm.strategy_name,
                sm.strategy_type,
                sm.is_active,
                sps.win_rate_percent,
                sps.total_trades,
                sps.avg_profit_points
            FROM strategy_master sm
            LEFT JOIN strategy_performance_summary sps 
                ON sm.strategy_id = sps.strategy_id
            ORDER BY sm.strategy_name
        """
        strategies = db.execute_query(query)
        
        return {
            "strategies": strategies,
            "status": "success"
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}

@app.get("/api/accounts")
async def get_accounts():
    """Get all trading accounts"""
    try:
        query = """
            SELECT 
                tam.account_id,
                um.user_name,
                tam.broker_name,
                tam.account_type,
                tam.margin_available,
                tam.account_status
            FROM trading_account_master tam
            JOIN user_master um ON tam.user_id = um.user_id
            ORDER BY tam.account_id
        """
        accounts = db.execute_query(query)
        
        return {
            "accounts": accounts,
            "status": "success"
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}

# ============================================================================
# ML PIPELINE API
# ============================================================================

@app.post("/api/features/calculate")
async def calculate_features():
    """Calculate features for all rows in master_trading_feature_table"""
    try:
        asyncio.create_task(run_feature_calculation())
        return {"status": "started", "message": "Feature calculation started in background"}
    except Exception as e:
        return {"status": "error", "message": str(e)}

@app.post("/api/model/train")
async def train_model(sessions: int = 63):
    """
    Trigger training of ALL 5 models (XGBoost, LightGBM, RF, GradientBoost, Ensemble)
    on the last `sessions` trading sessions from master_trading_feature_table.

    Uses session-based (not calendar-based) query so the call always returns
    the most recent available data regardless of when the DB was last refreshed.

    Data-scientist window bounds: min=30, max=63 trading sessions.
    """
    try:
        # Count distinct trading sessions actually in the DB
        result = db.execute_query("""
            SELECT
                COUNT(DISTINCT DATE(candle_time)) AS session_count,
                COUNT(*)                          AS total_rows,
                MAX(DATE(candle_time))            AS latest_session
            FROM master_trading_feature_table
            WHERE close_price IS NOT NULL
        """)
        row = result[0] if result else {}
        session_count  = int(row.get('session_count') or 0)
        total_rows     = int(row.get('total_rows')     or 0)
        latest_session = str(row.get('latest_session') or 'N/A')

        if session_count < 10:
            return {
                "status":        "insufficient_data",
                "message":       f"Need at least 10 trading sessions to train. Have {session_count}.",
                "session_count": session_count,
                "total_rows":    total_rows,
            }

        # Clamp to available data (never request more sessions than we have)
        actual_sessions = min(session_count, max(sessions, 30))
        asyncio.create_task(run_model_training(actual_sessions))
        return {
            "status":           "started",
            "message":          f"Training all 5 models on {actual_sessions} sessions ({total_rows} candles)",
            "sessions_to_use":  actual_sessions,
            "sessions_in_db":   session_count,
            "total_rows":       total_rows,
            "latest_session":   latest_session,
        }
    except Exception as e:
        logger.error(f"train_model endpoint error: {e}")
        return {"status": "error", "message": str(e)}


# ─── Trade Analysis endpoints ───────────────────────────────────────────────

@app.post("/api/trade/{trade_id}/analyze")
async def analyze_trade(trade_id: int, background_tasks: BackgroundTasks):
    """
    Trigger LLM analysis for a specific closed trade.
    Runs in the background so the response is immediate.
    """
    try:
        # Verify the trade exists and is closed
        rows = db.execute_query(
            "SELECT trade_id, trade_status, analysis FROM trade_execution_log WHERE trade_id = %s",
            (trade_id,)
        )
        if not rows:
            return {"status": "error", "message": f"Trade {trade_id} not found"}

        row = rows[0]
        if row.get('trade_status') != 'CLOSED':
            return {"status": "error", "message": f"Trade {trade_id} is not yet closed (status={row.get('trade_status')})"}

        if row.get('analysis'):
            return {"status": "already_done", "message": "Analysis already exists", "trade_id": trade_id}

        # Run analysis in background thread (non-blocking for the event loop)
        def _run():
            from utils.trade_analyzer import trade_analyzer
            trade_analyzer.analyze_trade(trade_id)

        background_tasks.add_task(_run)
        return {"status": "started", "trade_id": trade_id, "message": "Analysis started in background"}
    except Exception as e:
        logger.error(f"analyze_trade endpoint error: {e}")
        return {"status": "error", "message": str(e)}


@app.get("/api/trade/{trade_id}/analysis")
async def get_trade_analysis(trade_id: int):
    """Fetch stored analysis for a trade."""
    try:
        rows = db.execute_query("""
            SELECT trade_id, trade_direction, entry_price, exit_price,
                   pnl_points, net_pnl, exit_reason, trade_status,
                   analysis, analysis_generated_at, analysis_provider, sr_context
            FROM trade_execution_log
            WHERE trade_id = %s
        """, (trade_id,))
        if not rows:
            return {"status": "error", "message": f"Trade {trade_id} not found"}
        row = dict(rows[0])
        row['analysis_generated_at'] = str(row.get('analysis_generated_at') or '')
        return {"status": "success", "data": row}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.post("/api/trades/analyze-pending")
async def analyze_pending_trades(background_tasks: BackgroundTasks, limit: int = 10):
    """
    Batch: kick off analysis for all CLOSED trades that don't yet have analysis.
    """
    try:
        rows = db.execute_query("""
            SELECT COUNT(*) AS cnt FROM trade_execution_log
            WHERE trade_status = 'CLOSED' AND analysis IS NULL AND exit_price IS NOT NULL
        """)
        pending = int(rows[0]['cnt']) if rows else 0

        def _run():
            from utils.trade_analyzer import trade_analyzer
            trade_analyzer.analyze_all_pending(limit=limit)

        background_tasks.add_task(_run)
        return {
            "status": "started",
            "pending_trades": pending,
            "will_process": min(pending, limit),
            "message": f"Batch analysis started for up to {limit} trades",
        }
    except Exception as e:
        logger.error(f"analyze_pending_trades error: {e}")
        return {"status": "error", "message": str(e)}


@app.get("/api/trades/with-analysis")
async def get_trades_with_analysis(limit: int = 20):
    """Fetch recent closed trades including their analysis."""
    try:
        rows = db.execute_query("""
            SELECT trade_id, trade_time, trade_direction, strategy_name,
                   entry_price, exit_price, pnl_points, net_pnl,
                   exit_reason, confidence_score, model_version, time_slot,
                   analysis, analysis_provider, analysis_generated_at,
                   analysis_confidence_score, sr_context
            FROM trade_execution_log
            WHERE trade_status = 'CLOSED'
            ORDER BY trade_time DESC
            LIMIT %s
        """, (limit,))
        # Serialise Decimal / datetime
        result = []
        for row in rows:
            d = {}
            for k, v in dict(row).items():
                if hasattr(v, 'isoformat'):
                    d[k] = v.isoformat()
                elif hasattr(v, '__float__'):
                    d[k] = float(v)
                else:
                    d[k] = v
            result.append(d)
        return {"status": "success", "trades": result, "count": len(result)}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.get("/api/analysis/dashboard")
async def get_analysis_dashboard():
    """
    Returns pre-computed analytics for the Analysis Dashboard tab.
    Aggregates by: day-of-week, hour, model, strategy, and day x hour heatmap.
    Also returns raw trade list (up to 500) for client-side filtering.
    """
    def _serialise(rows):
        result = []
        for row in (rows or []):
            d = {}
            for k, v in dict(row).items():
                if hasattr(v, 'isoformat'):  d[k] = v.isoformat()
                elif hasattr(v, '__float__'): d[k] = float(v)
                else: d[k] = v
            result.append(d)
        return result

    try:
        base = """
            FROM trade_execution_log
            WHERE trade_status = 'CLOSED' AND exit_price IS NOT NULL
              AND pnl_points IS NOT NULL
        """

        # Raw trades (all fields needed for client filtering)
        raw = db.execute_query(f"""
            SELECT trade_id, trade_time, trade_direction, strategy_name,
                   entry_price, exit_price, pnl_points, net_pnl,
                   exit_reason, confidence_score, model_version, time_slot,
                   analysis_confidence_score
            {base}
            ORDER BY trade_time DESC LIMIT 500
        """)

        # By day-of-week
        by_day = db.execute_query(f"""
            SELECT EXTRACT(DOW FROM trade_time)::int                          AS dow,
                   TO_CHAR(trade_time, 'Day')                                 AS day_label,
                   COUNT(*)                                                    AS total,
                   SUM(CASE WHEN pnl_points > 0 THEN 1 ELSE 0 END)           AS wins,
                   ROUND(SUM(pnl_points)::numeric, 2)                         AS total_pnl,
                   ROUND(AVG(pnl_points)::numeric, 2)                         AS avg_pnl,
                   ROUND(STDDEV(pnl_points)::numeric, 2)                      AS stddev_pnl
            {base}
            GROUP BY dow, day_label ORDER BY dow
        """)

        # By hour
        by_hour = db.execute_query(f"""
            SELECT EXTRACT(HOUR FROM trade_time)::int                         AS hour,
                   COUNT(*)                                                    AS total,
                   SUM(CASE WHEN pnl_points > 0 THEN 1 ELSE 0 END)           AS wins,
                   ROUND(SUM(pnl_points)::numeric, 2)                         AS total_pnl,
                   ROUND(AVG(pnl_points)::numeric, 2)                         AS avg_pnl,
                   ROUND(STDDEV(pnl_points)::numeric, 2)                      AS stddev_pnl
            {base}
            GROUP BY hour ORDER BY hour
        """)

        # By model
        by_model = db.execute_query(f"""
            SELECT COALESCE(model_version, 'Unknown')                         AS model,
                   COUNT(*)                                                    AS total,
                   SUM(CASE WHEN pnl_points > 0 THEN 1 ELSE 0 END)           AS wins,
                   ROUND(SUM(pnl_points)::numeric, 2)                         AS total_pnl,
                   ROUND(AVG(pnl_points)::numeric, 2)                         AS avg_pnl,
                   ROUND(MAX(pnl_points)::numeric, 2)                         AS best_trade,
                   ROUND(MIN(pnl_points)::numeric, 2)                         AS worst_trade,
                   ROUND(STDDEV(pnl_points)::numeric, 2)                      AS stddev_pnl,
                   ROUND(AVG(analysis_confidence_score)::numeric, 1)          AS avg_ai_score
            {base}
            GROUP BY model_version ORDER BY total_pnl DESC
        """)

        # By strategy
        by_strategy = db.execute_query(f"""
            SELECT COALESCE(strategy_name, 'Unknown')                         AS strategy,
                   COUNT(*)                                                    AS total,
                   SUM(CASE WHEN pnl_points > 0 THEN 1 ELSE 0 END)           AS wins,
                   ROUND(SUM(pnl_points)::numeric, 2)                         AS total_pnl,
                   ROUND(AVG(pnl_points)::numeric, 2)                         AS avg_pnl,
                   ROUND(MAX(pnl_points)::numeric, 2)                         AS best_trade,
                   ROUND(MIN(pnl_points)::numeric, 2)                         AS worst_trade,
                   ROUND(STDDEV(pnl_points)::numeric, 2)                      AS stddev_pnl,
                   ROUND(AVG(analysis_confidence_score)::numeric, 1)          AS avg_ai_score
            {base}
            GROUP BY strategy_name ORDER BY total_pnl DESC
        """)

        # Day x Hour heatmap
        heatmap = db.execute_query(f"""
            SELECT EXTRACT(DOW FROM trade_time)::int                          AS dow,
                   EXTRACT(HOUR FROM trade_time)::int                         AS hour,
                   COUNT(*)                                                    AS total,
                   SUM(CASE WHEN pnl_points > 0 THEN 1 ELSE 0 END)           AS wins,
                   ROUND(AVG(pnl_points)::numeric, 2)                         AS avg_pnl
            {base}
            GROUP BY dow, hour ORDER BY dow, hour
        """)

        # Best combinations (strategy + model + day + hour)
        combos = db.execute_query(f"""
            SELECT COALESCE(strategy_name,'Unknown')                          AS strategy,
                   COALESCE(model_version,'Unknown')                          AS model,
                   EXTRACT(DOW FROM trade_time)::int                          AS dow,
                   EXTRACT(HOUR FROM trade_time)::int                         AS hour,
                   COUNT(*)                                                    AS total,
                   SUM(CASE WHEN pnl_points > 0 THEN 1 ELSE 0 END)           AS wins,
                   ROUND(SUM(pnl_points)::numeric, 2)                         AS total_pnl,
                   ROUND(AVG(pnl_points)::numeric, 2)                         AS avg_pnl
            {base}
            GROUP BY strategy_name, model_version, dow, hour
            HAVING COUNT(*) >= 2
            ORDER BY total_pnl DESC LIMIT 25
        """)

        return {
            "status":      "success",
            "raw":         _serialise(raw),
            "by_day":      _serialise(by_day),
            "by_hour":     _serialise(by_hour),
            "by_model":    _serialise(by_model),
            "by_strategy": _serialise(by_strategy),
            "heatmap":     _serialise(heatmap),
            "combos":      _serialise(combos),
        }
    except Exception as e:
        logger.error(f"analysis/dashboard error: {e}")
        return {"status": "error", "message": str(e)}


# ─────────────────────────────────────────────────────────────────────────────
# Model Arena API  (multi-model selection + performance)
# ─────────────────────────────────────────────────────────────────────────────

@app.get("/api/models/performance")
async def get_all_model_performance():
    """
    Returns training metrics + paper trade stats for all 7 models.
    Used by the Model Arena tab — model competition table.
    """
    try:
        from models.daily_model_selector import daily_model_selector
        stats = daily_model_selector.get_all_model_stats()
        return {"status": "success", "models": stats}
    except Exception as e:
        logger.error(f"get_all_model_performance: {e}")
        return {"status": "error", "message": str(e)}


@app.get("/api/models/today-selection")
async def get_today_model_selection():
    """
    Returns today's best (model, strategy) based on paper trade history.
    Auto-computes and stores in DB if not yet set for today.
    """
    try:
        from models.daily_model_selector import daily_model_selector
        selection = daily_model_selector.get_todays_selection()
        return {"status": "success", "selection": selection}
    except Exception as e:
        logger.error(f"get_today_model_selection: {e}")
        return {"status": "error", "message": str(e)}


@app.post("/api/models/select")
async def set_active_model(model_name: str, strategy_name: str = None):
    """
    Manually set today's active model (and optionally strategy).
    Persists to daily_model_selection table and updates in-memory engine.
    """
    try:
        from models.daily_model_selector import daily_model_selector
        from trading.signal_engine import multi_signal_engine

        result = daily_model_selector.set_manual_override(model_name, strategy_name)
        multi_signal_engine.set_active(model_name)

        # Broadcast to connected clients
        await manager.broadcast({
            "type":       "model_selection_changed",
            "model":      model_name,
            "strategy":   strategy_name,
            "timestamp":  datetime.now().isoformat(),
        })
        return {"status": "success", "selection": result}
    except ValueError as e:
        return {"status": "error", "message": str(e)}
    except Exception as e:
        logger.error(f"set_active_model: {e}")
        return {"status": "error", "message": str(e)}


@app.get("/api/analysis/model-arena")
async def get_model_arena_data():
    """
    All data needed by the Model Arena tab:
      • today's selection
      • all model stats (competition table)
      • model × strategy matrix (heatmap data)
      • day-of-week leaderboard
    """
    def _s(rows):
        result = []
        for row in (rows or []):
            d = {}
            for k, v in (dict(row) if not isinstance(row, dict) else row).items():
                if hasattr(v, 'isoformat'): d[k] = v.isoformat()
                elif hasattr(v, '__float__'): d[k] = float(v)
                else: d[k] = v
            result.append(d)
        return result

    try:
        from models.daily_model_selector import daily_model_selector

        today_sel  = daily_model_selector.get_todays_selection()
        model_stats = daily_model_selector.get_all_model_stats()
        strategy_matrix = daily_model_selector.get_model_strategy_matrix()
        dow_leaders     = daily_model_selector.get_model_by_weekday()

        # Also fetch last 30 days of daily model performance from DB
        history = db.execute_query("""
            SELECT trade_date, model_name, strategy_name,
                   trades, wins, win_rate, avg_net_pnl, total_net_pnl
            FROM model_strategy_daily_performance
            WHERE trade_date >= CURRENT_DATE - INTERVAL '30 days'
            ORDER BY trade_date DESC, total_net_pnl DESC
            LIMIT 200
        """)

        return {
            "status":           "success",
            "today_selection":  today_sel,
            "model_stats":      model_stats,
            "strategy_matrix":  _s(strategy_matrix),
            "dow_leaders":      {str(k): v for k, v in dow_leaders.items()},
            "history":          _s(history or []),
        }
    except Exception as e:
        logger.error(f"get_model_arena_data: {e}")
        return {"status": "error", "message": str(e)}


@app.get("/api/model/accuracy")
async def get_model_accuracy():
    """Get model accuracy and latest predictions summary"""
    try:
        query = """
            SELECT 
                model_version,
                COUNT(*) as total_predictions,
                SUM(CASE WHEN trade_outcome = predicted_direction THEN 1 ELSE 0 END) as correct,
                ROUND(100.0 * SUM(CASE WHEN trade_outcome = predicted_direction THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0), 2) as accuracy_pct,
                AVG(confidence_score) as avg_confidence,
                MAX(prediction_time) as last_prediction
            FROM model_predictions_log
            WHERE prediction_time >= CURRENT_DATE - INTERVAL '30 days'
            GROUP BY model_version
            ORDER BY last_prediction DESC
            LIMIT 5
        """
        result = db.execute_query(query)

        # Get latest model version
        version_query = """
            SELECT version_name AS model_version,
                   ROUND(performance_score::numeric, 2) AS accuracy_score,
                   training_end_date AS training_date,
                   is_active
            FROM model_versioning_log
            ORDER BY training_end_date DESC
            LIMIT 3
        """
        versions = db.execute_query(version_query)

        return {
            "status": "success",
            "accuracy_summary": result,
            "model_versions": versions
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}

@app.get("/api/system/health")
async def get_system_health():
    """Get system health and data pipeline status"""
    try:
        checks = {}

        # Check master table row count
        r = db.execute_query("SELECT COUNT(*) as cnt FROM master_trading_feature_table")
        checks['master_table_rows'] = int(r[0]['cnt']) if r else 0

        # Check latest candle
        r = db.execute_query("SELECT MAX(candle_time) as latest FROM nifty_3m_candle")
        checks['latest_candle'] = str(r[0]['latest']) if r and r[0]['latest'] else 'No data'

        # Check model versions
        r = db.execute_query("SELECT COUNT(*) as cnt FROM model_versioning_log WHERE is_active = TRUE")
        checks['active_models'] = int(r[0]['cnt']) if r else 0

        # Check today's trades
        r = db.execute_query("SELECT COUNT(*) as cnt FROM trade_execution_log WHERE DATE(trade_time) = CURRENT_DATE")
        checks['todays_trades'] = int(r[0]['cnt']) if r else 0

        # Check NIFTY predictions
        r = db.execute_query("SELECT MAX(date) as latest FROM nifty_sr_predictions")
        checks['latest_nifty_prediction'] = str(r[0]['latest']) if r and r[0]['latest'] else 'No data'

        # Readiness score
        has_data = checks['master_table_rows'] > 0
        has_models = checks['active_models'] > 0
        readiness = "READY" if has_data and has_models else ("NEEDS_DATA" if not has_data else "NEEDS_TRAINING")

        return {
            "status": "success",
            "checks": checks,
            "trading_readiness": readiness,
            "pipeline_status": pipeline_status
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}

@app.post("/api/maintenance/run")
async def run_maintenance():
    """Run nightly maintenance tasks"""
    try:
        asyncio.create_task(run_maintenance_tasks())
        return {"status": "started", "message": "Maintenance tasks started in background"}
    except Exception as e:
        return {"status": "error", "message": str(e)}

@app.get("/api/master-table/stats")
async def get_master_table_stats():
    """Get master_trading_feature_table population statistics"""
    try:
        query = """
            SELECT
                COUNT(*) as total_rows,
                MIN(candle_time) as earliest_candle,
                MAX(candle_time) as latest_candle,
                COUNT(DISTINCT DATE(candle_time)) as trading_days,
                SUM(CASE WHEN trade_outcome IS NOT NULL THEN 1 ELSE 0 END) as labeled_rows,
                SUM(CASE WHEN nearest_support_level IS NOT NULL THEN 1 ELSE 0 END) as rows_with_sr,
                ROUND(AVG(CASE WHEN rsi_14 IS NOT NULL THEN 1.0 ELSE 0 END) * 100, 1) as feature_completeness_pct
            FROM master_trading_feature_table
        """
        result = db.execute_query(query)
        stats = result[0] if result else {}

        return {
            "status": "success",
            "total_rows": int(stats.get('total_rows') or 0),
            "trading_days": int(stats.get('trading_days') or 0),
            "labeled_rows": int(stats.get('labeled_rows') or 0),
            "rows_with_sr_levels": int(stats.get('rows_with_sr') or 0),
            "feature_completeness_pct": float(stats.get('feature_completeness_pct') or 0),
            "earliest_candle": str(stats.get('earliest_candle') or 'No data'),
            "latest_candle": str(stats.get('latest_candle') or 'No data'),
            "target_rows": 30 * 75,  # 30 trading days x ~75 candles/day
            "ready_for_training": int(stats.get('total_rows') or 0) >= 500
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}

# ============================================================================
# PIPELINE CONTROL API
# ============================================================================

@app.post("/api/pipeline/start/{pipeline_type}")
async def start_pipeline(pipeline_type: str):
    """Start a pipeline"""
    try:
        if pipeline_type == "realtime":
            # Start real-time data pipeline
            from pipelines.realtime_data_pipeline import RealTimeDataPipeline
            # Run in background
            asyncio.create_task(run_realtime_pipeline())
            pipeline_status['realtime'] = True
            
        elif pipeline_type == "historical":
            # Run historical pipeline
            from pipelines.historical_data_pipeline import HistoricalDataPipeline
            asyncio.create_task(run_historical_pipeline())
            
        elif pipeline_type == "paper_trading":
            # Start paper trading
            if paper_engine:
                paper_engine.start(mode="PAPER")
            pipeline_status['paper_trading'] = True
            pipeline_status['live_trading'] = False
            
        elif pipeline_type == "live_trading":
            # Start live trading
            if not zerodha_client.is_connected:
                return {
                    "status": "error",
                    "message": "Zerodha not connected. Connect account before starting live trading.",
                    "pipeline_status": pipeline_status
                }
            if paper_engine:
                paper_engine.start(mode="LIVE")
            pipeline_status['live_trading'] = True
            pipeline_status['paper_trading'] = False
        
        return {
            "status": "success",
            "message": f"{pipeline_type} started successfully",
            "pipeline_status": pipeline_status
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}

@app.post("/api/pipeline/stop/{pipeline_type}")
async def stop_pipeline(pipeline_type: str):
    """Stop a pipeline"""
    try:
        if pipeline_type in pipeline_status:
            pipeline_status[pipeline_type] = False

        if pipeline_type in ("paper_trading", "live_trading") and paper_engine and paper_engine.is_active:
            paper_engine.stop()
            pipeline_status['paper_trading'] = False
            pipeline_status['live_trading'] = False
        
        return {
            "status": "success",
            "message": f"{pipeline_type} stopped successfully",
            "pipeline_status": pipeline_status
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}

@app.get("/api/pipeline/status")
async def get_pipeline_status():
    """Get status of all pipelines"""
    return {
        "status": "success",
        "pipelines": pipeline_status
    }

# ============================================================================
# WEBSOCKET FOR REAL-TIME UPDATES
# ============================================================================

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """WebSocket for real-time updates (1-second tick)"""
    await manager.connect(websocket)
    try:
        while True:
            await asyncio.sleep(1)

            # Live NIFTY tick from RealtimeEngine
            snap = realtime_engine.snapshot() if realtime_engine else {}
            sig = None
            if realtime_engine and multi_signal_engine and snap.get("price", 0) > 0:
                candles = realtime_engine.get_candles(100)
                if candles:
                    # Generate fresh context-aware signal on every tick.
                    sig = multi_signal_engine.generate(candles, snap["price"])
            if not sig and signal_engine:
                sig = signal_engine.get_last()

            # Feed paper engine every tick
            paper_st = {"total_pnl": 0, "open_count": 0, "is_active": False,
                        "capital": 0, "realized_pnl": 0, "unrealized_pnl": 0}
            if paper_engine and snap.get("price", 0) > 0:
                try:
                    paper_engine.on_tick(snap["price"], sig)
                    ps = paper_engine.status()
                    paper_st.update({
                        "total_pnl":      ps.get("total_pnl",      0),
                        "realized_pnl":   ps.get("realized_pnl",   0),
                        "unrealized_pnl": ps.get("unrealized_pnl", 0),
                        "open_count":     ps.get("open_count",     0),
                        "is_active":      ps.get("is_active",      False),
                        "capital":        ps.get("capital",        0),
                    })
                except Exception as _pe:
                    logger.debug(f"Paper engine tick error: {_pe}")

            # Slower data — only refresh every ~5 ticks to avoid DB overload
            if not hasattr(websocket_endpoint, '_slow_counter'):
                websocket_endpoint._slow_counter = 0
            websocket_endpoint._slow_counter += 1
            if websocket_endpoint._slow_counter % 5 == 1:
                market_data = await get_market_data()
                stats = await get_stats()
            else:
                market_data = getattr(websocket_endpoint, '_last_mkt', {})
                stats       = getattr(websocket_endpoint, '_last_stats', {})
            websocket_endpoint._last_mkt   = market_data
            websocket_endpoint._last_stats = stats

            await manager.broadcast({
                "type":        "tick",
                "ticker":      snap,
                "signal":      sig,
                "paper":       paper_st,
                "market_data": market_data,
                "stats":       stats,
                "timestamp":   datetime.now().isoformat()
            })

    except WebSocketDisconnect:
        manager.disconnect(websocket)

# ============================================================================
# BACKGROUND TASKS
# ============================================================================

async def run_realtime_pipeline():
    """
    Run real-time pipeline in background.

    Every 3 minutes  → run_3minute_cycle()   fills nifty_3m_candle + master_trading_feature_table
    Once at 09:15 IST → run_pre_market_cycle()  fills pre_market_sentiment
    Once at 15:31 IST → run_end_of_day_cycle()  fills nifty_daywise_data
    """
    try:
        import pytz as _pytz
        from pipelines.realtime_data_pipeline import RealTimeDataPipeline
        pipeline = RealTimeDataPipeline()
        _ist = _pytz.timezone('Asia/Kolkata')
        _pre_market_fired_date = None   # tracks last date pre_market_cycle was fired
        _eod_fired_date        = None   # tracks last date eod_cycle was fired

        while pipeline_status['realtime']:
            now_ist = datetime.now(_ist)
            today   = now_ist.date()
            h, m    = now_ist.hour, now_ist.minute

            # ── Pre-market (09:15 IST): fire once per day as soon as time >= 09:15
            if (h > 9 or (h == 9 and m >= 15)) and _pre_market_fired_date != today:
                try:
                    logger.info("⏰ Firing pre_market_cycle (09:15 IST)")
                    pipeline.run_pre_market_cycle()
                    _pre_market_fired_date = today
                except Exception as _pm_err:
                    logger.error(f"Pre-market cycle error: {_pm_err}")

            # ── End-of-day (15:31 IST): fire once per day as soon as time >= 15:31
            if (h > 15 or (h == 15 and m >= 31)) and _eod_fired_date != today:
                try:
                    logger.info("⏰ Firing end_of_day_cycle (15:31 IST)")
                    pipeline.run_end_of_day_cycle()
                    _eod_fired_date = today
                except Exception as _eod_err:
                    logger.error(f"EOD cycle error: {_eod_err}")

            # ── 3-min candle + master feature table
            pipeline.run_3minute_cycle()
            await asyncio.sleep(180)  # 3 minutes

    except Exception as e:
        logger.error(f"Real-time pipeline error: {e}")

async def run_historical_pipeline():
    """Run historical pipeline in background"""
    try:
        from pipelines.historical_data_pipeline import HistoricalDataPipeline
        pipeline = HistoricalDataPipeline()
        pipeline.run()
    except Exception as e:
        logger.error(f"Historical pipeline error: {e}")

async def run_feature_calculation():
    """Run feature calculation in background"""
    try:
        from utils.master_feature_updater import MasterFeatureTableUpdater
        updater = MasterFeatureTableUpdater()
        updated = updater.update_records_with_new_features(batch_size=200)
        logger.info(f"Feature calculation complete: {updated} rows updated")
        await manager.broadcast({
            "type": "feature_calc_complete",
            "rows_updated": updated,
            "timestamp": datetime.now().isoformat()
        })
    except Exception as e:
        logger.error(f"Feature calculation error: {e}")

async def run_model_training(sessions: int = 63):
    """
    Run all-model training in background and broadcast granular progress
    via WebSocket so the dashboard can show a live progress bar.
    """
    import asyncio as _asyncio

    # --- bridge: trainer progress_callback → WebSocket broadcast --------
    # The trainer runs synchronously; we collect its progress events and
    # schedule them on the event loop from the async context.
    _loop = _asyncio.get_event_loop()

    def _broadcast_sync(stage: str, message: str, pct: int):
        """Fire-and-forget WebSocket broadcast from sync callback."""
        try:
            coro = manager.broadcast({
                "type":    "training_progress",
                "stage":   stage,
                "message": message,
                "pct":     pct,
            })
            _asyncio.run_coroutine_threadsafe(coro, _loop) if not _loop.is_running() \
                else _loop.call_soon_threadsafe(_loop.create_task, coro)
        except Exception:
            pass

    try:
        await manager.broadcast({
            "type": "training_progress", "stage": "starting",
            "message": f"Initialising trainer for {sessions} sessions…", "pct": 2,
        })

        from models.multi_model_trainer import MultiModelTrainer
        trainer = MultiModelTrainer(progress_callback=_broadcast_sync)

        # ── blocking training — runs in thread so it doesn't block the event loop
        def _train():
            raw_df = trainer.db.read_sql(
                "SELECT * FROM master_trading_feature_table ORDER BY candle_time"
            )
            X, y  = trainer.load_and_prepare_data(sessions=sessions)
            best  = trainer.train_all_models(X, y, raw_df=raw_df)
            saved = trainer.save_all_models()
            return best, saved

        best_name = await _asyncio.get_event_loop().run_in_executor(None, _train)

        metrics = trainer.performance_metrics
        await manager.broadcast({
            "type":         "training_complete",
            "sessions_used": trainer._sessions_used,
            "rows_used":    trainer._rows_used,
            "best_model":   best_name,
            "metrics":      metrics,
            "timestamp":    datetime.now().isoformat(),
        })
        logger.info(f"Model training complete — best={best_name}")

    except Exception as e:
        logger.error(f"Model training error: {e}")
        await manager.broadcast({
            "type":    "training_error",
            "message": str(e),
            "timestamp": datetime.now().isoformat(),
        })

async def run_maintenance_tasks():
    """Run maintenance tasks in background"""
    try:
        from scripts.nightly_maintenance import run_maintenance
        run_maintenance()
        logger.info("Maintenance tasks complete")
        await manager.broadcast({
            "type": "maintenance_complete",
            "timestamp": datetime.now().isoformat()
        })
    except Exception as e:
        logger.error(f"Maintenance error: {e}")

# ============================================================================
# EOD ANALYSIS SCHEDULER  (auto-runs at 15:15 IST, no manual action needed)
# ============================================================================

async def run_eod_analysis_scheduler():
    """
    Background task: after 3:15 PM IST on any weekday, automatically
    analyses all trades that still have no analysis or confidence score.
    Runs silently in the event loop — zero manual intervention required.
    """
    from zoneinfo import ZoneInfo
    IST = ZoneInfo('Asia/Kolkata')
    _last_run_date = None

    while True:
        await asyncio.sleep(60)          # wake every minute
        try:
            now_ist = datetime.now(IST)
            today   = now_ist.date()

            # Only on Mon-Fri, after 15:15 IST, once per calendar day
            if (
                now_ist.weekday() < 5
                and (now_ist.hour > 15 or (now_ist.hour == 15 and now_ist.minute >= 15))
                and _last_run_date != today
            ):
                _last_run_date = today
                logger.info("EOD SCHEDULER: 15:15 IST reached — analysing pending trades…")

                def _run_batch():
                    from utils.trade_analyzer import trade_analyzer
                    count = trade_analyzer.analyze_all_pending(limit=50)
                    logger.info(f"EOD SCHEDULER: {count} trade(s) analysed for {today}")

                loop = asyncio.get_event_loop()
                await loop.run_in_executor(None, _run_batch)
        except Exception as exc:
            logger.error(f"EOD analysis scheduler error: {exc}")


# ============================================================================
# INTRADAY TRAINING  (auto-scheduler + manual API)
# ============================================================================

async def run_intraday_training(session_type: str,
                                 broadcast_progress: bool = True) -> dict:
    """
    Run ONE intraday training pass for `session_type` in a thread pool
    (non-blocking for the FastAPI event loop).
    Broadcasts websocket events on start / completion / error.
    """
    if broadcast_progress:
        await manager.broadcast({
            "type":         "intraday_training_start",
            "session_type": session_type,
            "message":      f"Starting {session_type} intraday training…",
            "timestamp":    datetime.now().isoformat(),
        })

    def _cb(stage: str, msg: str, pct: int):
        try:
            loop = asyncio.get_event_loop()
            coro = manager.broadcast({
                "type":    "intraday_training_progress",
                "stage":   stage,
                "message": msg,
                "pct":     pct,
                "session_type": session_type,
            })
            if loop.is_running():
                loop.call_soon_threadsafe(loop.create_task, coro)
        except Exception:
            pass

    def _sync():
        from models.intraday_trainer import IntradayTrainer
        trainer = IntradayTrainer(progress_callback=_cb)
        return trainer.train_session(session_type)

    try:
        result = await asyncio.get_event_loop().run_in_executor(None, _sync)
        if broadcast_progress:
            await manager.broadcast({
                "type":         "intraday_training_complete",
                "session_type": session_type,
                "result":       result,
                "timestamp":    datetime.now().isoformat(),
            })
        return result
    except Exception as e:
        logger.error(f"run_intraday_training({session_type}): {e}")
        if broadcast_progress:
            await manager.broadcast({
                "type":         "intraday_training_error",
                "session_type": session_type,
                "message":      str(e),
                "timestamp":    datetime.now().isoformat(),
            })
        return {"trained": False, "reason": str(e)}


async def run_intraday_scheduler():
    """
    Background scheduler — fires intraday training at fixed IST times.

    Schedule (Mon–Fri only, skips weekends):
      12:00 IST → MORNING   session (09:15–12:00 data)
      15:31 IST → AFTERNOON session (12:00–15:30 data)

    Each trigger respects the MAX_USES fingerprint guard:
    if the window is already exhausted, training is silently skipped.
    """
    from zoneinfo import ZoneInfo
    IST = ZoneInfo('Asia/Kolkata')
    _fired_today: set = set()   # tracks which sessions fired today

    while True:
        await asyncio.sleep(60)          # wake every minute
        try:
            now  = datetime.now(IST)
            h, m = now.hour, now.minute
            day  = now.date()

            # Reset daily fired-set at midnight
            if not _fired_today or min(_fired_today, default=day) < day:
                _fired_today = set()

            # Only on Mon–Fri (weekday 0–4)
            if now.weekday() >= 5:
                continue

            key_morning   = (day, 'MORNING')
            key_afternoon = (day, 'AFTERNOON')

            # MORNING trigger: 12:00
            if h == 12 and m == 0 and key_morning not in _fired_today:
                _fired_today.add(key_morning)
                logger.info("INTRADAY SCHEDULER: 12:00 IST — triggering MORNING training")
                asyncio.create_task(run_intraday_training('MORNING'))

            # AFTERNOON trigger: 15:31
            if h == 15 and m == 31 and key_afternoon not in _fired_today:
                _fired_today.add(key_afternoon)
                logger.info("INTRADAY SCHEDULER: 15:31 IST — triggering AFTERNOON training")
                asyncio.create_task(run_intraday_training('AFTERNOON'))

        except Exception as _exc:
            logger.error(f"intraday scheduler error: {_exc}")


@app.get("/api/training/sessions")
async def get_training_sessions():
    """
    Return today's intraday training session status (all 3 sessions).
    Used by the Model Arena → Training Engine card.
    """
    try:
        from models.intraday_trainer import intraday_trainer
        status  = intraday_trainer.get_today_status()
        history = intraday_trainer.get_history(days=7)

        # Serialise any non-JSON-safe types
        def _clean(obj):
            if hasattr(obj, 'isoformat'):
                return obj.isoformat()
            if hasattr(obj, '__float__'):
                return float(obj)
            if hasattr(obj, '__int__'):
                return int(obj)
            return obj

        clean_hist = []
        for row in history:
            clean_hist.append({k: _clean(v) for k, v in row.items()})

        return {
            "status":        "success",
            "today_status":  status,
            "history":       clean_hist,
            "max_uses":      3,
            "schedule":      {"MORNING": "12:00 IST", "AFTERNOON": "15:31 IST"},
        }
    except Exception as e:
        logger.error(f"get_training_sessions: {e}")
        return {"status": "error", "message": str(e)}


@app.post("/api/training/trigger/{session_type}")
async def trigger_intraday_training(session_type: str):
    """
    Manually trigger one training pass for the given session.
    Respects MAX_USES guard — won't train if window is exhausted.
    """
    valid_sessions = ['MORNING', 'AFTERNOON', 'EOD_FULL']
    if session_type.upper() not in valid_sessions:
        return {"status": "error",
                "message": f"Invalid session_type '{session_type}'. "
                           f"Valid: {valid_sessions}"}
    try:
        from models.intraday_trainer import intraday_trainer
        can, reason = intraday_trainer.can_train(session_type.upper())
        if not can:
            return {"status": "skipped", "reason": reason,
                    "session_type": session_type.upper()}

        # Run in background — respond immediately
        asyncio.create_task(
            run_intraday_training(session_type.upper(), broadcast_progress=True)
        )
        return {
            "status":       "started",
            "session_type": session_type.upper(),
            "reason":       reason,
            "message":      f"Intraday training for {session_type.upper()} started. "
                           "Watch WebSocket for progress.",
        }
    except Exception as e:
        logger.error(f"trigger_intraday_training({session_type}): {e}")
        return {"status": "error", "message": str(e)}


@app.get("/api/training/can-train/{session_type}")
async def check_can_train(session_type: str):
    """Quick check: can we train the given session right now?"""
    try:
        from models.intraday_trainer import intraday_trainer
        can, reason = intraday_trainer.can_train(session_type.upper())
        return {"status": "success", "can_train": can,
                "reason": reason, "session_type": session_type.upper()}
    except Exception as e:
        return {"status": "error", "message": str(e)}


# ============================================================================
# STARTUP & SHUTDOWN
# ============================================================================

@app.on_event("startup")
async def startup_event():
    """Run on application startup"""
    logger.info("🚀 Trading Dashboard Starting...")
    logger.info(f"Dashboard URL: http://localhost:8000")
    logger.info(f"Trading Mode: {config.trading.mode}")
    if realtime_engine:
        realtime_engine.start()
        logger.info("RealtimeEngine: live NIFTY feed started")
    # Launch EOD trade-analysis scheduler (fires at 15:15 IST automatically)
    asyncio.create_task(run_eod_analysis_scheduler())
    logger.info("EOD analysis scheduler started (will fire at 15:15 IST on trading days)")
    # Launch intraday training scheduler (fires at 12:00 and 15:31 IST)
    asyncio.create_task(run_intraday_scheduler())
    logger.info("Intraday training scheduler started (MORNING@12:00, AFTERNOON@15:31 IST)")

@app.on_event("shutdown")
async def shutdown_event():
    """Run on application shutdown"""
    logger.info("Shutting down Trading Dashboard...")
    # Stop all pipelines
    for key in pipeline_status:
        pipeline_status[key] = False

# ============================================================================
# MAIN ENTRY POINT
# ============================================================================

if __name__ == "__main__":
    print("=" * 80)
    print("🚀 TRADING DASHBOARD - STARTING")
    print("=" * 80)
    print(f"📊 Dashboard URL: http://localhost:8000")
    print(f"🔧 Trading Mode: {config.trading.mode}")
    print(f"💡 Press CTRL+C to stop")
    print("=" * 80)
    
    # Run the application
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=8000,
        log_level="info",
        reload=False
    )
