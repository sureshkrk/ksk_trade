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
-- ============================================================================
-- PART 2: ADDITIONAL MARKET DATA & ANALYSIS TABLES
-- ============================================================================

-- ============================================================================
-- TABLE: volatility_regime_classification
-- PURPOSE: Track volatility regime changes
-- STATUS: AUTO-FILLED - Calculated from market data
-- ============================================================================
CREATE TABLE volatility_regime_classification (
    id BIGSERIAL PRIMARY KEY,
    candle_time TIMESTAMP NOT NULL UNIQUE,
    realized_volatility NUMERIC(10, 4),
    implied_volatility NUMERIC(10, 4),
    volatility_percentile NUMERIC(5, 2),
    volatility_regime VARCHAR(20), -- LOW, MEDIUM, HIGH, EXTREME
    regime_change_flag BOOLEAN DEFAULT false,
    vol_expansion_score NUMERIC(5, 2),
    vol_contraction_score NUMERIC(5, 2),
    volatility_zscore NUMERIC(10, 4),
    atr_percentile NUMERIC(5, 2),
    vix_percentile NUMERIC(5, 2),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_vol_regime_time ON volatility_regime_classification(candle_time DESC);
CREATE INDEX idx_vol_regime_flag ON volatility_regime_classification(regime_change_flag);

COMMENT ON TABLE volatility_regime_classification IS 'AUTO-FILLED - Volatility regime tracking';

-- ============================================================================
-- TABLE: market_regime_state
-- PURPOSE: Market regime classification (Trend/Range/Reversal)
-- STATUS: AUTO-FILLED - Calculated from market data
-- ============================================================================
CREATE TABLE market_regime_state (
    id BIGSERIAL PRIMARY KEY,
    candle_time TIMESTAMP NOT NULL UNIQUE,
    regime_label VARCHAR(50), -- TRENDING_UP, TRENDING_DOWN, RANGING, REVERSAL
    trend_strength_score NUMERIC(5, 2),
    range_bound_score NUMERIC(5, 2),
    breakout_probability NUMERIC(5, 2),
    mean_reversion_probability NUMERIC(5, 2),
    regime_confidence NUMERIC(5, 2),
    regime_duration_bars INTEGER,
    regime_change_intensity NUMERIC(5, 2),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_market_regime_time ON market_regime_state(candle_time DESC);
CREATE INDEX idx_market_regime_label ON market_regime_state(regime_label);

COMMENT ON TABLE market_regime_state IS 'AUTO-FILLED - Market regime classification';

-- ============================================================================
-- TABLE: top_gainers_3min
-- PURPOSE: Track top gaining stocks every 3 minutes
-- STATUS: AUTO-FILLED - Real-time pipeline
-- ============================================================================
CREATE TABLE top_gainers_3min (
    id BIGSERIAL PRIMARY KEY,
    ts TIMESTAMP NOT NULL,
    symbol VARCHAR(20) NOT NULL,
    ltp NUMERIC(10, 2),
    change_pct NUMERIC(6, 2),
    open NUMERIC(10, 2),
    high NUMERIC(10, 2),
    low NUMERIC(10, 2),
    prev_close NUMERIC(10, 2),
    volume BIGINT,
    sector VARCHAR(50),
    nifty_weight NUMERIC(6, 3),
    impact_score NUMERIC(8, 4),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_top_gainers_ts ON top_gainers_3min(ts DESC);
CREATE INDEX idx_top_gainers_symbol ON top_gainers_3min(symbol);

COMMENT ON TABLE top_gainers_3min IS 'AUTO-FILLED - Top gainers tracking';

-- ============================================================================
-- TABLE: top_losers_3min
-- PURPOSE: Track top losing stocks every 3 minutes
-- STATUS: AUTO-FILLED - Real-time pipeline
-- ============================================================================
CREATE TABLE top_losers_3min (
    id BIGSERIAL PRIMARY KEY,
    ts TIMESTAMP NOT NULL,
    symbol VARCHAR(20) NOT NULL,
    ltp NUMERIC(10, 2),
    change_pct NUMERIC(6, 2),
    open NUMERIC(10, 2),
    high NUMERIC(10, 2),
    low NUMERIC(10, 2),
    prev_close NUMERIC(10, 2),
    volume BIGINT,
    sector VARCHAR(50),
    nifty_weight NUMERIC(6, 3),
    impact_score NUMERIC(8, 4),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_top_losers_ts ON top_losers_3min(ts DESC);
CREATE INDEX idx_top_losers_symbol ON top_losers_3min(symbol);

COMMENT ON TABLE top_losers_3min IS 'AUTO-FILLED - Top losers tracking';

-- ============================================================================
-- TABLE: market_breadth_3min
-- PURPOSE: Market breadth metrics
-- STATUS: AUTO-FILLED - Real-time pipeline
-- ============================================================================
CREATE TABLE market_breadth_3min (
    id BIGSERIAL PRIMARY KEY,
    ts TIMESTAMP NOT NULL UNIQUE,
    advancing INTEGER,
    declining INTEGER,
    unchanged INTEGER,
    breadth_ratio NUMERIC(8, 4),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_market_breadth_ts ON market_breadth_3min(ts DESC);

COMMENT ON TABLE market_breadth_3min IS 'AUTO-FILLED - Market breadth metrics';

-- ============================================================================
-- TABLE: nifty_constituent_impact_3min
-- PURPOSE: Impact of each Nifty constituent on index
-- STATUS: AUTO-FILLED - Real-time pipeline
-- ============================================================================
CREATE TABLE nifty_constituent_impact_3min (
    id BIGSERIAL PRIMARY KEY,
    ts TIMESTAMP NOT NULL,
    symbol VARCHAR(20) NOT NULL,
    ltp NUMERIC(10, 2),
    change_pct NUMERIC(6, 2),
    weight_in_nifty NUMERIC(6, 3),
    contribution_points NUMERIC(8, 3),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_constituent_impact_ts ON nifty_constituent_impact_3min(ts DESC);
CREATE INDEX idx_constituent_impact_symbol ON nifty_constituent_impact_3min(symbol);

COMMENT ON TABLE nifty_constituent_impact_3min IS 'AUTO-FILLED - Nifty constituent impact';

-- ============================================================================
-- TABLE: sector_strength_3min
-- PURPOSE: Sector-wise strength analysis
-- STATUS: AUTO-FILLED - Real-time pipeline
-- ============================================================================
CREATE TABLE sector_strength_3min (
    id BIGSERIAL PRIMARY KEY,
    ts TIMESTAMP NOT NULL,
    sector VARCHAR(50) NOT NULL,
    sector_change_pct NUMERIC(6, 2),
    bullish_stocks INTEGER,
    bearish_stocks INTEGER,
    strength_score NUMERIC(8, 4),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_sector_strength_ts ON sector_strength_3min(ts DESC);
CREATE INDEX idx_sector_strength_sector ON sector_strength_3min(sector);

COMMENT ON TABLE sector_strength_3min IS 'AUTO-FILLED - Sector strength analysis';

-- ============================================================================
-- TABLE: fii_dii_intraday
-- PURPOSE: FII/DII intraday flow data
-- STATUS: AUTO-FILLED - From NSE data feed
-- ============================================================================
CREATE TABLE fii_dii_intraday (
    id BIGSERIAL PRIMARY KEY,
    ts TIMESTAMP NOT NULL UNIQUE,
    fii_buy NUMERIC(14, 2),
    fii_sell NUMERIC(14, 2),
    dii_buy NUMERIC(14, 2),
    dii_sell NUMERIC(14, 2),
    net_flow NUMERIC(14, 2),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_fii_dii_intraday_ts ON fii_dii_intraday(ts DESC);

COMMENT ON TABLE fii_dii_intraday IS 'AUTO-FILLED - FII/DII intraday flow';

-- ============================================================================
-- TABLE: nifty_direction_signal
-- PURPOSE: Derived Nifty direction signal
-- STATUS: AUTO-FILLED - Calculated signal
-- ============================================================================
CREATE TABLE nifty_direction_signal (
    id BIGSERIAL PRIMARY KEY,
    ts TIMESTAMP NOT NULL UNIQUE,
    breadth_signal VARCHAR(10), -- BULLISH, BEARISH, NEUTRAL
    gainer_loser_signal VARCHAR(10),
    sector_signal VARCHAR(10),
    fii_flow_signal VARCHAR(10),
    final_bias VARCHAR(10),
    confidence NUMERIC(5, 2),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_direction_signal_ts ON nifty_direction_signal(ts DESC);

COMMENT ON TABLE nifty_direction_signal IS 'AUTO-FILLED - Nifty direction signal';

-- ============================================================================
-- ADDITIONAL MARKET MICROSTRUCTURE TABLES
-- ============================================================================

-- ============================================================================
-- TABLE: market_depth_3min
-- PURPOSE: Market depth and order book data
-- STATUS: AUTO-FILLED - Real-time pipeline
-- ============================================================================
CREATE TABLE market_depth_3min (
    id BIGSERIAL PRIMARY KEY,
    symbol VARCHAR(50) NOT NULL,
    ts TIMESTAMP NOT NULL,
    bid_price NUMERIC(10, 2),
    bid_qty BIGINT,
    ask_price NUMERIC(10, 2),
    ask_qty BIGINT,
    spread NUMERIC(10, 2),
    imbalance NUMERIC(10, 4),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_market_depth_ts ON market_depth_3min(ts DESC);
CREATE INDEX idx_market_depth_symbol ON market_depth_3min(symbol);

COMMENT ON TABLE market_depth_3min IS 'AUTO-FILLED - Market depth data';

-- ============================================================================
-- TABLE: nifty_futures_data_3min
-- PURPOSE: Nifty futures OHLC and OI data
-- STATUS: AUTO-FILLED - Real-time pipeline
-- ============================================================================
CREATE TABLE nifty_futures_data_3min (
    id BIGSERIAL PRIMARY KEY,
    ts TIMESTAMP NOT NULL UNIQUE,
    open NUMERIC(10, 2),
    high NUMERIC(10, 2),
    low NUMERIC(10, 2),
    close NUMERIC(10, 2),
    volume BIGINT,
    oi BIGINT,
    oi_change BIGINT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_futures_data_ts ON nifty_futures_data_3min(ts DESC);

COMMENT ON TABLE nifty_futures_data_3min IS 'AUTO-FILLED - Nifty futures data';

-- ============================================================================
-- TABLE: pcr_oi_3min
-- PURPOSE: Put-Call Ratio tracking
-- STATUS: AUTO-FILLED - Real-time calculation
-- ============================================================================
CREATE TABLE pcr_oi_3min (
    id BIGSERIAL PRIMARY KEY,
    ts TIMESTAMP NOT NULL UNIQUE,
    put_oi BIGINT,
    call_oi BIGINT,
    pcr NUMERIC(10, 4),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_pcr_oi_ts ON pcr_oi_3min(ts DESC);

COMMENT ON TABLE pcr_oi_3min IS 'AUTO-FILLED - PCR tracking';

-- ============================================================================
-- TABLE: vix_data_3min
-- PURPOSE: VIX (Volatility Index) data
-- STATUS: AUTO-FILLED - Real-time pipeline
-- ============================================================================
CREATE TABLE vix_data_3min (
    id BIGSERIAL PRIMARY KEY,
    ts TIMESTAMP NOT NULL UNIQUE,
    open NUMERIC(10, 2),
    high NUMERIC(10, 2),
    low NUMERIC(10, 2),
    close NUMERIC(10, 2),
    change_pct NUMERIC(6, 2),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_vix_data_ts ON vix_data_3min(ts DESC);

COMMENT ON TABLE vix_data_3min IS 'AUTO-FILLED - VIX data';

-- ============================================================================
-- GLOBAL & INTERMARKET TABLES
-- ============================================================================

-- ============================================================================
-- TABLE: global_indices_3min
-- PURPOSE: Global indices tracking
-- STATUS: AUTO-FILLED - External data feed
-- ============================================================================
CREATE TABLE global_indices_3min (
    id BIGSERIAL PRIMARY KEY,
    ts TIMESTAMP NOT NULL,
    index_name VARCHAR(50) NOT NULL,
    ltp NUMERIC(10, 2),
    change_pct NUMERIC(6, 2),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_global_indices_ts ON global_indices_3min(ts DESC);
CREATE INDEX idx_global_indices_name ON global_indices_3min(index_name);

COMMENT ON TABLE global_indices_3min IS 'AUTO-FILLED - Global indices';

-- ============================================================================
-- TABLE: currency_data_3min
-- PURPOSE: Currency pair tracking
-- STATUS: AUTO-FILLED - External data feed
-- ============================================================================
CREATE TABLE currency_data_3min (
    id BIGSERIAL PRIMARY KEY,
    ts TIMESTAMP NOT NULL,
    pair VARCHAR(10) NOT NULL,
    rate NUMERIC(10, 4),
    change_pct NUMERIC(6, 2),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_currency_data_ts ON currency_data_3min(ts DESC);
CREATE INDEX idx_currency_data_pair ON currency_data_3min(pair);

COMMENT ON TABLE currency_data_3min IS 'AUTO-FILLED - Currency data';

-- ============================================================================
-- TABLE: bond_yield_data
-- PURPOSE: Bond yield tracking
-- STATUS: AUTO-FILLED - External data feed
-- ============================================================================
CREATE TABLE bond_yield_data (
    id BIGSERIAL PRIMARY KEY,
    ts TIMESTAMP NOT NULL,
    country VARCHAR(50) NOT NULL,
    yield NUMERIC(5, 4),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_bond_yield_ts ON bond_yield_data(ts DESC);
CREATE INDEX idx_bond_yield_country ON bond_yield_data(country);

COMMENT ON TABLE bond_yield_data IS 'AUTO-FILLED - Bond yield data';

-- ============================================================================
-- TABLE: crude_gold_3min
-- PURPOSE: Commodity prices (Crude Oil, Gold)
-- STATUS: AUTO-FILLED - External data feed
-- ============================================================================
CREATE TABLE crude_gold_3min (
    id BIGSERIAL PRIMARY KEY,
    ts TIMESTAMP NOT NULL,
    instrument VARCHAR(20) NOT NULL,
    price NUMERIC(10, 2),
    change_pct NUMERIC(6, 2),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_crude_gold_ts ON crude_gold_3min(ts DESC);
CREATE INDEX idx_crude_gold_instrument ON crude_gold_3min(instrument);

COMMENT ON TABLE crude_gold_3min IS 'AUTO-FILLED - Commodity prices';

-- ============================================================================
-- SENTIMENT & NEWS TABLES
-- ============================================================================

-- ============================================================================
-- TABLE: news_sentiment_feed
-- PURPOSE: News sentiment analysis
-- STATUS: AUTO-FILLED - News API integration
-- ============================================================================
CREATE TABLE news_sentiment_feed (
    id BIGSERIAL PRIMARY KEY,
    ts TIMESTAMP NOT NULL,
    headline TEXT,
    sentiment_score NUMERIC(5, 2),
    impact_level VARCHAR(20), -- HIGH, MEDIUM, LOW
    source VARCHAR(100),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_news_sentiment_ts ON news_sentiment_feed(ts DESC);
CREATE INDEX idx_news_sentiment_impact ON news_sentiment_feed(impact_level);

COMMENT ON TABLE news_sentiment_feed IS 'AUTO-FILLED - News sentiment';

-- ============================================================================
-- TABLE: twitter_sentiment_nifty
-- PURPOSE: Twitter/Social media sentiment
-- STATUS: AUTO-FILLED - Social media API
-- ============================================================================
CREATE TABLE twitter_sentiment_nifty (
    id BIGSERIAL PRIMARY KEY,
    ts TIMESTAMP NOT NULL,
    keyword VARCHAR(100),
    sentiment NUMERIC(5, 2),
    volume BIGINT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_twitter_sentiment_ts ON twitter_sentiment_nifty(ts DESC);

COMMENT ON TABLE twitter_sentiment_nifty IS 'AUTO-FILLED - Social sentiment';

-- ============================================================================
-- TABLE: fii_dii_data_daily
-- PURPOSE: Daily FII/DII data
-- STATUS: AUTO-FILLED - NSE daily report
-- ============================================================================
CREATE TABLE fii_dii_data_daily (
    id BIGSERIAL PRIMARY KEY,
    trade_date DATE NOT NULL UNIQUE,
    fii_buy NUMERIC(15, 2),
    fii_sell NUMERIC(15, 2),
    dii_buy NUMERIC(15, 2),
    dii_sell NUMERIC(15, 2),
    net_flow NUMERIC(15, 2),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_fii_dii_daily_date ON fii_dii_data_daily(trade_date DESC);

COMMENT ON TABLE fii_dii_data_daily IS 'AUTO-FILLED - Daily FII/DII data';

-- ============================================================================
-- STRATEGY & MODEL INTELLIGENCE TABLES
-- ============================================================================

-- ============================================================================
-- TABLE: model_predictions_log
-- PURPOSE: Log all model predictions
-- STATUS: AUTO-FILLED - During live trading
-- ============================================================================
CREATE TABLE model_predictions_log (
    id BIGSERIAL PRIMARY KEY,
    ts TIMESTAMP NOT NULL,
    symbol VARCHAR(50),
    predicted_direction VARCHAR(10), -- BUY, SELL, HOLD
    probability NUMERIC(5, 2),
    model_version VARCHAR(50),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_predictions_log_ts ON model_predictions_log(ts DESC);
CREATE INDEX idx_predictions_log_symbol ON model_predictions_log(symbol);

COMMENT ON TABLE model_predictions_log IS 'AUTO-FILLED - Model predictions';

-- ============================================================================
-- TABLE: model_training_datasets
-- PURPOSE: Track training datasets
-- STATUS: MANUAL FILL - When training models
-- ============================================================================
CREATE TABLE model_training_datasets (
    id BIGSERIAL PRIMARY KEY,
    dataset_name VARCHAR(100) NOT NULL,
    start_date DATE,
    end_date DATE,
    rows_count BIGINT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

COMMENT ON TABLE model_training_datasets IS 'MANUAL FILL - Training datasets';

-- ============================================================================
-- TABLE: feature_importance_log
-- PURPOSE: Track feature importance from models
-- STATUS: AUTO-FILLED - After model training
-- ============================================================================
CREATE TABLE feature_importance_log (
    id BIGSERIAL PRIMARY KEY,
    model_version VARCHAR(50),
    feature_name VARCHAR(100),
    importance NUMERIC(10, 6),
    calculated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_feature_importance_model ON feature_importance_log(model_version);

COMMENT ON TABLE feature_importance_log IS 'AUTO-FILLED - Feature importance';

-- ============================================================================
-- LIVE TRADING EXECUTION & RISK TABLES
-- ============================================================================

-- ============================================================================
-- TABLE: live_trade_predictions_execution
-- PURPOSE: Complete prediction-to-execution pipeline
-- STATUS: AUTO-FILLED - Real-time trading
-- ============================================================================
CREATE TABLE live_trade_predictions_execution (
    id BIGSERIAL PRIMARY KEY,
    prediction_time TIMESTAMP NOT NULL,
    candle_time TIMESTAMP,
    model_version VARCHAR(50) REFERENCES model_versioning_log(version_name),
    signal_direction VARCHAR(10), -- BUY, SELL
    signal_confidence NUMERIC(5, 2),
    predicted_move_points NUMERIC(10, 2),
    predicted_move_percent NUMERIC(5, 2),
    recommended_strike NUMERIC(10, 2),
    recommended_option_type VARCHAR(2), -- CE, PE
    recommended_expiry DATE,
    entry_price_expected NUMERIC(10, 2),
    stop_loss_expected NUMERIC(10, 2),
    target_expected NUMERIC(10, 2),
    risk_reward_expected NUMERIC(5, 2),
    position_size_percent NUMERIC(5, 2),
    volatility_regime VARCHAR(20),
    market_regime VARCHAR(50),
    trend_strength_score NUMERIC(5, 2),
    liquidity_score NUMERIC(5, 2),
    order_imbalance_ratio NUMERIC(10, 4),
    vix_index NUMERIC(10, 2),
    pcr NUMERIC(10, 4),
    iv_skewness NUMERIC(10, 4),
    oi_momentum_ce NUMERIC(10, 4),
    oi_momentum_pe NUMERIC(10, 4),
    global_sentiment_score NUMERIC(5, 2),
    news_sentiment_score NUMERIC(5, 2),
    execution_decision VARCHAR(20), -- EXECUTE, SKIP, WAIT
    execution_time TIMESTAMP,
    actual_entry_price NUMERIC(10, 2),
    slippage_points NUMERIC(10, 2),
    slippage_percent NUMERIC(5, 2),
    order_status VARCHAR(20),
    order_id VARCHAR(100),
    trade_id_linked BIGINT,
    execution_latency_ms INTEGER,
    live_pnl_points NUMERIC(10, 2),
    live_pnl_percent NUMERIC(5, 2),
    max_favourable_excursion NUMERIC(10, 2),
    max_adverse_excursion NUMERIC(10, 2),
    exit_price NUMERIC(10, 2),
    exit_time TIMESTAMP,
    exit_reason VARCHAR(50),
    trade_outcome VARCHAR(20), -- WIN, LOSS, BREAKEVEN
    model_confidence_at_exit NUMERIC(5, 2),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_live_predictions_time ON live_trade_predictions_execution(prediction_time DESC);
CREATE INDEX idx_live_predictions_model ON live_trade_predictions_execution(model_version);

COMMENT ON TABLE live_trade_predictions_execution IS 'AUTO-FILLED - Live prediction to execution';

-- Continue in next part...
-- ============================================================================
-- PART 3: TRADING EXECUTION, RISK MANAGEMENT & ACCOUNTING TABLES
-- ============================================================================

-- ============================================================================
-- TABLE: trade_execution_log
-- PURPOSE: All trade execution details
-- STATUS: AUTO-FILLED - During live/paper trading
-- ============================================================================
CREATE TABLE trade_execution_log (
    trade_id BIGSERIAL PRIMARY KEY,
    trade_time TIMESTAMP NOT NULL,
    signal_time TIMESTAMP,
    strategy_name VARCHAR(100),
    strategy_id BIGINT REFERENCES strategy_master(strategy_id),
    trade_direction VARCHAR(10), -- BUY, SELL
    option_type VARCHAR(2), -- CE, PE
    strike_price NUMERIC(10, 2),
    entry_price NUMERIC(10, 2),
    exit_price NUMERIC(10, 2),
    quantity INTEGER,
    sl_price NUMERIC(10, 2),
    target_price NUMERIC(10, 2),
    trailing_sl NUMERIC(10, 2),
    pnl_points NUMERIC(10, 2),
    pnl_percent NUMERIC(5, 2),
    max_favourable_excursion NUMERIC(10, 2),
    max_adverse_excursion NUMERIC(10, 2),
    execution_slippage NUMERIC(10, 2),
    execution_latency_ms INTEGER,
    confidence_score NUMERIC(5, 2),
    model_version VARCHAR(50),
    trade_status VARCHAR(20), -- OPEN, CLOSED
    exit_reason VARCHAR(50), -- TARGET, SL, MANUAL, TIMEOUT
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_trade_execution_time ON trade_execution_log(trade_time DESC);
CREATE INDEX idx_trade_execution_strategy ON trade_execution_log(strategy_id);

COMMENT ON TABLE trade_execution_log IS 'AUTO-FILLED - Trade execution log';

-- ============================================================================
-- TABLE: prediction_error_analysis
-- PURPOSE: Post-trade error analysis for model improvement
-- STATUS: AUTO-FILLED - After trade closes
-- ============================================================================
CREATE TABLE prediction_error_analysis (
    id BIGSERIAL PRIMARY KEY,
    trade_id BIGINT REFERENCES trade_execution_log(trade_id),
    prediction_time TIMESTAMP,
    exit_time TIMESTAMP,
    model_version VARCHAR(50),
    predicted_direction VARCHAR(10),
    actual_direction VARCHAR(10),
    prediction_correct BOOLEAN,
    confidence_score NUMERIC(5, 2),
    pnl_points NUMERIC(10, 2),
    pnl_percent NUMERIC(5, 2),
    error_type VARCHAR(50), -- FALSE_POSITIVE, FALSE_NEGATIVE, EARLY_EXIT, LATE_EXIT
    error_subtype VARCHAR(100),
    market_regime_at_prediction VARCHAR(50),
    market_regime_at_exit VARCHAR(50),
    volatility_regime_at_prediction VARCHAR(20),
    volatility_regime_shift BOOLEAN,
    liquidity_condition VARCHAR(20),
    spread_points NUMERIC(10, 2),
    slippage_points NUMERIC(10, 2),
    feature_drift_score NUMERIC(5, 2),
    data_latency_ms INTEGER,
    signal_delay_seconds INTEGER,
    wrong_feature_importance TEXT,
    overfitting_flag BOOLEAN,
    underfitting_flag BOOLEAN,
    unexpected_news_impact BOOLEAN,
    macro_event_impact BOOLEAN,
    oi_anomaly_flag BOOLEAN,
    iv_spike_flag BOOLEAN,
    regime_change_flag BOOLEAN,
    execution_issue_flag BOOLEAN,
    risk_management_issue_flag BOOLEAN,
    stoploss_hit_reason TEXT,
    target_miss_reason TEXT,
    model_retrain_required BOOLEAN,
    retrain_priority_score NUMERIC(5, 2),
    improvement_notes TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_error_analysis_trade ON prediction_error_analysis(trade_id);
CREATE INDEX idx_error_analysis_model ON prediction_error_analysis(model_version);
CREATE INDEX idx_error_analysis_retrain ON prediction_error_analysis(model_retrain_required);

COMMENT ON TABLE prediction_error_analysis IS 'AUTO-FILLED - Prediction error analysis';

-- ============================================================================
-- TABLE: stoploss_target_tracker
-- PURPOSE: Track SL and target adjustments
-- STATUS: AUTO-FILLED - During active trades
-- ============================================================================
CREATE TABLE stoploss_target_tracker (
    id BIGSERIAL PRIMARY KEY,
    trade_id BIGINT REFERENCES trade_execution_log(trade_id),
    stoploss NUMERIC(10, 2),
    target NUMERIC(10, 2),
    trailing_sl NUMERIC(10, 2),
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_sl_target_trade ON stoploss_target_tracker(trade_id);

COMMENT ON TABLE stoploss_target_tracker IS 'AUTO-FILLED - SL/Target tracking';

-- ============================================================================
-- TABLE: margin_utilization_log
-- PURPOSE: Track margin usage over time
-- STATUS: AUTO-FILLED - Real-time updates
-- ============================================================================
CREATE TABLE margin_utilization_log (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT REFERENCES user_master(user_id),
    ts TIMESTAMP NOT NULL,
    available_margin NUMERIC(15, 2),
    used_margin NUMERIC(15, 2),
    exposure NUMERIC(15, 2),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_margin_log_user ON margin_utilization_log(user_id);
CREATE INDEX idx_margin_log_ts ON margin_utilization_log(ts DESC);

COMMENT ON TABLE margin_utilization_log IS 'AUTO-FILLED - Margin utilization';

-- ============================================================================
-- TABLE: strategy_performance_summary
-- PURPOSE: High-level strategy performance metrics
-- STATUS: AUTO-FILLED - Daily/Weekly calculation
-- ============================================================================
CREATE TABLE strategy_performance_summary (
    strategy_id BIGINT PRIMARY KEY REFERENCES strategy_master(strategy_id),
    strategy_name VARCHAR(100),
    total_trades INTEGER DEFAULT 0,
    winning_trades INTEGER DEFAULT 0,
    losing_trades INTEGER DEFAULT 0,
    win_rate_percent NUMERIC(5, 2),
    avg_profit_points NUMERIC(10, 2),
    avg_loss_points NUMERIC(10, 2),
    max_drawdown_percent NUMERIC(5, 2),
    sharpe_ratio NUMERIC(10, 4),
    expectancy_score NUMERIC(10, 2),
    last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

COMMENT ON TABLE strategy_performance_summary IS 'AUTO-FILLED - Strategy performance';

-- ============================================================================
-- TABLE: trade_mistake_journal
-- PURPOSE: Manual entry of trading mistakes for learning
-- STATUS: MANUAL FILL - Post-trade review
-- ============================================================================
CREATE TABLE trade_mistake_journal (
    id BIGSERIAL PRIMARY KEY,
    trade_id BIGINT REFERENCES trade_execution_log(trade_id),
    mistake_type VARCHAR(50), -- ENTRY_TIMING, EXIT_TIMING, POSITION_SIZE, SL_PLACEMENT
    description TEXT,
    corrective_action TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

COMMENT ON TABLE trade_mistake_journal IS 'MANUAL FILL - Mistake journal';

-- ============================================================================
-- TABLE: retraining_schedule
-- PURPOSE: Model retraining scheduler
-- STATUS: MANUAL/AUTO FILL - Scheduled tasks
-- ============================================================================
CREATE TABLE retraining_schedule (
    id BIGSERIAL PRIMARY KEY,
    model_version VARCHAR(50),
    next_retrain TIMESTAMP,
    last_retrain TIMESTAMP,
    status VARCHAR(20) DEFAULT 'SCHEDULED',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

COMMENT ON TABLE retraining_schedule IS 'AUTO-FILLED - Retraining schedule';

-- ============================================================================
-- TABLE: nifty_market_breadth_3min
-- PURPOSE: Market breadth with detailed metrics
-- STATUS: AUTO-FILLED - Real-time pipeline
-- ============================================================================
CREATE TABLE nifty_market_breadth_3min (
    id BIGSERIAL PRIMARY KEY,
    ts TIMESTAMP NOT NULL UNIQUE,
    advancing INTEGER,
    declining INTEGER,
    unchanged INTEGER,
    breadth_ratio NUMERIC(10, 4),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_nifty_breadth_ts ON nifty_market_breadth_3min(ts DESC);

COMMENT ON TABLE nifty_market_breadth_3min IS 'AUTO-FILLED - Nifty market breadth';

-- ============================================================================
-- TABLE: sectoral_indices_3min
-- PURPOSE: Sectoral index tracking
-- STATUS: AUTO-FILLED - Real-time pipeline
-- ============================================================================
CREATE TABLE sectoral_indices_3min (
    id BIGSERIAL PRIMARY KEY,
    ts TIMESTAMP NOT NULL,
    sector_name VARCHAR(50) NOT NULL,
    ltp NUMERIC(10, 2),
    change_pct NUMERIC(6, 2),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_sectoral_indices_ts ON sectoral_indices_3min(ts DESC);
CREATE INDEX idx_sectoral_indices_sector ON sectoral_indices_3min(sector_name);

COMMENT ON TABLE sectoral_indices_3min IS 'AUTO-FILLED - Sectoral indices';

-- ============================================================================
-- TABLE: gainer_loser_impact_on_nifty
-- PURPOSE: Impact of gainers/losers on Nifty movement
-- STATUS: AUTO-FILLED - Calculated
-- ============================================================================
CREATE TABLE gainer_loser_impact_on_nifty (
    id BIGSERIAL PRIMARY KEY,
    ts TIMESTAMP NOT NULL,
    symbol VARCHAR(20) NOT NULL,
    weight_in_nifty NUMERIC(6, 3),
    impact_score NUMERIC(8, 4),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_gainer_loser_impact_ts ON gainer_loser_impact_on_nifty(ts DESC);

COMMENT ON TABLE gainer_loser_impact_on_nifty IS 'AUTO-FILLED - Gainer/loser impact';

-- ============================================================================
-- TABLE: trading_knowledge_library
-- PURPOSE: Knowledge base for strategies
-- STATUS: MANUAL FILL - Documentation
-- ============================================================================
CREATE TABLE trading_knowledge_library (
    id BIGSERIAL PRIMARY KEY,
    topic VARCHAR(200),
    content TEXT,
    source VARCHAR(200),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

COMMENT ON TABLE trading_knowledge_library IS 'MANUAL FILL - Knowledge library';

-- ============================================================================
-- TABLE: execution_playbooks
-- PURPOSE: Scenario-based execution playbooks
-- STATUS: MANUAL FILL - Define playbooks
-- ============================================================================
CREATE TABLE execution_playbooks (
    id BIGSERIAL PRIMARY KEY,
    scenario VARCHAR(200),
    action_plan TEXT,
    expected_outcome TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

COMMENT ON TABLE execution_playbooks IS 'MANUAL FILL - Execution playbooks';

-- ============================================================================
-- MULTI-USER PROFIT & LOSS ACCOUNTING (CA GRADE)
-- ============================================================================

-- ============================================================================
-- TABLE: user_level_trade_log
-- PURPOSE: All trades mapped to users
-- STATUS: AUTO-FILLED - Every trade
-- ============================================================================
CREATE TABLE user_level_trade_log (
    trade_id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES user_master(user_id),
    account_id BIGINT REFERENCES trading_account_master(account_id),
    trade_time TIMESTAMP NOT NULL,
    symbol VARCHAR(50),
    strike_price NUMERIC(10, 2),
    option_type VARCHAR(2),
    entry_price NUMERIC(10, 2),
    exit_price NUMERIC(10, 2),
    quantity INTEGER,
    pnl_points NUMERIC(10, 2),
    pnl_amount NUMERIC(15, 2),
    brokerage NUMERIC(10, 2),
    taxes NUMERIC(10, 2),
    net_pnl NUMERIC(15, 2),
    strategy_name VARCHAR(100),
    model_version VARCHAR(50),
    trade_status VARCHAR(20),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_user_trade_log_user ON user_level_trade_log(user_id);
CREATE INDEX idx_user_trade_log_time ON user_level_trade_log(trade_time DESC);

COMMENT ON TABLE user_level_trade_log IS 'AUTO-FILLED - User trade log';

-- ============================================================================
-- TABLE: charges_breakdown_per_trade
-- PURPOSE: Detailed charge breakdown for each trade
-- STATUS: AUTO-FILLED - Every trade
-- ============================================================================
CREATE TABLE charges_breakdown_per_trade (
    charge_id BIGSERIAL PRIMARY KEY,
    trade_id BIGINT REFERENCES user_level_trade_log(trade_id),
    user_id BIGINT REFERENCES user_master(user_id),
    brokerage_charge NUMERIC(10, 2),
    exchange_txn_charge NUMERIC(10, 2),
    sebi_charge NUMERIC(10, 2),
    gst_charge NUMERIC(10, 2),
    stamp_duty NUMERIC(10, 2),
    other_charge NUMERIC(10, 2),
    total_charge NUMERIC(10, 2),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_charges_trade ON charges_breakdown_per_trade(trade_id);

COMMENT ON TABLE charges_breakdown_per_trade IS 'AUTO-FILLED - Charge breakdown';

-- ============================================================================
-- TABLE: capital_and_fund_flow
-- PURPOSE: Track deposits, withdrawals, margin changes
-- STATUS: MANUAL/AUTO FILL - Fund movements
-- ============================================================================
CREATE TABLE capital_and_fund_flow (
    entry_id BIGSERIAL PRIMARY KEY,
    entry_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    user_id BIGINT REFERENCES user_master(user_id),
    account_id BIGINT REFERENCES trading_account_master(account_id),
    transaction_type VARCHAR(50), -- DEPOSIT, WITHDRAWAL, PROFIT, LOSS, BROKERAGE
    amount NUMERIC(15, 2),
    balance_after_transaction NUMERIC(15, 2),
    margin_used NUMERIC(15, 2),
    margin_available NUMERIC(15, 2),
    source VARCHAR(100),
    remarks TEXT
);

CREATE INDEX idx_fund_flow_user ON capital_and_fund_flow(user_id);
CREATE INDEX idx_fund_flow_time ON capital_and_fund_flow(entry_time DESC);

COMMENT ON TABLE capital_and_fund_flow IS 'MANUAL/AUTO FILL - Fund flow';

-- ============================================================================
-- TABLE: user_daily_trading_pnl_ledger
-- PURPOSE: Daily P&L ledger (CA-grade accounting)
-- STATUS: AUTO-FILLED - End of day calculation
-- ============================================================================
CREATE TABLE user_daily_trading_pnl_ledger (
    ledger_id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES user_master(user_id),
    account_id BIGINT REFERENCES trading_account_master(account_id),
    trade_date DATE NOT NULL,
    opening_balance NUMERIC(15, 2),
    capital_added NUMERIC(15, 2),
    capital_withdrawn NUMERIC(15, 2),
    total_capital_available NUMERIC(15, 2),
    margin_used_intraday NUMERIC(15, 2),
    margin_used_positional NUMERIC(15, 2),
    total_trades_executed INTEGER DEFAULT 0,
    gross_profit NUMERIC(15, 2),
    gross_loss NUMERIC(15, 2),
    net_trading_pnl NUMERIC(15, 2),
    brokerage_charges NUMERIC(10, 2),
    exchange_transaction_charges NUMERIC(10, 2),
    sebi_charges NUMERIC(10, 2),
    gst_charges NUMERIC(10, 2),
    stamp_duty NUMERIC(10, 2),
    other_charges NUMERIC(10, 2),
    total_trade_charges NUMERIC(10, 2),
    slippage_cost NUMERIC(10, 2),
    net_pnl_after_charges NUMERIC(15, 2),
    platform_fee NUMERIC(10, 2),
    subscription_fee NUMERIC(10, 2),
    cumulative_pnl NUMERIC(15, 2),
    closing_balance NUMERIC(15, 2),
    max_intraday_drawdown NUMERIC(15, 2),
    roi_percent NUMERIC(5, 2),
    winning_trades_count INTEGER DEFAULT 0,
    losing_trades_count INTEGER DEFAULT 0,
    largest_win_trade NUMERIC(15, 2),
    largest_loss_trade NUMERIC(15, 2),
    reconciliation_difference NUMERIC(15, 2),
    remarks TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(user_id, trade_date)
);

CREATE INDEX idx_daily_ledger_user ON user_daily_trading_pnl_ledger(user_id);
CREATE INDEX idx_daily_ledger_date ON user_daily_trading_pnl_ledger(trade_date DESC);

COMMENT ON TABLE user_daily_trading_pnl_ledger IS 'AUTO-FILLED - Daily P&L ledger';

-- ============================================================================
-- TABLE: drawdown_tracking
-- PURPOSE: Track equity drawdown over time
-- STATUS: AUTO-FILLED - Real-time calculation
-- ============================================================================
CREATE TABLE drawdown_tracking (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT REFERENCES user_master(user_id),
    ts TIMESTAMP NOT NULL,
    equity NUMERIC(15, 2),
    peak_equity NUMERIC(15, 2),
    drawdown_pct NUMERIC(5, 2),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_drawdown_user ON drawdown_tracking(user_id);
CREATE INDEX idx_drawdown_ts ON drawdown_tracking(ts DESC);

COMMENT ON TABLE drawdown_tracking IS 'AUTO-FILLED - Drawdown tracking';

-- ============================================================================
-- TABLE: broker_orderbook_raw
-- PURPOSE: Raw order responses from broker (Zerodha)
-- STATUS: AUTO-FILLED - Every order
-- ============================================================================
CREATE TABLE broker_orderbook_raw (
    order_id VARCHAR(100) PRIMARY KEY,
    order_time TIMESTAMP NOT NULL,
    symbol VARCHAR(50),
    instrument_token BIGINT,
    order_type VARCHAR(20), -- MARKET, LIMIT, SL, SL-M
    transaction_type VARCHAR(10), -- BUY, SELL
    quantity INTEGER,
    price NUMERIC(10, 2),
    trigger_price NUMERIC(10, 2),
    order_status VARCHAR(20), -- OPEN, COMPLETE, CANCELLED, REJECTED
    filled_quantity INTEGER,
    pending_quantity INTEGER,
    average_price NUMERIC(10, 2),
    exchange_timestamp TIMESTAMP,
    rejection_reason TEXT,
    api_latency_ms INTEGER,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_broker_orderbook_time ON broker_orderbook_raw(order_time DESC);
CREATE INDEX idx_broker_orderbook_symbol ON broker_orderbook_raw(symbol);

COMMENT ON TABLE broker_orderbook_raw IS 'AUTO-FILLED - Broker orderbook';

-- ============================================================================
-- TABLE: slippage_and_execution_quality
-- PURPOSE: Track execution quality metrics
-- STATUS: AUTO-FILLED - Every execution
-- ============================================================================
CREATE TABLE slippage_and_execution_quality (
    id BIGSERIAL PRIMARY KEY,
    order_time TIMESTAMP NOT NULL,
    execution_time TIMESTAMP,
    expected_price NUMERIC(10, 2),
    executed_price NUMERIC(10, 2),
    slippage_points NUMERIC(10, 2),
    slippage_percent NUMERIC(5, 2),
    bid_ask_spread_points NUMERIC(10, 2),
    liquidity_score NUMERIC(5, 2),
    market_impact_cost NUMERIC(10, 2),
    execution_quality_score NUMERIC(5, 2),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_slippage_exec_time ON slippage_and_execution_quality(execution_time DESC);

COMMENT ON TABLE slippage_and_execution_quality IS 'AUTO-FILLED - Execution quality';

-- ============================================================================
-- TABLE: position_sizing_decisions
-- PURPOSE: Dynamic position sizing calculation
-- STATUS: AUTO-FILLED - Before each trade
-- ============================================================================
CREATE TABLE position_sizing_decisions (
    id BIGSERIAL PRIMARY KEY,
    decision_time TIMESTAMP NOT NULL,
    capital_available NUMERIC(15, 2),
    risk_per_trade_percent NUMERIC(5, 2),
    volatility_adjustment_factor NUMERIC(5, 2),
    liquidity_adjustment_factor NUMERIC(5, 2),
    confidence_adjustment_factor NUMERIC(5, 2),
    final_position_size_percent NUMERIC(5, 2),
    margin_required NUMERIC(15, 2),
    leverage_used NUMERIC(5, 2),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_position_sizing_time ON position_sizing_decisions(decision_time DESC);

COMMENT ON TABLE position_sizing_decisions IS 'AUTO-FILLED - Position sizing';

-- ============================================================================
-- TABLE: feature_drift_monitor
-- PURPOSE: Monitor feature distribution drift
-- STATUS: AUTO-FILLED - Periodic calculation
-- ============================================================================
CREATE TABLE feature_drift_monitor (
    id BIGSERIAL PRIMARY KEY,
    candle_time TIMESTAMP NOT NULL,
    feature_name VARCHAR(100),
    current_value NUMERIC(15, 6),
    historical_mean NUMERIC(15, 6),
    historical_std NUMERIC(15, 6),
    drift_zscore NUMERIC(10, 4),
    drift_flag BOOLEAN DEFAULT false,
    retrain_trigger BOOLEAN DEFAULT false,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_feature_drift_time ON feature_drift_monitor(candle_time DESC);
CREATE INDEX idx_feature_drift_flag ON feature_drift_monitor(drift_flag);

COMMENT ON TABLE feature_drift_monitor IS 'AUTO-FILLED - Feature drift monitoring';

-- ============================================================================
-- TABLE: portfolio_exposure_tracking
-- PURPOSE: Track portfolio-level Greeks and exposure
-- STATUS: AUTO-FILLED - Real-time updates
-- ============================================================================
CREATE TABLE portfolio_exposure_tracking (
    id BIGSERIAL PRIMARY KEY,
    timestamp TIMESTAMP NOT NULL,
    total_open_positions INTEGER,
    net_delta NUMERIC(15, 6),
    net_gamma NUMERIC(15, 6),
    net_theta NUMERIC(15, 6),
    net_vega NUMERIC(15, 6),
    net_pnl NUMERIC(15, 2),
    margin_used NUMERIC(15, 2),
    margin_available NUMERIC(15, 2),
    portfolio_heat_percent NUMERIC(5, 2),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_portfolio_exposure_ts ON portfolio_exposure_tracking(timestamp DESC);

COMMENT ON TABLE portfolio_exposure_tracking IS 'AUTO-FILLED - Portfolio exposure';

-- Continue in next part with Master Feature Table...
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
