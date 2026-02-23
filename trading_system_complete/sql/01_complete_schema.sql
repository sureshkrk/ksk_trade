-- ============================================================================
-- NIFTY OPTIONS TRADING APPLICATION - COMPLETE DATABASE SCHEMA
-- PostgreSQL Production-Ready Schema
-- Multi-User, Institutional-Grade Trading System
-- ============================================================================

-- Enable required extensions
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pg_trgm";

-- ============================================================================
-- DROP ALL TABLES IN CORRECT ORDER (Handle Dependencies)
-- ============================================================================

DROP TABLE IF EXISTS prediction_error_analysis CASCADE;
DROP TABLE IF EXISTS live_trade_predictions_execution CASCADE;
DROP TABLE IF EXISTS charges_breakdown_per_trade CASCADE;
DROP TABLE IF EXISTS user_level_trade_log CASCADE;
DROP TABLE IF EXISTS user_daily_trading_pnl_ledger CASCADE;
DROP TABLE IF EXISTS capital_and_fund_flow CASCADE;
DROP TABLE IF EXISTS slippage_and_execution_quality CASCADE;
DROP TABLE IF EXISTS broker_orderbook_raw CASCADE;
DROP TABLE IF EXISTS trade_execution_log CASCADE;
DROP TABLE IF EXISTS portfolio_exposure_tracking CASCADE;
DROP TABLE IF EXISTS position_sizing_decisions CASCADE;
DROP TABLE IF EXISTS feature_drift_monitor CASCADE;
DROP TABLE IF EXISTS master_trading_feature_table CASCADE;
DROP TABLE IF EXISTS strategy_performance_summary CASCADE;
DROP TABLE IF EXISTS market_regime_state CASCADE;
DROP TABLE IF EXISTS volatility_regime_classification CASCADE;
DROP TABLE IF EXISTS liquidity_and_orderflow_3m CASCADE;
DROP TABLE IF EXISTS options_chain_snapshot_3m CASCADE;
DROP TABLE IF EXISTS market_internal_indicators_3m CASCADE;
DROP TABLE IF EXISTS pre_market_sentiment CASCADE;
DROP TABLE IF EXISTS global_market_3m CASCADE;
DROP TABLE IF EXISTS budget_and_macro_events CASCADE;
DROP TABLE IF EXISTS news_and_events CASCADE;
DROP TABLE IF EXISTS nifty_daywise_data CASCADE;
DROP TABLE IF EXISTS nifty_3m_options CASCADE;
DROP TABLE IF EXISTS nifty_3m_candle CASCADE;
DROP TABLE IF EXISTS top_losers_3min CASCADE;
DROP TABLE IF EXISTS top_gainers_3min CASCADE;
DROP TABLE IF EXISTS nifty_constituent_impact_3min CASCADE;
DROP TABLE IF EXISTS sector_strength_3min CASCADE;
DROP TABLE IF EXISTS fii_dii_intraday CASCADE;
DROP TABLE IF EXISTS nifty_direction_signal CASCADE;
DROP TABLE IF EXISTS market_breadth_3min CASCADE;
DROP TABLE IF EXISTS market_depth_3min CASCADE;
DROP TABLE IF EXISTS nifty_futures_data_3min CASCADE;
DROP TABLE IF EXISTS pcr_oi_3min CASCADE;
DROP TABLE IF EXISTS vix_data_3min CASCADE;
DROP TABLE IF EXISTS global_indices_3min CASCADE;
DROP TABLE IF EXISTS currency_data_3min CASCADE;
DROP TABLE IF EXISTS bond_yield_data CASCADE;
DROP TABLE IF EXISTS crude_gold_3min CASCADE;
DROP TABLE IF EXISTS news_sentiment_feed CASCADE;
DROP TABLE IF EXISTS twitter_sentiment_nifty CASCADE;
DROP TABLE IF EXISTS fii_dii_data_daily CASCADE;
DROP TABLE IF EXISTS model_predictions_log CASCADE;
DROP TABLE IF EXISTS model_training_datasets CASCADE;
DROP TABLE IF EXISTS feature_importance_log CASCADE;
DROP TABLE IF EXISTS stoploss_target_tracker CASCADE;
DROP TABLE IF EXISTS margin_utilization_log CASCADE;
DROP TABLE IF EXISTS trade_mistake_journal CASCADE;
DROP TABLE IF EXISTS retraining_schedule CASCADE;
DROP TABLE IF EXISTS nifty_market_breadth_3min CASCADE;
DROP TABLE IF EXISTS sectoral_indices_3min CASCADE;
DROP TABLE IF EXISTS gainer_loser_impact_on_nifty CASCADE;
DROP TABLE IF EXISTS user_broker_tokens CASCADE;
DROP TABLE IF EXISTS user_risk_profiles CASCADE;
DROP TABLE IF EXISTS trading_knowledge_library CASCADE;
DROP TABLE IF EXISTS execution_playbooks CASCADE;
DROP TABLE IF EXISTS drawdown_tracking CASCADE;
DROP TABLE IF EXISTS system_health_logs CASCADE;
DROP TABLE IF EXISTS api_rate_limit_logs CASCADE;
DROP TABLE IF EXISTS subscription_and_billing CASCADE;
DROP TABLE IF EXISTS trading_account_master CASCADE;
DROP TABLE IF EXISTS user_master CASCADE;
DROP TABLE IF EXISTS model_versioning_log CASCADE;
DROP TABLE IF EXISTS risk_management_config CASCADE;
DROP TABLE IF EXISTS strategy_master CASCADE;
DROP TABLE IF EXISTS trading_calendar CASCADE;
DROP TABLE IF EXISTS instrument_master CASCADE;

-- ============================================================================
-- REFERENCE & MASTER TABLES (NEEDS MANUAL/INITIAL POPULATION)
-- ============================================================================

-- ============================================================================
-- TABLE: user_master
-- PURPOSE: Core user identity management
-- STATUS: NEEDS MANUAL POPULATION - Add users manually
-- ============================================================================
CREATE TABLE user_master (
    user_id BIGSERIAL PRIMARY KEY,
    user_name VARCHAR(100) NOT NULL,
    email VARCHAR(255) UNIQUE NOT NULL,
    mobile_number VARCHAR(15),
    user_status VARCHAR(20) DEFAULT 'ACTIVE', -- ACTIVE, INACTIVE, SUSPENDED
    risk_profile VARCHAR(20) DEFAULT 'MODERATE', -- CONSERVATIVE, MODERATE, AGGRESSIVE
    default_capital NUMERIC(15, 2) DEFAULT 100000.00,
    subscription_plan VARCHAR(50) DEFAULT 'FREE', -- FREE, BASIC, PRO, ENTERPRISE
    is_active BOOLEAN DEFAULT true,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_login TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_user_master_email ON user_master(email);
CREATE INDEX idx_user_master_status ON user_master(user_status);

COMMENT ON TABLE user_master IS 'MANUAL FILL - Core user identity management';

-- ============================================================================
-- TABLE: trading_account_master
-- PURPOSE: Each user may link multiple Zerodha/broker accounts
-- STATUS: NEEDS MANUAL POPULATION - Link broker accounts
-- ============================================================================
CREATE TABLE trading_account_master (
    account_id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES user_master(user_id) ON DELETE CASCADE,
    broker_name VARCHAR(50) DEFAULT 'ZERODHA',
    broker_client_id VARCHAR(100) NOT NULL,
    api_key VARCHAR(200),
    api_secret VARCHAR(200),
    exchange VARCHAR(20) DEFAULT 'NSE', -- NSE, BSE, NFO
    account_type VARCHAR(20) DEFAULT 'LIVE', -- LIVE, PAPER
    margin_available NUMERIC(15, 2) DEFAULT 0,
    account_status VARCHAR(20) DEFAULT 'ACTIVE',
    last_synced_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_trading_account_user ON trading_account_master(user_id);
CREATE INDEX idx_trading_account_broker ON trading_account_master(broker_name);

COMMENT ON TABLE trading_account_master IS 'MANUAL FILL - Broker account linkage';

-- ============================================================================
-- TABLE: user_broker_tokens
-- PURPOSE: Store OAuth tokens for API access
-- STATUS: AUTO-FILLED by authentication process
-- ============================================================================
CREATE TABLE user_broker_tokens (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES user_master(user_id) ON DELETE CASCADE,
    account_id BIGINT NOT NULL REFERENCES trading_account_master(account_id) ON DELETE CASCADE,
    access_token TEXT,
    refresh_token TEXT,
    token_expiry TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_user_broker_tokens_user ON user_broker_tokens(user_id);

COMMENT ON TABLE user_broker_tokens IS 'AUTO-FILLED - OAuth tokens for broker API';

-- ============================================================================
-- TABLE: user_risk_profiles
-- PURPOSE: User-specific risk management settings
-- STATUS: NEEDS MANUAL POPULATION - Set risk parameters per user
-- ============================================================================
CREATE TABLE user_risk_profiles (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES user_master(user_id) ON DELETE CASCADE,
    risk_level VARCHAR(20) DEFAULT 'MODERATE',
    max_capital NUMERIC(15, 2) DEFAULT 100000.00,
    max_drawdown_allowed NUMERIC(5, 2) DEFAULT 10.00, -- Percentage
    max_loss_per_trade NUMERIC(5, 2) DEFAULT 2.00,
    max_daily_loss NUMERIC(5, 2) DEFAULT 5.00,
    max_open_positions INTEGER DEFAULT 5,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(user_id)
);

COMMENT ON TABLE user_risk_profiles IS 'MANUAL FILL - User risk parameters';

-- ============================================================================
-- TABLE: instrument_master
-- PURPOSE: Master list of all tradeable instruments
-- STATUS: AUTO-FILLED from Zerodha instruments dump
-- ============================================================================
CREATE TABLE instrument_master (
    instrument_id BIGSERIAL PRIMARY KEY,
    instrument_token BIGINT UNIQUE NOT NULL,
    exchange_token BIGINT,
    symbol VARCHAR(50) NOT NULL,
    underlying VARCHAR(50),
    instrument_type VARCHAR(20), -- EQ, FUT, CE, PE
    strike_price NUMERIC(10, 2),
    option_type VARCHAR(2), -- CE, PE
    expiry_date DATE,
    lot_size INTEGER DEFAULT 1,
    tick_size NUMERIC(10, 4) DEFAULT 0.05,
    exchange VARCHAR(20), -- NSE, BSE, NFO, BFO
    segment VARCHAR(20),
    tradingsymbol VARCHAR(100),
    name VARCHAR(200),
    last_price NUMERIC(15, 2),
    is_active BOOLEAN DEFAULT true,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_instrument_symbol ON instrument_master(symbol);
CREATE INDEX idx_instrument_token ON instrument_master(instrument_token);
CREATE INDEX idx_instrument_type ON instrument_master(instrument_type);
CREATE INDEX idx_instrument_expiry ON instrument_master(expiry_date);
CREATE INDEX idx_instrument_tradingsymbol ON instrument_master(tradingsymbol);

COMMENT ON TABLE instrument_master IS 'AUTO-FILLED - Zerodha instruments master';

-- ============================================================================
-- TABLE: trading_calendar
-- PURPOSE: Trading days, holidays, expiry tracking
-- STATUS: NEEDS MANUAL POPULATION - NSE/BSE calendar
-- ============================================================================
CREATE TABLE trading_calendar (
    trade_date DATE PRIMARY KEY,
    is_trading_day BOOLEAN DEFAULT true,
    is_holiday BOOLEAN DEFAULT false,
    is_expiry_day BOOLEAN DEFAULT false,
    expiry_type VARCHAR(20), -- WEEKLY, MONTHLY
    market_open_time TIME DEFAULT '09:15:00',
    market_close_time TIME DEFAULT '15:30:00',
    pre_open_start TIME DEFAULT '09:00:00',
    pre_open_end TIME DEFAULT '09:15:00',
    special_session_flag BOOLEAN DEFAULT false,
    holiday_name VARCHAR(200),
    event VARCHAR(500),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_trading_calendar_is_trading ON trading_calendar(is_trading_day);
CREATE INDEX idx_trading_calendar_expiry ON trading_calendar(is_expiry_day);

COMMENT ON TABLE trading_calendar IS 'MANUAL FILL - Trading calendar with holidays';

-- ============================================================================
-- TABLE: strategy_master
-- PURPOSE: Strategy configurations and parameters
-- STATUS: NEEDS MANUAL POPULATION - Define your strategies
-- ============================================================================
CREATE TABLE strategy_master (
    strategy_id BIGSERIAL PRIMARY KEY,
    strategy_name VARCHAR(100) UNIQUE NOT NULL,
    strategy_type VARCHAR(50) NOT NULL, -- INTRADAY, SWING, SCALPING, OPTIONS
    market_condition VARCHAR(50), -- TRENDING, RANGING, VOLATILE
    volatility_regime VARCHAR(20), -- LOW, MEDIUM, HIGH
    trend_requirement VARCHAR(20), -- BULLISH, BEARISH, NEUTRAL
    preferred_time_block VARCHAR(50), -- OPENING, MID_DAY, CLOSING
    min_confidence_threshold NUMERIC(5, 2) DEFAULT 60.00,
    avg_win_rate NUMERIC(5, 2),
    avg_rr_ratio NUMERIC(5, 2), -- Risk-Reward Ratio
    max_drawdown_percent NUMERIC(5, 2),
    optimal_expiry_day VARCHAR(20), -- CURRENT_WEEK, NEXT_WEEK, MONTHLY
    description TEXT,
    parameters JSONB, -- Strategy-specific parameters
    is_active BOOLEAN DEFAULT true,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_strategy_active ON strategy_master(is_active);
CREATE INDEX idx_strategy_type ON strategy_master(strategy_type);

COMMENT ON TABLE strategy_master IS 'MANUAL FILL - Trading strategy configurations';

-- ============================================================================
-- TABLE: risk_management_config
-- PURPOSE: Global risk management rules
-- STATUS: NEEDS MANUAL POPULATION - Set risk parameters
-- ============================================================================
CREATE TABLE risk_management_config (
    config_id BIGSERIAL PRIMARY KEY,
    rule_name VARCHAR(100) UNIQUE NOT NULL,
    max_risk_per_trade_percent NUMERIC(5, 2) DEFAULT 2.00,
    max_daily_loss_percent NUMERIC(5, 2) DEFAULT 5.00,
    max_open_trades INTEGER DEFAULT 5,
    max_open_positions INTEGER DEFAULT 5,
    position_sizing_model VARCHAR(50) DEFAULT 'FIXED', -- FIXED, KELLY, VOLATILITY_BASED
    max_margin_utilization NUMERIC(5, 2) DEFAULT 50.00,
    stop_trading_after_losses INTEGER DEFAULT 3,
    capital_allocation_percent NUMERIC(5, 2) DEFAULT 100.00,
    slippage_tolerance_percent NUMERIC(5, 2) DEFAULT 0.10,
    volatility_position_adjustment BOOLEAN DEFAULT true,
    kill_switch_drawdown_percent NUMERIC(5, 2) DEFAULT 10.00,
    is_active BOOLEAN DEFAULT true,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

COMMENT ON TABLE risk_management_config IS 'MANUAL FILL - Risk management rules';

-- ============================================================================
-- TABLE: model_versioning_log
-- PURPOSE: Track ML model versions and performance
-- STATUS: AUTO-FILLED when models are deployed
-- ============================================================================
CREATE TABLE model_versioning_log (
    version_id BIGSERIAL PRIMARY KEY,
    version_name VARCHAR(100) UNIQUE NOT NULL,
    training_start_date DATE,
    training_end_date DATE,
    dataset_version VARCHAR(50),
    feature_set_hash VARCHAR(64),
    model_parameters_json JSONB,
    deployed_time TIMESTAMP,
    retired_time TIMESTAMP,
    performance_score NUMERIC(5, 2),
    is_active BOOLEAN DEFAULT true,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_model_version_active ON model_versioning_log(is_active);

COMMENT ON TABLE model_versioning_log IS 'AUTO-FILLED - ML model version tracking';

-- ============================================================================
-- TABLE: subscription_and_billing
-- PURPOSE: User subscription and payment tracking
-- STATUS: AUTO-FILLED from payment gateway
-- ============================================================================
CREATE TABLE subscription_and_billing (
    subscription_id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES user_master(user_id) ON DELETE CASCADE,
    plan_name VARCHAR(50) NOT NULL,
    billing_cycle VARCHAR(20) DEFAULT 'MONTHLY', -- MONTHLY, QUARTERLY, YEARLY
    plan_amount NUMERIC(10, 2),
    discount_amount NUMERIC(10, 2) DEFAULT 0,
    gst_amount NUMERIC(10, 2),
    total_payable NUMERIC(10, 2),
    payment_status VARCHAR(20) DEFAULT 'PENDING', -- PENDING, PAID, FAILED, REFUNDED
    billing_start_date DATE,
    billing_end_date DATE,
    payment_gateway VARCHAR(50),
    transaction_id VARCHAR(200),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_subscription_user ON subscription_and_billing(user_id);
CREATE INDEX idx_subscription_status ON subscription_and_billing(payment_status);

COMMENT ON TABLE subscription_and_billing IS 'AUTO-FILLED - Subscription management';

-- ============================================================================
-- MARKET DATA TABLES (AUTO-FILLED via pipelines)
-- ============================================================================

-- ============================================================================
-- TABLE: nifty_3m_candle
-- PURPOSE: 3-minute OHLC candle data for Nifty with technical indicators
-- STATUS: AUTO-FILLED - Real-time pipeline
-- ============================================================================
CREATE TABLE nifty_3m_candle (
    id BIGSERIAL PRIMARY KEY,
    candle_time TIMESTAMP NOT NULL,
    open_price NUMERIC(10, 2) NOT NULL,
    high_price NUMERIC(10, 2) NOT NULL,
    low_price NUMERIC(10, 2) NOT NULL,
    close_price NUMERIC(10, 2) NOT NULL,
    volume BIGINT DEFAULT 0,
    ma_21 NUMERIC(10, 2),
    ma_8 NUMERIC(10, 2),
    day_open NUMERIC(10, 2),
    day_low NUMERIC(10, 2),
    day_high NUMERIC(10, 2),
    day_close NUMERIC(10, 2),
    oi_ce BIGINT,
    oi_pe BIGINT,
    oi_change_ce BIGINT,
    oi_change_pe BIGINT,
    oi_percent_change_ce NUMERIC(10, 4),
    oi_percent_change_pe NUMERIC(10, 4),
    iv_ce NUMERIC(10, 4),
    iv_pe NUMERIC(10, 4),
    iv_change_ce NUMERIC(10, 4),
    iv_change_pe NUMERIC(10, 4),
    strike_price NUMERIC(10, 2),
    ltp_ce NUMERIC(10, 2),
    ltp_pe NUMERIC(10, 2),
    vwap NUMERIC(10, 2),
    rsi_14 NUMERIC(5, 2),
    adx_14 NUMERIC(5, 2),
    atr_14 NUMERIC(10, 2),
    supertrend_value NUMERIC(10, 2),
    ema_5 NUMERIC(10, 2),
    ema_20 NUMERIC(10, 2),
    ema_50 NUMERIC(10, 2),
    delta_ce NUMERIC(10, 6),
    delta_pe NUMERIC(10, 6),
    theta_ce NUMERIC(10, 6),
    theta_pe NUMERIC(10, 6),
    gamma_ce NUMERIC(10, 6),
    gamma_pe NUMERIC(10, 6),
    vega_ce NUMERIC(10, 6),
    vega_pe NUMERIC(10, 6),
    total_oi BIGINT,
    pcr NUMERIC(10, 4),
    change_in_pcr NUMERIC(10, 4),
    max_oi_strike_ce NUMERIC(10, 2),
    max_oi_strike_pe NUMERIC(10, 2),
    iv_skewness NUMERIC(10, 4),
    oi_momentum_ce NUMERIC(10, 4),
    oi_momentum_pe NUMERIC(10, 4),
    oi_skewness NUMERIC(10, 4),
    day_of_week INTEGER, -- 1=Monday, 7=Sunday
    minutes_since_open INTEGER,
    is_expiry BOOLEAN DEFAULT false,
    pre_open_gap NUMERIC(10, 2),
    time_block VARCHAR(20), -- OPENING, MID_DAY, CLOSING
    vix_index NUMERIC(10, 2),
    rolling_corr_price_oi NUMERIC(10, 4),
    std_oi_5 NUMERIC(15, 2),
    lag_close_1 NUMERIC(10, 2),
    lag_close_2 NUMERIC(10, 2),
    lag_close_3 NUMERIC(10, 2),
    buy_volume BIGINT,
    sell_volume BIGINT,
    close_return NUMERIC(10, 4),
    candle_body NUMERIC(10, 2),
    candle_wick NUMERIC(10, 2),
    rolling_vol_5 NUMERIC(10, 4),
    rolling_corr_price_volume NUMERIC(10, 4),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(candle_time)
);

CREATE INDEX idx_nifty_3m_candle_time ON nifty_3m_candle(candle_time DESC);
CREATE INDEX idx_nifty_3m_candle_day ON nifty_3m_candle(day_of_week);

COMMENT ON TABLE nifty_3m_candle IS 'AUTO-FILLED - 3min Nifty candle with indicators';

-- ============================================================================
-- TABLE: nifty_3m_options
-- PURPOSE: 3-minute options data with spot and Greeks
-- STATUS: AUTO-FILLED - Real-time pipeline
-- ============================================================================
CREATE TABLE nifty_3m_options (
    id BIGSERIAL PRIMARY KEY,
    candle_time TIMESTAMP NOT NULL,
    spot_open NUMERIC(10, 2),
    spot_high NUMERIC(10, 2),
    spot_low NUMERIC(10, 2),
    spot_close NUMERIC(10, 2),
    spot_volume BIGINT,
    spot_vwap NUMERIC(10, 2),
    spot_ma_8 NUMERIC(10, 2),
    spot_ma_21 NUMERIC(10, 2),
    spot_ema_5 NUMERIC(10, 2),
    spot_ema_20 NUMERIC(10, 2),
    spot_ema_50 NUMERIC(10, 2),
    spot_rsi_14 NUMERIC(5, 2),
    spot_adx_14 NUMERIC(5, 2),
    spot_atr_14 NUMERIC(10, 2),
    spot_supertrend_value NUMERIC(10, 2),
    spot_pre_open_gap NUMERIC(10, 2),
    spot_close_return NUMERIC(10, 4),
    spot_candle_body NUMERIC(10, 2),
    spot_candle_wick NUMERIC(10, 2),
    spot NUMERIC(10, 2),
    spot_ce NUMERIC(10, 2),
    spot_pe NUMERIC(10, 2),
    spot_minus1 NUMERIC(10, 2),
    spot_minus1_ce NUMERIC(10, 2),
    spot_minus1_pe NUMERIC(10, 2),
    spot_plus1 NUMERIC(10, 2),
    spot_plus1_ce NUMERIC(10, 2),
    spot_plus1_pe NUMERIC(10, 2),
    oi_ce BIGINT,
    oi_pe BIGINT,
    total_oi BIGINT,
    pcr NUMERIC(10, 4),
    delta_ce NUMERIC(10, 6),
    delta_pe NUMERIC(10, 6),
    gamma_ce NUMERIC(10, 6),
    gamma_pe NUMERIC(10, 6),
    theta_ce NUMERIC(10, 6),
    theta_pe NUMERIC(10, 6),
    vega_ce NUMERIC(10, 6),
    vega_pe NUMERIC(10, 6),
    iv_ce NUMERIC(10, 4),
    iv_pe NUMERIC(10, 4),
    iv_change_ce NUMERIC(10, 4),
    iv_change_pe NUMERIC(10, 4),
    oi_change_ce BIGINT,
    oi_change_pe BIGINT,
    oi_percent_change_ce NUMERIC(10, 4),
    oi_percent_change_pe NUMERIC(10, 4),
    oi_skewness NUMERIC(10, 4),
    oi_momentum_ce NUMERIC(10, 4),
    oi_momentum_pe NUMERIC(10, 4),
    iv_skewness NUMERIC(10, 4),
    lag_close_1 NUMERIC(10, 2),
    lag_close_2 NUMERIC(10, 2),
    lag_close_3 NUMERIC(10, 2),
    day_of_week INTEGER,
    minutes_since_open INTEGER,
    is_expiry BOOLEAN DEFAULT false,
    time_block VARCHAR(20),
    vix_index NUMERIC(10, 2),
    rolling_corr_price_oi NUMERIC(10, 4),
    strike_price NUMERIC(10, 2),
    ltp_ce NUMERIC(10, 2),
    ltp_pe NUMERIC(10, 2),
    volume_ce BIGINT,
    volume_pe BIGINT,
    vwap_ce NUMERIC(10, 2),
    vwap_pe NUMERIC(10, 2),
    max_oi_strike_ce NUMERIC(10, 2),
    max_oi_strike_pe NUMERIC(10, 2),
    change_in_pcr NUMERIC(10, 4),
    days_to_expiry INTEGER,
    expiry_date DATE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(candle_time, strike_price)
);

CREATE INDEX idx_nifty_3m_options_time ON nifty_3m_options(candle_time DESC);
CREATE INDEX idx_nifty_3m_options_strike ON nifty_3m_options(strike_price);

COMMENT ON TABLE nifty_3m_options IS 'AUTO-FILLED - 3min options data with Greeks';

-- ============================================================================
-- TABLE: nifty_daywise_data
-- PURPOSE: Daily OHLC data for Nifty with indicators
-- STATUS: AUTO-FILLED - Daily pipeline
-- ============================================================================
CREATE TABLE nifty_daywise_data (
    id BIGSERIAL PRIMARY KEY,
    candle_date DATE NOT NULL UNIQUE,
    open_price NUMERIC(10, 2) NOT NULL,
    high_price NUMERIC(10, 2) NOT NULL,
    low_price NUMERIC(10, 2) NOT NULL,
    close_price NUMERIC(10, 2) NOT NULL,
    volume BIGINT,
    vwap NUMERIC(10, 2),
    ma_8 NUMERIC(10, 2),
    ma_21 NUMERIC(10, 2),
    ema_5 NUMERIC(10, 2),
    ema_20 NUMERIC(10, 2),
    ema_50 NUMERIC(10, 2),
    rsi_14 NUMERIC(5, 2),
    adx_14 NUMERIC(5, 2),
    atr_14 NUMERIC(10, 2),
    supertrend_value NUMERIC(10, 2),
    daily_return NUMERIC(10, 4),
    candle_body NUMERIC(10, 2),
    candle_wick NUMERIC(10, 2),
    pre_open_gap NUMERIC(10, 2),
    close_gap NUMERIC(10, 2),
    lag_close_1 NUMERIC(10, 2),
    lag_close_2 NUMERIC(10, 2),
    lag_close_3 NUMERIC(10, 2),
    day_of_week INTEGER,
    vix_index NUMERIC(10, 2),
    rolling_vol_5 NUMERIC(10, 4),
    rolling_vol_10 NUMERIC(10, 4),
    rolling_vol_20 NUMERIC(10, 4),
    price_range NUMERIC(10, 2),
    atr_percent NUMERIC(10, 4),
    volume_ma_5 BIGINT,
    volume_ma_20 BIGINT,
    rolling_corr_price_volume NUMERIC(10, 4),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_nifty_daywise_date ON nifty_daywise_data(candle_date DESC);

COMMENT ON TABLE nifty_daywise_data IS 'AUTO-FILLED - Daily Nifty OHLC data';

-- ============================================================================
-- TABLE: global_market_3m
-- PURPOSE: Global market indices data (3-minute)
-- STATUS: AUTO-FILLED - Real-time pipeline
-- ============================================================================
CREATE TABLE global_market_3m (
    id BIGSERIAL PRIMARY KEY,
    candle_time TIMESTAMP NOT NULL UNIQUE,
    dow_open NUMERIC(10, 2),
    dow_high NUMERIC(10, 2),
    dow_low NUMERIC(10, 2),
    dow_close NUMERIC(10, 2),
    nasdaq_close NUMERIC(10, 2),
    sp500_close NUMERIC(10, 2),
    nikkei_close NUMERIC(10, 2),
    hang_seng_close NUMERIC(10, 2),
    ftse_close NUMERIC(10, 2),
    dow_return NUMERIC(10, 4),
    nasdaq_return NUMERIC(10, 4),
    sp500_return NUMERIC(10, 4),
    nikkei_return NUMERIC(10, 4),
    hang_seng_return NUMERIC(10, 4),
    global_sentiment_score NUMERIC(5, 2),
    risk_on_off VARCHAR(10), -- RISK_ON, RISK_OFF
    usd_inr NUMERIC(10, 4),
    crude_oil_price NUMERIC(10, 2),
    gold_price NUMERIC(10, 2),
    us_bond_10y_yield NUMERIC(5, 4),
    dollar_index_dxy NUMERIC(10, 4),
    global_volatility_index NUMERIC(10, 2),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_global_market_3m_time ON global_market_3m(candle_time DESC);

COMMENT ON TABLE global_market_3m IS 'AUTO-FILLED - Global market 3min data';

-- ============================================================================
-- TABLE: pre_market_sentiment
-- PURPOSE: Pre-market gap and sentiment analysis
-- STATUS: AUTO-FILLED - Pre-market pipeline
-- ============================================================================
CREATE TABLE pre_market_sentiment (
    id BIGSERIAL PRIMARY KEY,
    trade_date DATE NOT NULL UNIQUE,
    sgx_nifty NUMERIC(10, 2),
    sgx_return NUMERIC(10, 4),
    gap_up_down_points NUMERIC(10, 2),
    gap_up_down_percent NUMERIC(5, 2),
    pre_open_trend VARCHAR(20), -- BULLISH, BEARISH, NEUTRAL
    overnight_range NUMERIC(10, 2),
    overnight_high NUMERIC(10, 2),
    overnight_low NUMERIC(10, 2),
    news_sentiment_score NUMERIC(5, 2),
    fii_net_position NUMERIC(15, 2),
    dii_net_position NUMERIC(15, 2),
    predicted_open_price NUMERIC(10, 2),
    predicted_trend VARCHAR(20),
    global_correlation_score NUMERIC(5, 2),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_pre_market_date ON pre_market_sentiment(trade_date DESC);

COMMENT ON TABLE pre_market_sentiment IS 'AUTO-FILLED - Pre-market sentiment';

-- ============================================================================
-- TABLE: market_internal_indicators_3m
-- PURPOSE: Market breadth and internal strength indicators
-- STATUS: AUTO-FILLED - Real-time pipeline
-- ============================================================================
CREATE TABLE market_internal_indicators_3m (
    id BIGSERIAL PRIMARY KEY,
    candle_time TIMESTAMP NOT NULL UNIQUE,
    advance_decline_ratio NUMERIC(10, 4),
    advance_stocks INTEGER,
    decline_stocks INTEGER,
    unchanged_stocks INTEGER,
    market_breadth_score NUMERIC(5, 2),
    sector_strength_it NUMERIC(5, 2),
    sector_strength_bank NUMERIC(5, 2),
    sector_strength_fmcg NUMERIC(5, 2),
    sector_strength_auto NUMERIC(5, 2),
    sector_strength_metal NUMERIC(5, 2),
    sector_strength_pharma NUMERIC(5, 2),
    nifty_trend_strength NUMERIC(5, 2),
    nifty_momentum_score NUMERIC(5, 2),
    intraday_volatility NUMERIC(10, 4),
    realized_volatility_5 NUMERIC(10, 4),
    realized_volatility_15 NUMERIC(10, 4),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_market_internal_time ON market_internal_indicators_3m(candle_time DESC);

COMMENT ON TABLE market_internal_indicators_3m IS 'AUTO-FILLED - Market breadth data';

-- ============================================================================
-- TABLE: options_chain_snapshot_3m
-- PURPOSE: Full options chain microstructure data
-- STATUS: AUTO-FILLED - Real-time pipeline
-- ============================================================================
CREATE TABLE options_chain_snapshot_3m (
    id BIGSERIAL PRIMARY KEY,
    candle_time TIMESTAMP NOT NULL,
    strike_price NUMERIC(10, 2) NOT NULL,
    call_oi BIGINT,
    put_oi BIGINT,
    call_oi_change BIGINT,
    put_oi_change BIGINT,
    call_volume BIGINT,
    put_volume BIGINT,
    call_iv NUMERIC(10, 4),
    put_iv NUMERIC(10, 4),
    call_ltp NUMERIC(10, 2),
    put_ltp NUMERIC(10, 2),
    call_bid_qty INTEGER,
    call_ask_qty INTEGER,
    put_bid_qty INTEGER,
    put_ask_qty INTEGER,
    call_delta NUMERIC(10, 6),
    put_delta NUMERIC(10, 6),
    call_gamma NUMERIC(10, 6),
    put_gamma NUMERIC(10, 6),
    call_theta NUMERIC(10, 6),
    put_theta NUMERIC(10, 6),
    call_vega NUMERIC(10, 6),
    put_vega NUMERIC(10, 6),
    pcr_oi NUMERIC(10, 4),
    pcr_volume NUMERIC(10, 4),
    max_pain_strike NUMERIC(10, 2),
    atm_strike NUMERIC(10, 2),
    itm_call_oi BIGINT,
    itm_put_oi BIGINT,
    otm_call_oi BIGINT,
    otm_put_oi BIGINT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(candle_time, strike_price)
);

CREATE INDEX idx_options_chain_time ON options_chain_snapshot_3m(candle_time DESC);
CREATE INDEX idx_options_chain_strike ON options_chain_snapshot_3m(strike_price);

COMMENT ON TABLE options_chain_snapshot_3m IS 'AUTO-FILLED - Options chain snapshot';

-- ============================================================================
-- TABLE: news_and_events
-- PURPOSE: News and event-driven volatility tracking
-- STATUS: AUTO-FILLED - News feed integration
-- ============================================================================
CREATE TABLE news_and_events (
    id BIGSERIAL PRIMARY KEY,
    event_time TIMESTAMP NOT NULL,
    event_date DATE NOT NULL,
    event_type VARCHAR(50), -- NEWS, EARNINGS, POLICY, ECONOMIC
    event_title VARCHAR(500),
    event_description TEXT,
    impact_level VARCHAR(20), -- HIGH, MEDIUM, LOW
    related_symbol VARCHAR(50),
    sector VARCHAR(50),
    sentiment_score NUMERIC(5, 2),
    surprise_factor NUMERIC(5, 2),
    volatility_impact_score NUMERIC(5, 2),
    expected_duration_minutes INTEGER,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_news_events_time ON news_and_events(event_time DESC);
CREATE INDEX idx_news_events_impact ON news_and_events(impact_level);

COMMENT ON TABLE news_and_events IS 'AUTO-FILLED - News and events';

-- ============================================================================
-- TABLE: budget_and_macro_events
-- PURPOSE: High-impact macro economic events
-- STATUS: NEEDS MANUAL POPULATION - Economic calendar
-- ============================================================================
CREATE TABLE budget_and_macro_events (
    id BIGSERIAL PRIMARY KEY,
    event_date DATE NOT NULL,
    event_time TIME,
    macro_type VARCHAR(50), -- BUDGET, POLICY, GDP, INFLATION, RBI
    announcement_title VARCHAR(500),
    expected_impact VARCHAR(20), -- HIGH, MEDIUM, LOW
    actual_impact VARCHAR(20),
    inflation_data NUMERIC(5, 2),
    interest_rate NUMERIC(5, 2),
    gdp_growth NUMERIC(5, 2),
    fiscal_deficit NUMERIC(5, 2),
    policy_rate_change NUMERIC(5, 2),
    macro_sentiment_score NUMERIC(5, 2),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_budget_macro_date ON budget_and_macro_events(event_date DESC);

COMMENT ON TABLE budget_and_macro_events IS 'MANUAL FILL - Macro events calendar';

-- ============================================================================
-- TABLE: liquidity_and_orderflow_3m
-- PURPOSE: Liquidity and order flow metrics
-- STATUS: AUTO-FILLED - Real-time pipeline
-- ============================================================================
CREATE TABLE liquidity_and_orderflow_3m (
    id BIGSERIAL PRIMARY KEY,
    candle_time TIMESTAMP NOT NULL UNIQUE,
    bid_volume_total BIGINT,
    ask_volume_total BIGINT,
    order_imbalance_ratio NUMERIC(10, 4),
    aggressive_buy_volume BIGINT,
    aggressive_sell_volume BIGINT,
    passive_buy_volume BIGINT,
    passive_sell_volume BIGINT,
    liquidity_score NUMERIC(5, 2),
    spread_points NUMERIC(10, 2),
    depth_bid_qty BIGINT,
    depth_ask_qty BIGINT,
    orderflow_momentum NUMERIC(10, 4),
    volume_delta BIGINT,
    cumulative_volume_delta BIGINT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_liquidity_orderflow_time ON liquidity_and_orderflow_3m(candle_time DESC);

COMMENT ON TABLE liquidity_and_orderflow_3m IS 'AUTO-FILLED - Order flow data';

-- Continue in next part...
