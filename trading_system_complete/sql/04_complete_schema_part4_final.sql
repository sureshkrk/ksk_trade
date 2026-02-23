-- ============================================================================
-- PART 4: MASTER FEATURE TABLE & SYSTEM HEALTH TABLES
-- ============================================================================

-- ============================================================================
-- TABLE: master_trading_feature_table
-- PURPOSE: UNIFIED feature store for model training and live prediction
-- STATUS: AUTO-FILLED - Complete feature pipeline
-- CRITICAL: This is the MAIN table for ML model training and inference
-- ============================================================================
CREATE TABLE master_trading_feature_table (
    id BIGSERIAL PRIMARY KEY,
    candle_time TIMESTAMP NOT NULL UNIQUE,
    
    -- Basic OHLC
    open_price NUMERIC(10, 2),
    high_price NUMERIC(10, 2),
    low_price NUMERIC(10, 2),
    close_price NUMERIC(10, 2),
    volume BIGINT,
    vwap NUMERIC(10, 2),
    
    -- Technical Indicators
    rsi_14 NUMERIC(5, 2),
    adx_14 NUMERIC(5, 2),
    atr_14 NUMERIC(10, 2),
    supertrend_value NUMERIC(10, 2),
    ema_5 NUMERIC(10, 2),
    ema_20 NUMERIC(10, 2),
    ema_50 NUMERIC(10, 2),
    ma_8 NUMERIC(10, 2),
    ma_21 NUMERIC(10, 2),
    
    -- Intraday Features
    day_open NUMERIC(10, 2),
    day_high NUMERIC(10, 2),
    day_low NUMERIC(10, 2),
    day_close NUMERIC(10, 2),
    close_return NUMERIC(10, 4),
    candle_body NUMERIC(10, 2),
    candle_wick NUMERIC(10, 2),
    
    -- Lag Features
    lag_close_1 NUMERIC(10, 2),
    lag_close_2 NUMERIC(10, 2),
    lag_close_3 NUMERIC(10, 2),
    
    -- Volatility Features
    rolling_vol_5 NUMERIC(10, 4),
    rolling_vol_10 NUMERIC(10, 4),
    rolling_vol_20 NUMERIC(10, 4),
    rolling_corr_price_volume NUMERIC(10, 4),
    rolling_corr_price_oi NUMERIC(10, 4),
    price_range NUMERIC(10, 2),
    atr_percent NUMERIC(10, 4),
    
    -- Options Data - OI Features
    oi_ce BIGINT,
    oi_pe BIGINT,
    oi_change_ce BIGINT,
    oi_change_pe BIGINT,
    oi_percent_change_ce NUMERIC(10, 4),
    oi_percent_change_pe NUMERIC(10, 4),
    oi_momentum_ce NUMERIC(10, 4),
    oi_momentum_pe NUMERIC(10, 4),
    oi_skewness NUMERIC(10, 4),
    total_oi BIGINT,
    
    -- Options Data - PCR
    pcr NUMERIC(10, 4),
    change_in_pcr NUMERIC(10, 4),
    max_oi_strike_ce NUMERIC(10, 2),
    max_oi_strike_pe NUMERIC(10, 2),
    
    -- Options Data - IV Features
    iv_ce NUMERIC(10, 4),
    iv_pe NUMERIC(10, 4),
    iv_change_ce NUMERIC(10, 4),
    iv_change_pe NUMERIC(10, 4),
    iv_skewness NUMERIC(10, 4),
    
    -- Options Data - Greeks
    delta_ce NUMERIC(10, 6),
    delta_pe NUMERIC(10, 6),
    gamma_ce NUMERIC(10, 6),
    gamma_pe NUMERIC(10, 6),
    theta_ce NUMERIC(10, 6),
    theta_pe NUMERIC(10, 6),
    vega_ce NUMERIC(10, 6),
    vega_pe NUMERIC(10, 6),
    
    -- Options Data - Strike & Premium
    strike_price NUMERIC(10, 2),
    ltp_ce NUMERIC(10, 2),
    ltp_pe NUMERIC(10, 2),
    volume_ce BIGINT,
    volume_pe BIGINT,
    vwap_ce NUMERIC(10, 2),
    vwap_pe NUMERIC(10, 2),
    
    -- Order Flow Features
    buy_volume BIGINT,
    sell_volume BIGINT,
    order_imbalance_ratio NUMERIC(10, 4),
    aggressive_buy_volume BIGINT,
    aggressive_sell_volume BIGINT,
    cumulative_volume_delta BIGINT,
    liquidity_score NUMERIC(5, 2),
    spread_points NUMERIC(10, 2),
    bid_volume_total BIGINT,
    ask_volume_total BIGINT,
    
    -- Market Breadth
    advance_decline_ratio NUMERIC(10, 4),
    market_breadth_score NUMERIC(5, 2),
    nifty_trend_strength NUMERIC(5, 2),
    intraday_volatility NUMERIC(10, 4),
    realized_volatility_5 NUMERIC(10, 4),
    realized_volatility_15 NUMERIC(10, 4),
    
    -- Volatility Regime
    volatility_percentile NUMERIC(5, 2),
    volatility_regime VARCHAR(20),
    regime_change_flag BOOLEAN DEFAULT false,
    
    -- Market Regime
    trend_strength_score NUMERIC(5, 2),
    range_bound_score NUMERIC(5, 2),
    breakout_probability NUMERIC(5, 2),
    mean_reversion_probability NUMERIC(5, 2),
    regime_confidence NUMERIC(5, 2),
    
    -- Global Market Features
    dow_return NUMERIC(10, 4),
    nasdaq_return NUMERIC(10, 4),
    sp500_return NUMERIC(10, 4),
    nikkei_return NUMERIC(10, 4),
    hang_seng_return NUMERIC(10, 4),
    usd_inr NUMERIC(10, 4),
    crude_oil_price NUMERIC(10, 2),
    gold_price NUMERIC(10, 2),
    us_bond_10y_yield NUMERIC(5, 4),
    dollar_index_dxy NUMERIC(10, 4),
    global_sentiment_score NUMERIC(5, 2),
    
    -- Pre-Market & Sentiment
    sgx_return NUMERIC(10, 4),
    gap_up_down_percent NUMERIC(5, 2),
    predicted_open_price NUMERIC(10, 2),
    predicted_trend VARCHAR(20),
    news_sentiment_score NUMERIC(5, 2),
    volatility_impact_score NUMERIC(5, 2),
    macro_event_impact NUMERIC(5, 2),
    unexpected_news_impact NUMERIC(5, 2),
    
    -- Time Features
    days_to_expiry INTEGER,
    is_expiry BOOLEAN DEFAULT false,
    time_block VARCHAR(20),
    minutes_since_open INTEGER,
    day_of_week INTEGER,
    
    -- VIX & Volatility Metrics
    vix_index NUMERIC(10, 2),
    volatility_zscore NUMERIC(10, 4),
    atr_percentile NUMERIC(5, 2),
    vix_percentile NUMERIC(5, 2),
    
    -- Feature Drift Monitoring
    feature_drift_score NUMERIC(5, 2),
    drift_flag BOOLEAN DEFAULT false,
    
    -- Risk & Position Sizing
    capital_available NUMERIC(15, 2),
    risk_per_trade_percent NUMERIC(5, 2),
    volatility_adjustment_factor NUMERIC(5, 2),
    liquidity_adjustment_factor NUMERIC(5, 2),
    confidence_adjustment_factor NUMERIC(5, 2),
    final_position_size_percent NUMERIC(5, 2),
    margin_required NUMERIC(15, 2),
    leverage_used NUMERIC(5, 2),
    
    -- Portfolio Greeks
    net_delta NUMERIC(15, 6),
    net_gamma NUMERIC(15, 6),
    net_theta NUMERIC(15, 6),
    net_vega NUMERIC(15, 6),
    margin_used NUMERIC(15, 2),
    margin_available NUMERIC(15, 2),
    portfolio_heat_percent NUMERIC(5, 2),
    
    -- Model Prediction Features
    signal_direction VARCHAR(10), -- BUY, SELL, HOLD
    signal_confidence NUMERIC(5, 2),
    predicted_move_points NUMERIC(10, 2),
    predicted_move_percent NUMERIC(5, 2),
    recommended_strike NUMERIC(10, 2),
    recommended_option_type VARCHAR(2),
    recommended_expiry DATE,
    entry_price_expected NUMERIC(10, 2),
    stop_loss_expected NUMERIC(10, 2),
    target_expected NUMERIC(10, 2),
    trailing_sl_points NUMERIC(10, 2),
    model_prediction VARCHAR(20),
    model_probability NUMERIC(5, 2),
    
    -- Execution Quality Metrics
    execution_latency_ms INTEGER,
    slippage_points NUMERIC(10, 2),
    slippage_percent NUMERIC(5, 2),
    execution_quality_score NUMERIC(5, 2),
    
    -- Outcome Features (for training)
    trade_outcome VARCHAR(20), -- WIN, LOSS, BREAKEVEN
    pnl_points NUMERIC(10, 2),
    pnl_percent NUMERIC(5, 2),
    max_favourable_excursion NUMERIC(10, 2),
    max_adverse_excursion NUMERIC(10, 2),
    
    -- Error Analysis
    prediction_correct BOOLEAN,
    error_type VARCHAR(50),
    regime_change_flag_exit BOOLEAN,
    retrain_trigger BOOLEAN DEFAULT false,
    
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_master_feature_time ON master_trading_feature_table(candle_time DESC);
CREATE INDEX idx_master_feature_signal ON master_trading_feature_table(signal_direction);
CREATE INDEX idx_master_feature_outcome ON master_trading_feature_table(trade_outcome);
CREATE INDEX idx_master_feature_retrain ON master_trading_feature_table(retrain_trigger);

COMMENT ON TABLE master_trading_feature_table IS 'MAIN TABLE - Complete feature store for ML';

-- ============================================================================
-- SYSTEM HEALTH & MONITORING TABLES
-- ============================================================================

-- ============================================================================
-- TABLE: system_health_logs
-- PURPOSE: Monitor system component health
-- STATUS: AUTO-FILLED - Health checks
-- ============================================================================
CREATE TABLE system_health_logs (
    id BIGSERIAL PRIMARY KEY,
    ts TIMESTAMP NOT NULL,
    component VARCHAR(100), -- DATABASE, API, WEBSOCKET, MODEL, PIPELINE
    status VARCHAR(20), -- HEALTHY, DEGRADED, DOWN
    latency_ms INTEGER,
    error_message TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_system_health_ts ON system_health_logs(ts DESC);
CREATE INDEX idx_system_health_component ON system_health_logs(component);

COMMENT ON TABLE system_health_logs IS 'AUTO-FILLED - System health monitoring';

-- ============================================================================
-- TABLE: api_rate_limit_logs
-- PURPOSE: Track API rate limiting
-- STATUS: AUTO-FILLED - API calls
-- ============================================================================
CREATE TABLE api_rate_limit_logs (
    id BIGSERIAL PRIMARY KEY,
    ts TIMESTAMP NOT NULL,
    api_name VARCHAR(100), -- ZERODHA, NSE, MARKET_DATA
    calls INTEGER,
    limit_hit BOOLEAN DEFAULT false,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_api_rate_limit_ts ON api_rate_limit_logs(ts DESC);

COMMENT ON TABLE api_rate_limit_logs IS 'AUTO-FILLED - API rate limit tracking';

-- ============================================================================
-- TRIGGERS FOR AUTOMATIC TIMESTAMP UPDATES
-- ============================================================================

-- Function to update updated_at column
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = CURRENT_TIMESTAMP;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- Apply triggers
CREATE TRIGGER update_user_master_timestamp BEFORE UPDATE ON user_master
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_trading_account_timestamp BEFORE UPDATE ON trading_account_master
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_strategy_master_timestamp BEFORE UPDATE ON strategy_master
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_live_predictions_timestamp BEFORE UPDATE ON live_trade_predictions_execution
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_trade_execution_timestamp BEFORE UPDATE ON trade_execution_log
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_user_trade_log_timestamp BEFORE UPDATE ON user_level_trade_log
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_daily_ledger_timestamp BEFORE UPDATE ON user_daily_trading_pnl_ledger
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_broker_orderbook_timestamp BEFORE UPDATE ON broker_orderbook_raw
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

-- ============================================================================
-- VIEWS FOR EASY QUERYING
-- ============================================================================

-- View: Active Strategies Performance
CREATE OR REPLACE VIEW v_active_strategies_performance AS
SELECT 
    sm.strategy_id,
    sm.strategy_name,
    sm.strategy_type,
    sm.is_active,
    sps.total_trades,
    sps.winning_trades,
    sps.losing_trades,
    sps.win_rate_percent,
    sps.avg_profit_points,
    sps.avg_loss_points,
    sps.sharpe_ratio,
    sps.max_drawdown_percent
FROM strategy_master sm
LEFT JOIN strategy_performance_summary sps ON sm.strategy_id = sps.strategy_id
WHERE sm.is_active = true;

-- View: User Portfolio Summary
CREATE OR REPLACE VIEW v_user_portfolio_summary AS
SELECT 
    um.user_id,
    um.user_name,
    um.email,
    tam.account_id,
    tam.broker_name,
    tam.margin_available,
    COUNT(DISTINCT utl.trade_id) as total_trades,
    SUM(CASE WHEN utl.net_pnl > 0 THEN 1 ELSE 0 END) as winning_trades,
    SUM(utl.net_pnl) as total_pnl,
    AVG(utl.net_pnl) as avg_pnl_per_trade
FROM user_master um
LEFT JOIN trading_account_master tam ON um.user_id = tam.user_id
LEFT JOIN user_level_trade_log utl ON um.user_id = utl.user_id
GROUP BY um.user_id, um.user_name, um.email, tam.account_id, tam.broker_name, tam.margin_available;

-- View: Today's Trading Activity
CREATE OR REPLACE VIEW v_todays_trading_activity AS
SELECT 
    DATE(trade_time) as trade_date,
    COUNT(*) as total_trades,
    SUM(CASE WHEN trade_status = 'CLOSED' AND pnl_points > 0 THEN 1 ELSE 0 END) as winning_trades,
    SUM(CASE WHEN trade_status = 'CLOSED' AND pnl_points < 0 THEN 1 ELSE 0 END) as losing_trades,
    SUM(pnl_points) as total_pnl_points,
    AVG(pnl_points) as avg_pnl_points,
    MAX(pnl_points) as best_trade,
    MIN(pnl_points) as worst_trade
FROM trade_execution_log
WHERE DATE(trade_time) = CURRENT_DATE
GROUP BY DATE(trade_time);

-- View: Current Market Regime
CREATE OR REPLACE VIEW v_current_market_regime AS
SELECT 
    mrs.candle_time,
    mrs.regime_label,
    mrs.trend_strength_score,
    mrs.range_bound_score,
    vrc.volatility_regime,
    vrc.volatility_percentile,
    vd.close as vix_close
FROM market_regime_state mrs
LEFT JOIN volatility_regime_classification vrc ON mrs.candle_time = vrc.candle_time
LEFT JOIN vix_data_3min vd ON mrs.candle_time = vd.ts
ORDER BY mrs.candle_time DESC
LIMIT 1;

-- View: Open Positions
CREATE OR REPLACE VIEW v_open_positions AS
SELECT 
    te.trade_id,
    te.trade_time,
    te.strategy_name,
    te.trade_direction,
    te.option_type,
    te.strike_price,
    te.entry_price,
    te.sl_price,
    te.target_price,
    te.quantity,
    im.symbol,
    im.expiry_date
FROM trade_execution_log te
LEFT JOIN instrument_master im ON te.strike_price = im.strike_price 
    AND te.option_type = im.option_type
WHERE te.trade_status = 'OPEN'
ORDER BY te.trade_time DESC;

-- View: Model Prediction Accuracy
CREATE OR REPLACE VIEW v_model_prediction_accuracy AS
SELECT 
    model_version,
    COUNT(*) as total_predictions,
    SUM(CASE WHEN prediction_correct = true THEN 1 ELSE 0 END) as correct_predictions,
    ROUND(100.0 * SUM(CASE WHEN prediction_correct = true THEN 1 ELSE 0 END) / COUNT(*), 2) as accuracy_percent,
    AVG(confidence_score) as avg_confidence,
    COUNT(CASE WHEN model_retrain_required = true THEN 1 END) as retrain_required_count
FROM prediction_error_analysis
GROUP BY model_version
ORDER BY accuracy_percent DESC;

-- ============================================================================
-- INITIAL SAMPLE DATA (OPTIONAL - for testing)
-- ============================================================================

-- Insert sample user
INSERT INTO user_master (user_name, email, mobile_number, default_capital) VALUES
('Admin User', 'admin@trading.com', '9999999999', 500000.00)
ON CONFLICT DO NOTHING;

-- Insert sample risk profile
INSERT INTO user_risk_profiles (user_id, risk_level, max_capital, max_drawdown_allowed) VALUES
(1, 'MODERATE', 500000.00, 10.00)
ON CONFLICT DO NOTHING;

-- Insert sample strategy
INSERT INTO strategy_master (strategy_name, strategy_type, description, min_confidence_threshold) VALUES
('Momentum Breakout', 'INTRADAY', 'Momentum-based breakout strategy for options', 70.00),
('Mean Reversion', 'INTRADAY', 'Mean reversion strategy in range-bound markets', 65.00),
('Trend Following', 'SWING', 'Trend following strategy for positional trades', 75.00)
ON CONFLICT DO NOTHING;

-- Insert sample risk management config
INSERT INTO risk_management_config (rule_name, max_risk_per_trade_percent, max_daily_loss_percent, max_open_trades) VALUES
('Default Risk Rules', 2.00, 5.00, 5)
ON CONFLICT DO NOTHING;

-- Insert some trading calendar holidays for 2025
INSERT INTO trading_calendar (trade_date, is_trading_day, is_holiday, holiday_name) VALUES
('2025-01-26', false, true, 'Republic Day'),
('2025-03-14', false, true, 'Holi'),
('2025-04-18', false, true, 'Good Friday'),
('2025-05-01', false, true, 'May Day'),
('2025-08-15', false, true, 'Independence Day'),
('2025-10-02', false, true, 'Gandhi Jayanti'),
('2025-12-25', false, true, 'Christmas')
ON CONFLICT DO NOTHING;

-- ============================================================================
-- SCHEMA COMPLETION SUMMARY
-- ============================================================================

/*
================================================================================
COMPLETE TABLE INVENTORY - PRODUCTION READY
================================================================================

TOTAL TABLES CREATED: 80+

CATEGORY BREAKDOWN:
-------------------

1. USER & ACCOUNT MANAGEMENT (6 tables)
   - user_master (MANUAL FILL)
   - trading_account_master (MANUAL FILL)
   - user_broker_tokens (AUTO-FILLED)
   - user_risk_profiles (MANUAL FILL)
   - subscription_and_billing (AUTO-FILLED)
   - capital_and_fund_flow (MANUAL/AUTO)

2. REFERENCE & CONFIGURATION (5 tables)
   - instrument_master (AUTO-FILLED from Zerodha)
   - trading_calendar (MANUAL FILL)
   - strategy_master (MANUAL FILL)
   - risk_management_config (MANUAL FILL)
   - model_versioning_log (AUTO-FILLED)

3. CORE MARKET DATA (3 tables)
   - nifty_3m_candle (AUTO-FILLED)
   - nifty_3m_options (AUTO-FILLED)
   - nifty_daywise_data (AUTO-FILLED)

4. GLOBAL & PRE-MARKET (3 tables)
   - global_market_3m (AUTO-FILLED)
   - pre_market_sentiment (AUTO-FILLED)
   - market_internal_indicators_3m (AUTO-FILLED)

5. OPTIONS MICROSTRUCTURE (2 tables)
   - options_chain_snapshot_3m (AUTO-FILLED)
   - liquidity_and_orderflow_3m (AUTO-FILLED)

6. NEWS & EVENTS (4 tables)
   - news_and_events (AUTO-FILLED)
   - budget_and_macro_events (MANUAL FILL)
   - news_sentiment_feed (AUTO-FILLED)
   - twitter_sentiment_nifty (AUTO-FILLED)

7. REGIME CLASSIFICATION (2 tables)
   - volatility_regime_classification (AUTO-FILLED)
   - market_regime_state (AUTO-FILLED)

8. MARKET BREADTH & IMPACT (7 tables)
   - top_gainers_3min (AUTO-FILLED)
   - top_losers_3min (AUTO-FILLED)
   - market_breadth_3min (AUTO-FILLED)
   - nifty_constituent_impact_3min (AUTO-FILLED)
   - sector_strength_3min (AUTO-FILLED)
   - fii_dii_intraday (AUTO-FILLED)
   - nifty_direction_signal (AUTO-FILLED)

9. ADDITIONAL MARKET DATA (12 tables)
   - market_depth_3min
   - nifty_futures_data_3min
   - pcr_oi_3min
   - vix_data_3min
   - global_indices_3min
   - currency_data_3min
   - bond_yield_data
   - crude_gold_3min
   - fii_dii_data_daily
   - nifty_market_breadth_3min
   - sectoral_indices_3min
   - gainer_loser_impact_on_nifty

10. MODEL & PREDICTIONS (5 tables)
    - model_predictions_log (AUTO-FILLED)
    - model_training_datasets (MANUAL FILL)
    - feature_importance_log (AUTO-FILLED)
    - feature_drift_monitor (AUTO-FILLED)
    - live_trade_predictions_execution (AUTO-FILLED)

11. TRADE EXECUTION (6 tables)
    - trade_execution_log (AUTO-FILLED)
    - prediction_error_analysis (AUTO-FILLED)
    - broker_orderbook_raw (AUTO-FILLED)
    - slippage_and_execution_quality (AUTO-FILLED)
    - stoploss_target_tracker (AUTO-FILLED)
    - position_sizing_decisions (AUTO-FILLED)

12. USER TRADING & P&L (4 tables)
    - user_level_trade_log (AUTO-FILLED)
    - charges_breakdown_per_trade (AUTO-FILLED)
    - user_daily_trading_pnl_ledger (AUTO-FILLED)
    - drawdown_tracking (AUTO-FILLED)

13. STRATEGY PERFORMANCE (4 tables)
    - strategy_performance_summary (AUTO-FILLED)
    - margin_utilization_log (AUTO-FILLED)
    - trade_mistake_journal (MANUAL FILL)
    - retraining_schedule (AUTO-FILLED)

14. PORTFOLIO MANAGEMENT (2 tables)
    - portfolio_exposure_tracking (AUTO-FILLED)
    - trading_knowledge_library (MANUAL FILL)
    - execution_playbooks (MANUAL FILL)

15. MASTER FEATURE STORE (1 table) ⭐ MOST IMPORTANT
    - master_trading_feature_table (AUTO-FILLED)

16. SYSTEM MONITORING (2 tables)
    - system_health_logs (AUTO-FILLED)
    - api_rate_limit_logs (AUTO-FILLED)

================================================================================
TABLES REQUIRING MANUAL POPULATION:
================================================================================
1. user_master - Add your user account
2. trading_account_master - Link Zerodha account
3. user_risk_profiles - Set risk parameters
4. trading_calendar - Add holidays and trading days
5. strategy_master - Define trading strategies
6. risk_management_config - Set risk rules
7. budget_and_macro_events - Add economic events
8. model_training_datasets - Track training data
9. trade_mistake_journal - Manual trade reviews
10. trading_knowledge_library - Knowledge base
11. execution_playbooks - Strategy playbooks

ALL OTHER TABLES ARE AUTO-POPULATED BY PIPELINES

================================================================================
*/

-- Grant permissions (adjust as needed)
-- GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO your_database_user;
-- GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO your_database_user;

-- End of Schema Creation
