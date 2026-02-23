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
