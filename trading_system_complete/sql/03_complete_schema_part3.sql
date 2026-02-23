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
