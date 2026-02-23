"""
Trading Application - Web Interface
Professional Dashboard with Live Updates

Run: python app.py
Then open: http://localhost:8000
"""

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request, HTTPException
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, JSONResponse
import uvicorn
from typing import List
import asyncio
import json
from datetime import datetime
import sys
import os

# Add current directory to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from utils.database import db
from utils.zerodha_client import zerodha_client
from config.settings import config
from loguru import logger

# Initialize FastAPI app
app = FastAPI(title="Trading Dashboard", version="1.0.0")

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

# ============================================================================
# API ROUTES (Data)
# ============================================================================

@app.get("/api/stats")
async def get_stats():
    """Get dashboard statistics"""
    try:
        # Get today's stats
        query = """
            SELECT 
                COUNT(*) as total_trades,
                SUM(CASE WHEN pnl_points > 0 THEN 1 ELSE 0 END) as winning_trades,
                SUM(CASE WHEN pnl_points < 0 THEN 1 ELSE 0 END) as losing_trades,
                COALESCE(SUM(pnl_points), 0) as total_pnl,
                COALESCE(AVG(pnl_points), 0) as avg_pnl
            FROM trade_execution_log
            WHERE DATE(trade_time) = CURRENT_DATE
        """
        result = db.execute_query(query)
        stats = result[0] if result else {}
        
        # Get open positions
        query_open = """
            SELECT COUNT(*) as open_positions
            FROM trade_execution_log
            WHERE trade_status = 'OPEN'
        """
        open_result = db.execute_query(query_open)
        
        # Get account balance
        query_balance = """
            SELECT margin_available, margin_used
            FROM trading_account_master
            ORDER BY account_id DESC
            LIMIT 1
        """
        balance_result = db.execute_query(query_balance)
        
        return {
            "total_trades": int(stats.get('total_trades', 0)),
            "winning_trades": int(stats.get('winning_trades', 0)),
            "losing_trades": int(stats.get('losing_trades', 0)),
            "win_rate": round((int(stats.get('winning_trades', 0)) / int(stats.get('total_trades', 1))) * 100, 2),
            "total_pnl": float(stats.get('total_pnl', 0)),
            "avg_pnl": float(stats.get('avg_pnl', 0)),
            "open_positions": int(open_result[0]['open_positions']) if open_result else 0,
            "margin_available": float(balance_result[0]['margin_available']) if balance_result else 0,
            "margin_used": float(balance_result[0]['margin_used']) if balance_result else 0,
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
            pipeline_status['paper_trading'] = True
            
        elif pipeline_type == "live_trading":
            # Start live trading
            pipeline_status['live_trading'] = True
        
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
    """WebSocket for real-time updates"""
    await manager.connect(websocket)
    try:
        while True:
            # Send live updates every 5 seconds
            await asyncio.sleep(5)
            
            # Get latest market data
            market_data = await get_market_data()
            stats = await get_stats()
            
            # Broadcast to all connected clients
            await manager.broadcast({
                "type": "update",
                "market_data": market_data,
                "stats": stats,
                "timestamp": datetime.now().isoformat()
            })
            
    except WebSocketDisconnect:
        manager.disconnect(websocket)

# ============================================================================
# BACKGROUND TASKS
# ============================================================================

async def run_realtime_pipeline():
    """Run real-time pipeline in background"""
    try:
        from pipelines.realtime_data_pipeline import RealTimeDataPipeline
        pipeline = RealTimeDataPipeline()
        # Run cycles while active
        while pipeline_status['realtime']:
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

# ============================================================================
# STARTUP & SHUTDOWN
# ============================================================================

@app.on_event("startup")
async def startup_event():
    """Run on application startup"""
    logger.info("🚀 Trading Dashboard Starting...")
    logger.info(f"Dashboard URL: http://localhost:8000")
    logger.info(f"Trading Mode: {config.trading.mode}")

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
