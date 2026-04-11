# DATABASE GUIDE
**trading_db | PostgreSQL 16 | localhost:5432 | user: postgres | password: kskraju**

---

## DAILY DB TASKS

### Every Trading Day — 9:00 AM (before market opens)
The realtime pipeline fills `pre_market_sentiment` automatically at 09:15 IST.
If it fails or you want to override with manual values:
```sql
INSERT INTO pre_market_sentiment
    (trade_date, sgx_nifty, sgx_return, gap_up_down_points, gap_up_down_percent,
     pre_open_trend, news_sentiment_score, fii_net_position, dii_net_position,
     predicted_open_price, predicted_trend)
VALUES
    (CURRENT_DATE, 24500.00, 0.50, 120.00, 0.49, 'GAP_UP', 6.5, -500.00, 800.00, 24450.00, 'UP')
ON CONFLICT (trade_date) DO UPDATE SET
    sgx_nifty=EXCLUDED.sgx_nifty, sgx_return=EXCLUDED.sgx_return,
    gap_up_down_percent=EXCLUDED.gap_up_down_percent,
    pre_open_trend=EXCLUDED.pre_open_trend;
```
Source: SGX Nifty → https://www.sgx.com | FII/DII → https://www.nseindia.com/products-services/institutional-investment-in-securities

---

### Every Trading Day — After 5:00 PM
```sql
INSERT INTO fii_dii_data_daily
    (trade_date, fii_buy, fii_sell, dii_buy, dii_sell, net_flow)
VALUES
    (CURRENT_DATE, 5000.00, 4500.00, 3000.00, 2500.00, 1000.00)
ON CONFLICT (trade_date) DO UPDATE SET
    fii_buy=EXCLUDED.fii_buy, fii_sell=EXCLUDED.fii_sell,
    dii_buy=EXCLUDED.dii_buy,  dii_sell=EXCLUDED.dii_sell,
    net_flow=EXCLUDED.net_flow;
```
Source: https://www.nseindia.com → Market Data → FII/DII Activity

---

### Monthly — Start of Every Month
Fill the entire month's trading calendar at once.
```sql
INSERT INTO trading_calendar
    (trade_date, is_trading_day, is_holiday, is_expiry_day, expiry_type,
     market_open_time, market_close_time, pre_open_start, pre_open_end, holiday_name)
VALUES
-- Working day, no expiry
('2026-05-04', TRUE, FALSE, FALSE, NULL, '09:15:00', '15:30:00', '09:00:00', '09:08:00', NULL),
-- Weekly expiry (every Thursday)
('2026-05-07', TRUE, FALSE, TRUE, 'WEEKLY', '09:15:00', '15:30:00', '09:00:00', '09:08:00', NULL),
-- Holiday example
('2026-05-01', FALSE, TRUE, FALSE, NULL, NULL, NULL, NULL, NULL, 'Labour Day')
ON CONFLICT (trade_date) DO UPDATE SET is_holiday=EXCLUDED.is_holiday, is_expiry_day=EXCLUDED.is_expiry_day;
```
NSE holiday calendar: https://www.nseindia.com/products-services/equity-market-timings-holidays

---

### As Needed — Corporate Events / Budget Events
```sql
-- Corporate events (dividends, earnings, splits)
INSERT INTO nifty_corporate_events (symbol, event_type, event_date, impact, description)
VALUES ('RELIANCE', 'DIVIDEND', '2026-05-10', 'HIGH', 'Quarterly dividend Rs 10/share')
ON CONFLICT DO NOTHING;

-- Budget / macro events
INSERT INTO budget_and_macro_events (event_date, event_name, event_type, impact_level, previous_value, consensus_estimate)
VALUES ('2026-06-04', 'RBI MPC Decision', 'MONETARY_POLICY', 'CRITICAL', 6.50, 6.25);

-- Global events
INSERT INTO global_market_events (event_date, event_name, country, impact_on_india, description)
VALUES ('2026-05-06', 'US Fed Rate Decision', 'USA', 'HIGH', 'FOMC meeting');
```

---

## DAILY HEALTH CHECK QUERIES

Run these any time to check system status:

```sql
-- 1. Is today's data flowing?
SELECT MAX(candle_time) AS latest_candle, COUNT(*) AS candles_today
FROM nifty_3m_candle WHERE DATE(candle_time) = CURRENT_DATE;

-- 2. Master table completeness
SELECT COUNT(*) total_rows,
       COUNT(DISTINCT DATE(candle_time)) trading_days,
       ROUND(100.0 * SUM(CASE WHEN rsi_14 IS NOT NULL THEN 1 ELSE 0 END) / COUNT(*), 1) AS pct_with_rsi,
       MAX(candle_time) AS latest_row
FROM master_trading_feature_table;

-- 3. Today's pre-market sentiment
SELECT * FROM pre_market_sentiment WHERE trade_date = CURRENT_DATE;

-- 4. Current VIX and PCR
SELECT candle_time, close_price, vix_index, pcr, rsi_14
FROM master_trading_feature_table ORDER BY candle_time DESC LIMIT 1;

-- 5. Today's paper trades
SELECT trade_id, trade_direction, entry_price, exit_price, pnl_points, trade_status
FROM trade_execution_log WHERE DATE(trade_time) = CURRENT_DATE ORDER BY trade_time;

-- 6. Model accuracy last 30 days
SELECT model_version,
       COUNT(*) predictions,
       ROUND(100.0 * SUM(CASE WHEN trade_outcome = predicted_direction THEN 1 ELSE 0 END) / COUNT(*), 2) accuracy_pct
FROM model_predictions_log
WHERE prediction_time >= NOW() - INTERVAL '30 days'
GROUP BY model_version ORDER BY accuracy_pct DESC;

-- 7. Strategy performance
SELECT * FROM v_active_strategies_performance;

-- 8. Current market regime
SELECT * FROM v_current_market_regime;
```

---

## TABLE REFERENCE — 75 TABLES

### Auto-Filled by Realtime Pipeline (every 3 min)
| Table | What fills it |
|---|---|
| `nifty_3m_candle` | `realtime_data_pipeline.py` — OHLCV + all indicators |
| `master_trading_feature_table` | `realtime_data_pipeline.py` + DB trigger — 333 columns |
| `pre_market_sentiment` | `realtime_data_pipeline.py` — once at 09:15 IST |

### Auto-Filled End of Day
| Table | What fills it |
|---|---|
| `nifty_daywise_data` | `realtime_data_pipeline.py` — auto at 15:31 IST |
| `nifty_sr_actuals` | `scripts/daily_nifty_job.py` — 3:50 PM |
| `nifty_metrics_daily` | `scripts/daily_nifty_job.py` — EOD |
| `strategy_performance_summary` | `scripts/nightly_maintenance.py` — post-EOD |

### Auto-Filled by Historical Pipeline (one-time / weekly refresh)
| Table | Rows |
|---|---|
| `nifty_3m_candle` | ~3,625 (30 days × ~120 candles) |
| `nifty_daywise_data` | 30 rows |
| `nifty_sr_actuals` | 30 rows |
| `nifty_metrics_daily` | 30 rows |
| `pre_market_sentiment` | 27 rows |
| `instrument_master` | 67,955 rows |
| `trading_calendar` | 77 rows |

### Auto-Filled by ML Pipeline
| Table | What fills it |
|---|---|
| `model_training_datasets` | Training data snapshots |
| `model_predictions_log` | Every prediction |
| `model_versioning_log` | Model saves + accuracy |
| `feature_importance_log` | Feature importance per model |
| `feature_drift_monitor` | Distribution drift detection |

### Auto-Filled by Trading Engine
| Table | What fills it |
|---|---|
| `trade_execution_log` | All paper + live trades |
| `user_level_trade_log` | Per-user trade records |
| `charges_breakdown_per_trade` | Brokerage/taxes |
| `slippage_and_execution_quality` | Execution metrics |
| `stoploss_target_tracker` | S/L and target hits |
| `drawdown_tracking` | Drawdown per session |
| `market_regime_state` | Current regime snapshot |

### Fill Manually
| Table | Schedule |
|---|---|
| `pre_market_sentiment` | Daily 9:00 AM (auto-filled by pipeline, override if needed) |
| `fii_dii_data_daily` | Daily after 5 PM |
| `trading_calendar` | Monthly |
| `nifty_corporate_events` | As announced |
| `budget_and_macro_events` | Weekly |
| `global_market_events` | Weekly |
| `user_master` | One-time setup |
| `trading_account_master` | One-time setup |

### Pre-Seeded Reference Data (do not modify)
| Table | Rows | Purpose |
|---|---|---|
| `strategy_master` | 17 | Trading strategies |
| `trading_account_master` | 11 | Broker accounts |
| `user_risk_profiles` | 10 | Risk settings |
| `user_master` | 10 | User accounts |
| `risk_management_config` | 2 | Global risk rules |

---

## IMPORTANT COLUMN NAMES (actual names in the live DB)

### instrument_master
```
instrument_token, exchange_token, symbol (NOT NULL), tradingsymbol, name,
last_price, expiry_date, strike_price, lot_size, tick_size,
exchange, segment, instrument_type, is_active, updated_at
```
Note: NOT `expiry`, NOT `strike`, NOT `last_updated`

### nifty_3m_candle UNIQUE KEY
```
candle_time  (UNIQUE — use ON CONFLICT (candle_time))
```
Key columns: `open_price, high_price, low_price, close_price, volume,
vwap, rsi_14, adx_14, atr_14, ema_5, ema_20, ema_50, ma_8, ma_21,
day_open, day_high, day_low, day_close, pre_open_gap, vix_index,
pcr, total_oi, oi_ce, oi_pe, ltp_ce, ltp_pe, strike_price,
rolling_vol_5, rolling_corr_price_volume, lag_close_1/2/3,
day_of_week, minutes_since_open, time_block, is_expiry,
buy_volume, sell_volume, close_return, candle_body, candle_wick`

### nifty_daywise_data UNIQUE KEY
```
candle_date  (UNIQUE)
```
Note: volumne MA columns are `bigint` — must cast to int64 before INSERT:
`volume_ma_5`, `volume_ma_20`

### master_trading_feature_table UNIQUE KEY
```
candle_time  (UNIQUE)
```
Note: `pre_open_gap` does NOT exist in this table (it lives in nifty_3m_candle and nifty_daywise_data only)

---

## DB TRIGGER

The trigger `trg_calculate_master_features` on `master_trading_feature_table`
auto-calculates: pivot points, support/resistance, trend direction, signal confidence.

Check it is active:
```sql
SELECT tgname, tgenabled FROM pg_trigger
WHERE tgrelid = 'master_trading_feature_table'::regclass;
```
Should show `trg_calculate_master_features` with `tgenabled = 'O'` (enabled).

If missing, re-apply:
```sql
\i sql/fix_trigger.sql
```

---

## 8 VIEWS (read-only)

| View | Use |
|---|---|
| `v_active_strategies_performance` | Strategy win rates |
| `v_current_market_regime` | Current market state |
| `v_model_prediction_accuracy` | Model accuracy |
| `v_open_positions` | Open trades right now |
| `v_todays_trading_activity` | Today's trade summary |
| `v_user_portfolio_summary` | Portfolio overview |
| `vw_latest_features` | Most recent feature row |
| `vw_feature_quality` | Feature completeness % |

---

## ONE-TIME SETUP (already done — for reference)

```bash
# Create DB
createdb -U postgres trading_db

# Apply schema
psql -U postgres -d trading_db -f sql/COMPLETE_TRADING_SYSTEM_SCHEMA.sql

# Fix trigger (if needed)
psql -U postgres -d trading_db -f sql/fix_trigger.sql

# Fill 30 days of historical data
python scripts/populate_training_data.py --no-zerodha --days 30
```
