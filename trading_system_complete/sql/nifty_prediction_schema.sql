-- ============================================================================
-- SQL migration for NIFTY Support/Resistance prediction tracking
-- Adds tables for predictions, actuals, and performance metrics
-- Run with: psql -U postgres -d trading_db -f sql/nifty_prediction_schema.sql
-- ============================================================================
-- Table 1: nifty_sr_predictions
-- Stores predicted support/resistance levels fetched daily
-- ============================================================================
CREATE TABLE IF NOT EXISTS nifty_sr_predictions (
    id SERIAL PRIMARY KEY,
    date DATE NOT NULL UNIQUE,
    time_fetched TIMESTAMP NOT NULL DEFAULT NOW(),
    
    -- Support Levels
    s3 NUMERIC(10, 2),
    s2 NUMERIC(10, 2),
    s1 NUMERIC(10, 2),
    
    -- Resistance Levels
    r1 NUMERIC(10, 2),
    r2 NUMERIC(10, 2),
    r3 NUMERIC(10, 2),
    
    -- Metadata
    source_url TEXT,
    extraction_method VARCHAR(50),
    levels_found INT,
    confidence_score NUMERIC(5, 2) DEFAULT 0.0,
    data_source VARCHAR(50) DEFAULT 'google_search',
    
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW(),
    
    CONSTRAINT check_positive_support CHECK (s1 > 0 AND s2 > 0 AND s3 > 0),
    CONSTRAINT check_positive_resistance CHECK (r1 > 0 AND r2 > 0 AND r3 > 0),
    CONSTRAINT check_support_order CHECK (s3 < s2 AND s2 < s1),
    CONSTRAINT check_resistance_order CHECK (r1 < r2 AND r2 < r3)
);

CREATE INDEX idx_nifty_predictions_date ON nifty_sr_predictions(date DESC);
CREATE INDEX idx_nifty_predictions_created ON nifty_sr_predictions(created_at DESC);

-- ============================================================================
-- Table 2: nifty_sr_actuals
-- Stores end-of-day actual NIFTY market data
-- ============================================================================
CREATE TABLE IF NOT EXISTS nifty_sr_actuals (
    id SERIAL PRIMARY KEY,
    date DATE NOT NULL UNIQUE,
    
    -- OHLCV
    open NUMERIC(10, 2) NOT NULL,
    high NUMERIC(10, 2) NOT NULL,
    low NUMERIC(10, 2) NOT NULL,
    close NUMERIC(10, 2) NOT NULL,
    volume BIGINT,
    
    -- Computed fields
    daily_range NUMERIC(10, 2) GENERATED ALWAYS AS (high - low) STORED,
    daily_change NUMERIC(10, 2) GENERATED ALWAYS AS (close - open) STORED,
    daily_change_pct NUMERIC(5, 2) GENERATED ALWAYS AS ((close - open) / open * 100) STORED,
    
    -- Metadata
    data_source VARCHAR(50) DEFAULT 'zerodha',
    captured_at TIMESTAMP NOT NULL DEFAULT NOW(),
    
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW(),
    
    CONSTRAINT check_positive_ohlc CHECK (open > 0 AND high > 0 AND low > 0 AND close > 0),
    CONSTRAINT check_high_above_low CHECK (high >= low)
);

CREATE INDEX idx_nifty_actuals_date ON nifty_sr_actuals(date DESC);
CREATE INDEX idx_nifty_actuals_range ON nifty_sr_actuals(daily_range DESC);

-- ============================================================================
-- Table 3: prediction_performance
-- Links predictions to actuals and stores accuracy metrics
-- ============================================================================
CREATE TABLE IF NOT EXISTS prediction_performance (
    id SERIAL PRIMARY KEY,
    
    -- Foreign Keys (soft references to avoid FK constraints for CSV data)
    prediction_date DATE NOT NULL,
    actual_date DATE NOT NULL,
    
    -- Accuracy Metrics for Support Levels
    s3_touched BOOLEAN,
    s2_touched BOOLEAN,
    s1_touched BOOLEAN,
    s1_accuracy VARCHAR(20),  -- 'GOOD', 'PARTIAL', 'MISS'
    s1_miss_pct NUMERIC(5, 2),
    
    -- Accuracy Metrics for Resistance Levels
    r1_touched BOOLEAN,
    r2_touched BOOLEAN,
    r3_touched BOOLEAN,
    r1_accuracy VARCHAR(20),  -- 'GOOD', 'PARTIAL', 'MISS'
    r1_miss_pct NUMERIC(5, 2),
    
    -- Overall Performance
    levels_hit INT,
    total_levels INT,
    overall_accuracy_pct NUMERIC(5, 2),
    accuracy_grade VARCHAR(5),  -- 'A', 'B', 'C', 'D', 'F'
    
    -- LLM Analysis Reference
    has_llm_analysis BOOLEAN DEFAULT FALSE,
    llm_provider VARCHAR(50),
    llm_analysis_date TIMESTAMP,
    
    -- Metadata
    analysis_notes TEXT,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW(),
    
    CONSTRAINT check_hit_count CHECK (levels_hit >= 0 AND levels_hit <= total_levels),
    CONSTRAINT check_accuracy_pct CHECK (overall_accuracy_pct >= 0 AND overall_accuracy_pct <= 100)
);

CREATE INDEX idx_prediction_perf_dates ON prediction_performance(prediction_date DESC, actual_date DESC);
CREATE INDEX idx_prediction_perf_accuracy ON prediction_performance(overall_accuracy_pct DESC);
CREATE INDEX idx_prediction_perf_llm ON prediction_performance(has_llm_analysis, llm_provider);

-- ============================================================================
-- Table 4: prediction_failure_analysis
-- Stores LLM analysis of why predictions failed
-- ============================================================================
CREATE TABLE IF NOT EXISTS prediction_failure_analysis (
    id SERIAL PRIMARY KEY,
    
    performance_id INT REFERENCES prediction_performance(id) ON DELETE CASCADE,
    prediction_date DATE NOT NULL,
    
    -- Analysis Content
    primary_reason TEXT,
    market_context TEXT,
    failure_type VARCHAR(50),  -- 'directional_miss', 'magnitude_miss', 'timing_miss'
    recommendation TEXT,
    full_analysis TEXT,
    
    -- LLM Details
    llm_provider VARCHAR(50),
    model_version VARCHAR(50),
    tokens_used INT,
    
    -- Feedback Loop
    analysis_quality_score NUMERIC(3, 2),  -- 0.0 to 1.0
    trader_feedback TEXT,
    model_retrain_useful BOOLEAN,
    
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_failure_analysis_date ON prediction_failure_analysis(prediction_date DESC);
CREATE INDEX idx_failure_analysis_type ON prediction_failure_analysis(failure_type);
CREATE INDEX idx_failure_analysis_quality ON prediction_failure_analysis(analysis_quality_score DESC);

-- ============================================================================
-- Table 5: nifty_metrics_daily
-- Daily summary statistics for trend analysis
-- ============================================================================
CREATE TABLE IF NOT EXISTS nifty_metrics_daily (
    id SERIAL PRIMARY KEY,
    date DATE NOT NULL UNIQUE,
    
    -- Price Movement
    open_price NUMERIC(10, 2),
    close_price NUMERIC(10, 2),
    high_price NUMERIC(10, 2),
    low_price NUMERIC(10, 2),
    
    -- Statistics
    volatility_pct NUMERIC(5, 2),  -- (High-Low)/Close * 100
    direction VARCHAR(10),  -- 'UP', 'DOWN', 'NEUTRAL'
    
    -- Prediction Performance Aggregates
    predictions_made INT DEFAULT 0,
    predictions_accurate INT DEFAULT 0,
    accuracy_rate_pct NUMERIC(5, 2),
    
    -- Model Performance Feedback
    model_adjustment_needed BOOLEAN DEFAULT FALSE,
    notes TEXT,
    
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_metrics_daily_date ON nifty_metrics_daily(date DESC);
CREATE INDEX idx_metrics_daily_volatility ON nifty_metrics_daily(volatility_pct DESC);

-- ============================================================================
-- Views for Analytics
-- ============================================================================

-- View: Last 30 days prediction accuracy
CREATE OR REPLACE VIEW vw_prediction_accuracy_30d AS
SELECT 
    DATE_TRUNC('day', pp.prediction_date)::DATE as date,
    COUNT(*) as total_predictions,
    SUM(CASE WHEN pp.overall_accuracy_pct >= 70 THEN 1 ELSE 0 END) as high_accuracy_count,
    ROUND(AVG(pp.overall_accuracy_pct), 2) as avg_accuracy_pct,
    ROUND(MIN(pp.overall_accuracy_pct), 2) as min_accuracy_pct,
    ROUND(MAX(pp.overall_accuracy_pct), 2) as max_accuracy_pct
FROM prediction_performance pp
WHERE pp.prediction_date >= CURRENT_DATE - INTERVAL '30 days'
GROUP BY DATE_TRUNC('day', pp.prediction_date)
ORDER BY date DESC;

-- View: Prediction failure reasons summary
CREATE OR REPLACE VIEW vw_failure_reasons AS
SELECT 
    pfa.failure_type,
    COUNT(*) as count,
    ROUND(COUNT(*) * 100.0 / (SELECT COUNT(*) FROM prediction_failure_analysis), 2) as percentage
FROM prediction_failure_analysis pfa
WHERE pfa.created_at >= CURRENT_DATE - INTERVAL '90 days'
GROUP BY pfa.failure_type
ORDER BY count DESC;

-- View: Recent high-quality analyses
CREATE OR REPLACE VIEW vw_quality_analyses_recent AS
SELECT 
    pfa.id,
    pfa.prediction_date,
    pfa.failure_type,
    pfa.analysis_quality_score,
    pfa.llm_provider,
    pfa.primary_reason,
    pfa.recommendation,
    pfa.created_at
FROM prediction_failure_analysis pfa
WHERE pfa.analysis_quality_score >= 0.7
  AND pfa.created_at >= CURRENT_DATE - INTERVAL '30 days'
ORDER BY pfa.analysis_quality_score DESC, pfa.created_at DESC;

-- ============================================================================
-- Sample Data (Optional - for testing)
-- Uncomment to load sample data
-- ============================================================================

-- INSERT INTO nifty_sr_predictions (date, s3, s2, s1, r1, r2, r3, source_url, extraction_method, levels_found)
-- VALUES ('2026-04-10', 23000, 23050, 23100, 23500, 23550, 23600, 'https://www.google.com/search?q=...', 'google_search_parse', 6);

-- INSERT INTO nifty_sr_actuals (date, open, high, low, close, volume)
-- VALUES ('2026-04-10', 23250, 23450, 23100, 23400, 5000000);

-- ============================================================================
-- Permissions (Optional - adjust for your user)
-- ============================================================================
-- GRANT SELECT, INSERT, UPDATE ON nifty_sr_predictions TO your_app_user;
-- GRANT SELECT, INSERT, UPDATE ON nifty_sr_actuals TO your_app_user;
-- GRANT SELECT, INSERT, UPDATE ON prediction_performance TO your_app_user;
-- GRANT SELECT, INSERT, UPDATE ON prediction_failure_analysis TO your_app_user;
-- GRANT SELECT ON vw_prediction_accuracy_30d TO your_app_user;
-- GRANT SELECT ON vw_failure_reasons TO your_app_user;
