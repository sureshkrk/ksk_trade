# 🚀 COMPLETE SETUP GUIDE - Trading System with Web Dashboard
## Production-Ready Installation (Start to Finish)

---

## 📋 TABLE OF CONTENTS

1. [System Requirements](#system-requirements)
2. [Backend Setup (Database & Python)](#backend-setup)
3. [Frontend Setup (Web Dashboard)](#frontend-setup)
4. [Running the Application](#running-the-application)
5. [Verification & Testing](#verification-testing)
6. [Troubleshooting](#troubleshooting)

---

## ✅ SYSTEM REQUIREMENTS

### Required Software:
- **PostgreSQL 12+** (Database)
- **Python 3.11 or 3.12** (Recommended, 3.13 may have compatibility issues)
- **pip** or **uv** (Package manager)
- **Git** (Optional, for version control)

### Recommended Hardware:
- **RAM**: 4GB minimum, 8GB recommended
- **Storage**: 2GB free space
- **Internet**: Required for market data

---

## 🗄️ PART 1: BACKEND SETUP (Database & Python)

### Step 1: Install PostgreSQL

#### Windows:
```bash
# Download from: https://www.postgresql.org/download/windows/
# Run installer and note down password
```

#### Linux (Ubuntu/Debian):
```bash
sudo apt update
sudo apt install postgresql postgresql-contrib
sudo systemctl start postgresql
```

#### macOS:
```bash
brew install postgresql
brew services start postgresql
```

### Step 2: Create Database

**First-Time Windows Setup: Add PostgreSQL to PATH**

If you get an error like `'psql' is not recognized`, you must add the PostgreSQL `bin` directory to your system's PATH.

1.  **Find the `bin` directory**: It's usually at `C:\Program Files\PostgreSQL\<Your-Version>\bin`. For example, `C:\Program Files\PostgreSQL\15\bin`.
2.  **Add to PATH**: Open PowerShell **as an Administrator** and run the following command, replacing the path with your actual one:
    ```powershell
    [Environment]::SetEnvironmentVariable("Path", [Environment]::GetEnvironmentVariable("Path", "Machine") + ";C:\Program Files\PostgreSQL\15\bin", "Machine")
    ```
3.  **Restart your terminal** for the change to take effect.

Now you can connect to PostgreSQL.

```bash
# Connect to PostgreSQL (default user: postgres)
psql -U postgres
```
# In PostgreSQL prompt:
CREATE DATABASE trading_db;
\q
```

### Step 3: Load Database Schema

```bash
# Navigate to extracted folder
cd path/to/trading_system_complete

# Run schema file
psql -U postgres -d trading_db -f sql/complete_trading_schema.sql

# Verify tables created
psql -U postgres -d trading_db -c "\dt"
```

**Expected Output**: You should see 80+ tables listed.

### Step 4: Add Manual Data

```bash
# Load initial configuration data
psql -U postgres -d trading_db -f sql/manual_inserts.sql
```

**Important**: Edit `sql/manual_inserts.sql` first to add your details:
- Your name and email
- Zerodha client ID
- API credentials

### Step 5: Install Python Dependencies

```bash
# Recommended: Create virtual environment
python -m venv trading_env

# Activate environment
# Windows:
trading_env\Scripts\activate
# Linux/Mac:
source trading_env/bin/activate

# Install dependencies
pip install -r requirements.txt

# If using uv (faster):
uv pip install -r requirements.txt
```

**Installation Time**: 2-5 minutes depending on internet speed.

### Step 6: Configure Environment Variables

```bash
# Copy template
cp .env.template .env

# Edit .env file with your details
nano .env  # or use any text editor
```

**Required in .env**:
```bash
# Database
DB_HOST=localhost
DB_PORT=5432
DB_NAME=trading_db
DB_USER=postgres
DB_PASSWORD=your_postgres_password

# Zerodha Credentials
ZERODHA_API_KEY=your_api_key
ZERODHA_API_SECRET=your_api_secret
ZERODHA_USER_ID=your_client_id

# Trading Settings
TRADING_MODE=PAPER  # Start with PAPER mode
DEFAULT_CAPITAL=500000.00
MAX_RISK_PER_TRADE=2.0
MAX_DAILY_LOSS=5.0
```

**Where to get Zerodha credentials**:
1. Login to https://kite.zerodha.com
2. Go to Apps → My Apps
3. Create new app
4. Note API Key and Secret

---

## 🌐 PART 2: FRONTEND SETUP (Web Dashboard)

### Step 1: Verify File Structure

```bash
# Check all files are present
ls -la

# You should see:
# - app.py
# - requirements.txt
# - .env
# - templates/ (7 HTML files)
# - static/ (css, js folders)
# - utils/ (backend code)
# - config/
# - pipelines/
# - sql/
```

### Step 2: Test Backend Connection

```bash
# Test database connection
python -c "from utils.database import db; print('DB Connected!' if db else 'Failed')"

# Expected output: DB Connected!
```

---

## 🎯 PART 3: RUNNING THE APPLICATION

### Step 1: Start the Web Application

```bash
# Make sure you're in the project folder
cd path/to/trading_system_complete

# Activate virtual environment (if created)
# Windows:
trading_env\Scripts\activate
# Linux/Mac:
source trading_env/bin/activate

# Run the application
python app.py
```

**Expected Output**:
```
================================================================================
🚀 TRADING DASHBOARD - STARTING
================================================================================
📊 Dashboard URL: http://localhost:8000
🔧 Trading Mode: PAPER
💡 Press CTRL+C to stop
================================================================================
INFO:     Started server process
INFO:     Uvicorn running on http://0.0.0.0:8000
```

### Step 2: Access Web Dashboard

1. Open your web browser
2. Go to: **http://localhost:8000**
3. You should see the Trading Dashboard!

**What You'll See**:
- Beautiful dark-themed dashboard
- Statistics cards (Total Trades, P&L, Win Rate, Open Positions)
- Pipeline control buttons
- Charts
- Recent trades table
- Open positions table

### Step 3: Test Pipeline Controls

In the dashboard:

1. **Click "Real-Time Data" → Start**
   - This will start collecting live market data every 3 minutes
   - Status should change to "Running"

2. **Click "Historical Data" → Run** (First time only)
   - This will fetch last 30 trading days
   - Takes 5-10 minutes
   - Only needs to run once

3. **Click "Paper Trading" → Start** (After historical data loads)
   - Enables simulated trading
   - No real money involved
   - Perfect for testing

---

## ✅ PART 4: VERIFICATION & TESTING

### Step 1: Verify Database Population

```bash
# Check if data is being collected
psql -U postgres -d trading_db -c "SELECT COUNT(*) FROM nifty_3m_candle;"

# Should show increasing count as data is collected
```

### Step 2: Check Logs

```bash
# Logs are created in logs/ folder
ls -la logs/

# View latest log
tail -f logs/app.log
```

### Step 3: Test Features

**In the Web Dashboard**:

1. ✅ **Dashboard**: Should show real-time stats
2. ✅ **Accounts**: Click sidebar → Should show your account
3. ✅ **Strategies**: Should list configured strategies
4. ✅ **Portfolio**: Shows P&L (will be empty initially)
5. ✅ **Trade History**: Shows all trades
6. ✅ **Charts**: Live Nifty chart

### Step 4: Monitor System Health

**Check CPU/Memory**:
```bash
# Linux/Mac:
top

# Windows:
Task Manager → Performance
```

**Normal Usage**:
- CPU: 5-15% when running pipelines
- RAM: 200-500 MB
- Disk: Minimal

---

## 🔧 PART 5: TROUBLESHOOTING

### Issue 1: "Port 8000 already in use"

**Solution**:
```bash
# Windows:
netstat -ano | findstr :8000
taskkill /PID <process_id> /F

# Linux/Mac:
lsof -ti:8000 | xargs kill -9

# OR use different port:
# Edit app.py, change port=8000 to port=8001
```

### Issue 2: "Database connection failed"

**Solution**:
```bash
# Check PostgreSQL is running
# Windows:
sc query postgresql

# Linux:
sudo systemctl status postgresql

# Verify credentials in .env
cat .env | grep DB_
```

### Issue 3: "Module not found" errors

**Solution**:
```bash
# Reinstall dependencies
pip install --force-reinstall -r requirements.txt

# Verify installation
pip list | grep fastapi
pip list | grep psycopg2
```

### Issue 4: "No data in charts"

**Solution**:
1. Run historical pipeline first: Click "Historical Data" → "Run"
2. Wait for 5-10 minutes
3. Check if market is open (9:15 AM - 3:30 PM on weekdays)
4. Verify Zerodha credentials in .env

### Issue 5: "WebSocket disconnected"

**Solution**:
- This is normal - it reconnects automatically
- If persistent, restart app.py

### Issue 6: "Permission denied" on Linux/Mac

**Solution**:
```bash
# Give execute permissions
chmod +x app.py
chmod -R 755 .

# OR run with sudo (not recommended)
sudo python app.py
```

---

## 📊 PART 6: NEXT STEPS

### After Successful Setup:

1. **Run Historical Backfill** (One-time)
   ```bash
   # OR run from terminal:
   python pipelines/historical_data_pipeline.py
   ```

2. **Let Real-Time Pipeline Run** (Continuous)
   - Start from dashboard
   - Collects data every 3 minutes
   - Populates all 150+ features

3. **Test Paper Trading** (2-4 weeks recommended)
   - Enable from dashboard
   - Monitor performance
   - Analyze results

4. **Enable Live Trading** (Only after thorough testing!)
   - Change TRADING_MODE=LIVE in .env
   - Start with small capital
   - Monitor closely

---

## 🎓 UNDERSTANDING THE SYSTEM

### What Runs Where:

**Backend (Python)**:
- `app.py` → Web server (FastAPI)
- `pipelines/` → Data collection
- `utils/database.py` → Database operations
- `utils/zerodha_client.py` → Zerodha API
- `config/settings.py` → Configuration

**Frontend (Web Browser)**:
- `templates/` → HTML pages
- `static/css/` → Styling
- `static/js/` → Interactive features
- Charts, tables, forms

**Database (PostgreSQL)**:
- 80+ tables storing all data
- Market data, trades, P&L, strategies
- Updated every 3 minutes

### Data Flow:

```
Zerodha API → Python Pipelines → PostgreSQL → FastAPI → Web Dashboard
     ↓              ↓                  ↓           ↓          ↓
Live Data → Processing/Calc → Storage → API → Display
```

---

## 🎯 QUICK REFERENCE

### Start Application:
```bash
python app.py
```

### Stop Application:
```bash
# Press CTRL+C in terminal
```

### Access Dashboard:
```
http://localhost:8000
```

### View Logs:
```bash
tail -f logs/app.log
```

### Check Database:
```bash
psql -U postgres -d trading_db
```

### Restart Everything:
```bash
# 1. Stop app (CTRL+C)
# 2. Restart
python app.py
```

---

## 📞 SUPPORT & HELP

### Common Commands:

```bash
# Check Python version
python --version

# Check PostgreSQL status
psql --version

# List installed packages
pip list

# Test database connection
psql -U postgres -d trading_db -c "SELECT 1;"

# View table structure
psql -U postgres -d trading_db -c "\d+ nifty_3m_candle"
```

---

## ✅ FINAL CHECKLIST

Before going live:

- [ ] PostgreSQL installed and running
- [ ] Database created and schema loaded
- [ ] Python dependencies installed
- [ ] .env file configured with correct credentials
- [ ] Manual data added (user, account, strategies)
- [ ] app.py starts without errors
- [ ] Dashboard accessible at localhost:8000
- [ ] Historical data backfilled
- [ ] Real-time pipeline running
- [ ] Paper trading tested for 2-4 weeks
- [ ] All features working (accounts, strategies, charts)

---

**Congratulations! Your complete trading system is now set up and running! 🎉**

For additional help, refer to:
- DATABASE_DOCUMENTATION.md - Complete database reference
- AUTOMATION_GUIDE.md - Signal generation & trading logic
- PYTHON_313_FIX.md - Troubleshooting guide

**Happy Trading! 📈💰**