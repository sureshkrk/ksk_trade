# WSL + Docker Runbook (Trading System New Arc)

## 1) What was re-verified against trading_system_complete

### Startup flow
- `trading_system_complete/app.py` starts correctly and reaches FastAPI startup.
- `trading_system_new_arc/app.py` now also starts correctly through router load, DB check, and startup hooks.
- A startup failure in new arc was fixed: Uvicorn module lookup conflict (`app:app`) was replaced with direct app object startup (`uvicorn.run(app, ...)`).

### API flow parity (high-level)
New arc currently has:
- Dashboard routes (`/`, `/api/stats`, `/api/health`, candles/daywise/events)
- Pipeline routes (`/api/pipeline/*`)
- Trading routes (`/api/trading/*`)
- Zerodha routes (`/api/zerodha/*`)

Legacy complete additionally has route families that are not yet fully ported:
- Extended manual data workflows (`routers/manual_data_router.py`)
- Extended NIFTY analytics/reporting endpoints (`routers/nifty_endpoints.py`)
- Some expanded trading/live endpoints in `routers/trading_router.py`

If you want strict 1:1 endpoint parity, port these remaining router families into new arc.

## 2) Prerequisites for WSL-only usage

## Windows side (one time)
1. Install WSL2 + Ubuntu:
   - `wsl --install -d Ubuntu`
2. Install Docker Desktop.
3. In Docker Desktop:
   - Enable "Use the WSL 2 based engine".
   - Enable WSL integration for your Ubuntu distro.
4. Restart Windows after setup.

## WSL side (one time)
1. Open Ubuntu.
2. Verify Docker access:
   - `docker --version`
   - `docker compose version`
3. Optional but recommended: keep code under Linux filesystem for better file I/O:
   - `~/projects/TRADING_SYSTEM_PRODUCTION/trading_system_new_arc`

You can still run from `/mnt/c/...`, but it is usually slower.

## 3) First-time setup in WSL (new arc)

1. Open WSL terminal and move to project:
   - `cd /mnt/c/Users/USER/OneDrive/Desktop/TRADING_SYSTEM_PRODUCTION/trading_system_new_arc`

2. Create env file:
   - `cp .env.template .env`

3. Edit `.env` and set at least:
   - `DB_HOST=db`
   - `DB_PORT=5432`
   - `DB_NAME=trading_db`
   - `DB_USER=postgres`
   - `DB_PASSWORD=kskraju`
   - `TRADING_MODE=PAPER`
   - Zerodha keys/secrets/tokens as needed

4. Build and start containers:
   - `docker compose up -d --build`

5. Verify services:
   - `docker compose ps`
   - `docker compose logs -f db`
   - `docker compose logs -f app`

6. Open app:
   - `http://localhost:8000`

## 4) Daily run (WSL-only)

From WSL inside `trading_system_new_arc`:
1. Start stack:
   - `docker compose up -d`
2. Follow logs when needed:
   - `docker compose logs -f app`
3. Stop stack:
   - `docker compose down`

If you also want DB data to persist forever, keep the named volume (`pgdata`) as-is.

## 5) Useful operations

### Rebuild app after code changes
- `docker compose up -d --build app`

### Full restart
- `docker compose down`
- `docker compose up -d --build`

### Run tests from WSL host (without container)
- `python -m pytest tests/ -q --no-cov`

### Run tests inside container
- `docker compose exec app python -m pytest tests/ -q --no-cov`

## 6) Known operational notes

1. Port 8000 conflict
- If startup fails with "address already in use", free the process using 8000 before running.
- In Windows PowerShell:
  - `Get-NetTCPConnection -LocalPort 8000 -State Listen`
  - `Stop-Process -Id <PID> -Force`

2. Zerodha auth in container/WSL
- Browser-based auto-login may be easier on host Windows than in headless container.
- Practical pattern:
  - Generate token from host login flow.
  - Put token in `.env` (`ZERODHA_ACCESS_TOKEN=...`).
  - Restart app container.

3. FastAPI deprecation warning
- `@app.on_event("startup"/"shutdown")` works but shows warnings.
- Optional later cleanup: migrate to lifespan handlers.

## 7) Recommended next parity tasks

To match `trading_system_complete` more closely:
1. Port manual data APIs and forms from `routers/manual_data_router.py`.
2. Port NIFTY analytics APIs from `routers/nifty_endpoints.py`.
3. Add any missing live-trading/reporting endpoints from legacy `trading_router.py`.
4. Re-run endpoint parity check after each port.

## 8) Quick command bundle for next time (WSL only)

- `cd /mnt/c/Users/USER/OneDrive/Desktop/TRADING_SYSTEM_PRODUCTION/trading_system_new_arc`
- `docker compose up -d`
- `docker compose logs -f app`

Then open `http://localhost:8000`.
