..\.venv\Scripts\Activate.ps1




-- ============================================================================
-- TRADING SYSTEM - COMPLETE DATABASE SCHEMA (SINGLE CONSOLIDATED FILE)
-- Database: trading_db | PostgreSQL 16+
-- ============================================================================
-- IMPORTANT RULES:
--   1. NEVER DROP tables or columns - only ADD
--   2. All CREATE statements use IF NOT EXISTS (safe to re-run)
--   3. Run this to set up a fresh DB or verify an existing one
--   4. After fresh setup, run the MANUAL DATA SECTION at the bottom
-- ============================================================================
-- TABLE CATEGORIES:
--   [AUTO]  - Populated automatically by pipelines (needs Zerodha keys)
--   [MANUAL-DAILY]     - Insert fresh data every trading day
--   [MANUAL-WEEKLY]    - Update once per week
--   [MANUAL-MONTHLY]   - Update once per month
--   [MANUAL-QUARTERLY] - Update once per quarter
--   [MANUAL-HALF-YEAR] - Update twice a year
--   [MANUAL-YEARLY]    - Update once a year
--   [MANUAL-ONE-TIME]  - Initial setup only
--   [SYSTEM]           - Auto-managed by triggers/functions
-- ============================================================================

-- Enable required extensions
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pg_trgm";

﻿--
--
-- Name: pg_trgm; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public;


--
-- Name: EXTENSION pg_trgm; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION pg_trgm IS 'text similarity measurement and index searching based on trigrams';


--
-- Name: uuid-ossp; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS "uuid-ossp" WITH SCHEMA public;


--
-- Name: EXTENSION "uuid-ossp"; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION "uuid-ossp" IS 'generate universally unique identifiers (UUIDs)';


--
-- Name: calculate_master_features(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.calculate_master_features() RETURNS trigger
    LANGUAGE plpgsql
    AS $$

BEGIN

    -- ======================================================================

    -- Support/Resistance Calculation (Simple Pivot-Based)

    -- ======================================================================

    -- Get recent high/low for pivot calculation

    DECLARE

        v_recent_high NUMERIC(10,2);

        v_recent_low NUMERIC(10,2);

        v_recent_close NUMERIC(10,2);

        v_pivot NUMERIC(10,2);

        v_s1 NUMERIC(10,2);

        v_r1 NUMERIC(10,2);

        v_current_price NUMERIC(10,2);

    BEGIN

        -- Get last 20 candles high/low/close

        SELECT MAX(high_price), MIN(low_price), close_price INTO v_recent_high, v_recent_low, v_recent_close

        FROM master_trading_feature_table

        WHERE candle_time >= (NEW.candle_time - INTERVAL '20 days')

        ORDER BY candle_time DESC LIMIT 1;

        

        -- Calculate pivot points

        IF v_recent_high IS NOT NULL AND v_recent_low IS NOT NULL THEN

            v_pivot := (v_recent_high + v_recent_low + v_recent_close) / 3;

            v_s1 := (2 * v_pivot) - v_recent_high;

            v_r1 := (2 * v_pivot) - v_recent_low;

            v_current_price := NEW.close_price;

            

            -- Update S/R levels

            NEW.nearest_support_level := v_s1;

            NEW.nearest_resistance_level := v_r1;

            NEW.pivot_point := v_pivot;

            

            -- Calculate distances

            IF v_s1 > 0 THEN

                NEW.distance_to_support_percent := ABS((v_current_price - v_s1) / v_s1) * 100;

            END IF;

            

            IF v_current_price > 0 THEN

                NEW.distance_to_resistance_percent := ABS((v_r1 - v_current_price) / v_current_price) * 100;

            END IF;

        END IF;

    END;

    

    -- ======================================================================

    -- Volume Profile Metrics

    -- ======================================================================

    DECLARE

        v_volume_sum BIGINT;

        v_volume_weighted_sum NUMERIC;

    BEGIN

        SELECT SUM(volume), SUM(close_price * volume) INTO v_volume_sum, v_volume_weighted_sum

        FROM master_trading_feature_table

        WHERE candle_time >= (NEW.candle_time - INTERVAL '20 days')

        AND volume > 0;

        

        IF v_volume_sum > 0 AND v_volume_weighted_sum > 0 THEN

            NEW.volume_weighted_average_price := v_volume_weighted_sum / v_volume_sum;

        END IF;

    END;

    

    -- ======================================================================

    -- Volatility Regime Detection

    -- ======================================================================

    DECLARE

        v_realized_vol NUMERIC(10,4);

        v_avg_atr NUMERIC(10,2);

        v_volatility_zscore NUMERIC(10,4);

    BEGIN

        SELECT AVG(close_return::NUMERIC), AVG(atr_14)

        INTO v_realized_vol, v_avg_atr

        FROM master_trading_feature_table

        WHERE candle_time >= (NEW.candle_time - INTERVAL '10 days');

        

        -- Volatility Z-score for anomaly detection

        IF v_avg_atr > 0 AND NEW.atr_14 > 0 THEN

            v_volatility_zscore := (NEW.atr_14 - v_avg_atr) / NULLIF(v_avg_atr, 0);

            NEW.volatility_zscore := v_volatility_zscore;

            

            -- Flag if extreme volatility

            IF ABS(v_volatility_zscore) > 2 THEN

                NEW.volatility_regime_transition := TRUE;

            END IF;

        END IF;

    END;

    

    -- ======================================================================

    -- Regime Analysis

    -- ======================================================================

    DECLARE

        v_avg_return NUMERIC(10,4);

        v_std_return NUMERIC(10,4);

        v_trend_strength NUMERIC(5,2);

    BEGIN

        SELECT AVG(close_return::NUMERIC), STDDEV(close_return::NUMERIC)

        INTO v_avg_return, v_std_return

        FROM master_trading_feature_table

        WHERE candle_time >= (NEW.candle_time - INTERVAL '5 days');

        

        IF v_std_return > 0 THEN

            v_trend_strength := (ABS(v_avg_return) / v_std_return) * 10;

            NEW.trend_strength_score := CASE 

                WHEN v_trend_strength > 100 THEN 100

                WHEN v_trend_strength < 0 THEN 0

                ELSE v_trend_strength

            END;

        END IF;

    END;

    

    -- ======================================================================

    -- Liquidity Quality Score

    -- ======================================================================

    DECLARE

        v_spread_pct NUMERIC(10,6);

        v_liquidity_score NUMERIC(5,2);

    BEGIN

        IF NEW.spread_points > 0 AND NEW.close_price > 0 THEN

            v_spread_pct := (NEW.spread_points / NEW.close_price) * 100;

            

            v_liquidity_score := 100 - (v_spread_pct * 10);

            v_liquidity_score := GREATEST(0, LEAST(100, v_liquidity_score));

            

            -- Boost if volume is high

            IF NEW.volume > 1000000 THEN

                v_liquidity_score := LEAST(100, v_liquidity_score + 20);

            END IF;

            

            NEW.liquidity_quality_score := v_liquidity_score;

            

            -- Set execution confidence

            NEW.execution_confidence_score := LEAST(100, 50 + (v_liquidity_score * 0.5));

            

            -- Set slippage expectation

            NEW.slippage_expectation := v_spread_pct * 0.5;

        END IF;

    END;

    

    -- ======================================================================

    -- Sentiment Metrics from Options Data

    -- ======================================================================

    DECLARE

        v_pcr NUMERIC(10,4);

        v_sentiment NUMERIC(5,2);

    BEGIN

        IF NEW.volume_ce > 0 THEN

            v_pcr := NEW.volume_pe::NUMERIC / NEW.volume_ce;

            NEW.put_call_volume_ratio := v_pcr;

            

            -- Calculate sentiment (0 = bearish, 50 = neutral, 100 = bullish)

            v_sentiment := 50 + (COALESCE(NEW.close_return::NUMERIC, 0) * 10) + (v_pcr * 5);

            NEW.market_sentiment_composite := GREATEST(0, LEAST(100, v_sentiment));

            

            -- Fear/Greed index mirrors sentiment

            NEW.fear_greed_index := NEW.market_sentiment_composite;

            

            -- Contrarian indicator

            NEW.contrarian_indicator := 100 - NEW.market_sentiment_composite;

        END IF;

    END;

    

    RETURN NEW;

END;

$$;


--
-- Name: maintain_master_features_table(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.maintain_master_features_table() RETURNS TABLE(maintenance_task character varying, status character varying, record_count integer)
    LANGUAGE plpgsql
    AS $$

BEGIN

    -- Update updated_at timestamp for all records (triggers feature calculation)

    UPDATE master_trading_feature_table

    SET updated_at = NOW()

    WHERE updated_at IS NULL OR updated_at < NOW() - INTERVAL '1 day';

    

    RETURN QUERY SELECT 'Feature Calculation'::VARCHAR, 'completed'::VARCHAR, (SELECT COUNT(*)::INTEGER FROM master_trading_feature_table);

    

    -- Archive old records if needed

    DELETE FROM master_trading_feature_table

    WHERE candle_time < NOW() - INTERVAL '1 year';

    

    RETURN QUERY SELECT 'Archive Old Records'::VARCHAR, 'completed'::VARCHAR, (SELECT COUNT(*)::INTEGER FROM master_trading_feature_table);

    

    -- Rebuild indexes

    REINDEX TABLE master_trading_feature_table;

    

    RETURN QUERY SELECT 'Index Rebuild'::VARCHAR, 'completed'::VARCHAR, (SELECT COUNT(*)::INTEGER FROM master_trading_feature_table);

END;

$$;


--
-- Name: update_corporate_events_timestamp(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.update_corporate_events_timestamp() RETURNS trigger
    LANGUAGE plpgsql
    AS $$

BEGIN

    NEW.updated_at = CURRENT_TIMESTAMP;

    RETURN NEW;

END;

$$;


--
-- Name: update_master_features_batch(integer, integer); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.update_master_features_batch(p_limit integer DEFAULT 100, p_hours_back integer DEFAULT 1) RETURNS TABLE(updated_count integer, update_timestamp timestamp without time zone, status character varying)
    LANGUAGE plpgsql
    AS $$

DECLARE

    v_updated_count INTEGER := 0;

    v_record_id BIGINT;

    v_record master_trading_feature_table%ROWTYPE;

    v_cursor CURSOR FOR

        SELECT * FROM master_trading_feature_table

        WHERE candle_time >= (NOW() - INTERVAL '1 hour' * p_hours_back)

        ORDER BY candle_time DESC

        LIMIT p_limit;

BEGIN

    OPEN v_cursor;

    

    LOOP

        FETCH v_cursor INTO v_record;

        EXIT WHEN NOT FOUND;

        

        -- Update record (trigger will calculate features)

        UPDATE master_trading_feature_table

        SET updated_at = NOW()

        WHERE id = v_record.id;

        

        v_updated_count := v_updated_count + 1;

    END LOOP;

    

    CLOSE v_cursor;

    

    RETURN QUERY SELECT v_updated_count, NOW(), 'success'::VARCHAR;

END;

$$;


--
-- Name: update_updated_at_column(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.update_updated_at_column() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    NEW.updated_at = CURRENT_TIMESTAMP;
    RETURN NEW;
END;
$$;


SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: api_rate_limit_logs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS api_rate_limit_logs (
    id bigint NOT NULL,
    ts timestamp without time zone NOT NULL,
    api_name character varying(100),
    calls integer,
    limit_hit boolean DEFAULT false,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE api_rate_limit_logs; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.api_rate_limit_logs IS 'AUTO-FILLED - API rate limit tracking';


--
-- Name: api_rate_limit_logs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS api_rate_limit_logs_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: api_rate_limit_logs_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.api_rate_limit_logs_id_seq OWNED BY public.api_rate_limit_logs.id;


--
-- Name: best_time_strategy_tracker; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS best_time_strategy_tracker (
    tracker_id integer NOT NULL,
    evaluation_date date NOT NULL,
    time_slot character varying(20),
    trades_in_slot integer,
    wins_in_slot integer,
    avg_pnl_in_slot numeric(10,2),
    win_rate_in_slot numeric(5,4),
    market_condition character varying(50),
    best_strategy character varying(100),
    best_strategy_win_rate numeric(5,4),
    best_strategy_avg_pnl numeric(10,2),
    best_model character varying(50),
    best_model_accuracy numeric(5,4),
    is_recommended_time boolean,
    risk_level character varying(20),
    last_backtest_date date,
    sample_size integer,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE best_time_strategy_tracker; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.best_time_strategy_tracker IS 'Find best time and strategy combinations';


--
-- Name: best_time_strategy_tracker_tracker_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS best_time_strategy_tracker_tracker_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: best_time_strategy_tracker_tracker_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.best_time_strategy_tracker_tracker_id_seq OWNED BY public.best_time_strategy_tracker.tracker_id;


--
-- Name: bond_yield_data; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS bond_yield_data (
    id bigint NOT NULL,
    ts timestamp without time zone NOT NULL,
    country character varying(50) NOT NULL,
    yield numeric(5,4),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE bond_yield_data; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.bond_yield_data IS 'AUTO-FILLED - Bond yield data';


--
-- Name: bond_yield_data_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS bond_yield_data_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: bond_yield_data_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.bond_yield_data_id_seq OWNED BY public.bond_yield_data.id;


--
-- Name: broker_orderbook_raw; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS broker_orderbook_raw (
    order_id character varying(100) NOT NULL,
    order_time timestamp without time zone NOT NULL,
    symbol character varying(50),
    instrument_token bigint,
    order_type character varying(20),
    transaction_type character varying(10),
    quantity integer,
    price numeric(10,2),
    trigger_price numeric(10,2),
    order_status character varying(20),
    filled_quantity integer,
    pending_quantity integer,
    average_price numeric(10,2),
    exchange_timestamp timestamp without time zone,
    rejection_reason text,
    api_latency_ms integer,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE broker_orderbook_raw; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.broker_orderbook_raw IS 'AUTO-FILLED - Broker orderbook';


--
-- Name: budget_and_macro_events; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS budget_and_macro_events (
    id bigint NOT NULL,
    event_date date NOT NULL,
    event_time time without time zone,
    macro_type character varying(50),
    announcement_title character varying(500),
    expected_impact character varying(20),
    actual_impact character varying(20),
    inflation_data numeric(5,2),
    interest_rate numeric(5,2),
    gdp_growth numeric(5,2),
    fiscal_deficit numeric(5,2),
    policy_rate_change numeric(5,2),
    macro_sentiment_score numeric(5,2),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE budget_and_macro_events; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.budget_and_macro_events IS 'MANUAL FILL - Macro events calendar';


--
-- Name: budget_and_macro_events_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS budget_and_macro_events_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: budget_and_macro_events_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.budget_and_macro_events_id_seq OWNED BY public.budget_and_macro_events.id;


--
-- Name: capital_and_fund_flow; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS capital_and_fund_flow (
    entry_id bigint NOT NULL,
    entry_time timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    user_id bigint,
    account_id bigint,
    transaction_type character varying(50),
    amount numeric(15,2),
    balance_after_transaction numeric(15,2),
    margin_used numeric(15,2),
    margin_available numeric(15,2),
    source character varying(100),
    remarks text
);


--
-- Name: TABLE capital_and_fund_flow; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.capital_and_fund_flow IS 'MANUAL/AUTO FILL - Fund flow';


--
-- Name: capital_and_fund_flow_entry_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS capital_and_fund_flow_entry_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: capital_and_fund_flow_entry_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.capital_and_fund_flow_entry_id_seq OWNED BY public.capital_and_fund_flow.entry_id;


--
-- Name: charges_breakdown_per_trade; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS charges_breakdown_per_trade (
    charge_id bigint NOT NULL,
    trade_id bigint,
    user_id bigint,
    brokerage_charge numeric(10,2),
    exchange_txn_charge numeric(10,2),
    sebi_charge numeric(10,2),
    gst_charge numeric(10,2),
    stamp_duty numeric(10,2),
    other_charge numeric(10,2),
    total_charge numeric(10,2),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE charges_breakdown_per_trade; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.charges_breakdown_per_trade IS 'AUTO-FILLED - Charge breakdown';


--
-- Name: charges_breakdown_per_trade_charge_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS charges_breakdown_per_trade_charge_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: charges_breakdown_per_trade_charge_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.charges_breakdown_per_trade_charge_id_seq OWNED BY public.charges_breakdown_per_trade.charge_id;


--
-- Name: confidence_score_tracking; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS confidence_score_tracking (
    tracking_id integer NOT NULL,
    trade_date date NOT NULL,
    time_of_day character varying(20),
    market_condition character varying(50),
    model_used character varying(50),
    strategy_used character varying(100),
    predicted_confidence numeric(5,4),
    actual_success boolean,
    confidence_accuracy numeric(5,4),
    over_confident boolean,
    under_confident boolean,
    well_calibrated boolean,
    confidence_adjustment_factor numeric(10,4),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE confidence_score_tracking; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.confidence_score_tracking IS 'Track if confidence scores are accurate';


--
-- Name: confidence_score_tracking_tracking_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS confidence_score_tracking_tracking_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: confidence_score_tracking_tracking_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.confidence_score_tracking_tracking_id_seq OWNED BY public.confidence_score_tracking.tracking_id;


--
-- Name: crude_gold_3min; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS crude_gold_3min (
    id bigint NOT NULL,
    ts timestamp without time zone NOT NULL,
    instrument character varying(20) NOT NULL,
    price numeric(10,2),
    change_pct numeric(6,2),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE crude_gold_3min; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.crude_gold_3min IS 'AUTO-FILLED - Commodity prices';


--
-- Name: crude_gold_3min_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS crude_gold_3min_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: crude_gold_3min_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.crude_gold_3min_id_seq OWNED BY public.crude_gold_3min.id;


--
-- Name: currency_data_3min; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS currency_data_3min (
    id bigint NOT NULL,
    ts timestamp without time zone NOT NULL,
    pair character varying(10) NOT NULL,
    rate numeric(10,4),
    change_pct numeric(6,2),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE currency_data_3min; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.currency_data_3min IS 'AUTO-FILLED - Currency data';


--
-- Name: currency_data_3min_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS currency_data_3min_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: currency_data_3min_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.currency_data_3min_id_seq OWNED BY public.currency_data_3min.id;


--
-- Name: drawdown_tracking; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS drawdown_tracking (
    id bigint NOT NULL,
    user_id bigint,
    ts timestamp without time zone NOT NULL,
    equity numeric(15,2),
    peak_equity numeric(15,2),
    drawdown_pct numeric(5,2),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE drawdown_tracking; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.drawdown_tracking IS 'AUTO-FILLED - Drawdown tracking';


--
-- Name: drawdown_tracking_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS drawdown_tracking_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: drawdown_tracking_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.drawdown_tracking_id_seq OWNED BY public.drawdown_tracking.id;


--
-- Name: execution_playbooks; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS execution_playbooks (
    id bigint NOT NULL,
    scenario character varying(200),
    action_plan text,
    expected_outcome text,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE execution_playbooks; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.execution_playbooks IS 'MANUAL FILL - Execution playbooks';


--
-- Name: execution_playbooks_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS execution_playbooks_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: execution_playbooks_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.execution_playbooks_id_seq OWNED BY public.execution_playbooks.id;


--
-- Name: feature_drift_monitor; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS feature_drift_monitor (
    id bigint NOT NULL,
    candle_time timestamp without time zone NOT NULL,
    feature_name character varying(100),
    current_value numeric(15,6),
    historical_mean numeric(15,6),
    historical_std numeric(15,6),
    drift_zscore numeric(10,4),
    drift_flag boolean DEFAULT false,
    retrain_trigger boolean DEFAULT false,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE feature_drift_monitor; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.feature_drift_monitor IS 'AUTO-FILLED - Feature drift monitoring';


--
-- Name: feature_drift_monitor_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS feature_drift_monitor_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: feature_drift_monitor_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.feature_drift_monitor_id_seq OWNED BY public.feature_drift_monitor.id;


--
-- Name: feature_importance_log; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS feature_importance_log (
    id bigint NOT NULL,
    model_version character varying(50),
    feature_name character varying(100),
    importance numeric(10,6),
    calculated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE feature_importance_log; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.feature_importance_log IS 'AUTO-FILLED - Feature importance';


--
-- Name: feature_importance_log_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS feature_importance_log_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: feature_importance_log_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.feature_importance_log_id_seq OWNED BY public.feature_importance_log.id;


--
-- Name: fii_dii_data_daily; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS fii_dii_data_daily (
    id bigint NOT NULL,
    trade_date date NOT NULL,
    fii_buy numeric(15,2),
    fii_sell numeric(15,2),
    dii_buy numeric(15,2),
    dii_sell numeric(15,2),
    net_flow numeric(15,2),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE fii_dii_data_daily; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.fii_dii_data_daily IS 'AUTO-FILLED - Daily FII/DII data';


--
-- Name: fii_dii_data_daily_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS fii_dii_data_daily_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: fii_dii_data_daily_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.fii_dii_data_daily_id_seq OWNED BY public.fii_dii_data_daily.id;


--
-- Name: fii_dii_intraday; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS fii_dii_intraday (
    id bigint NOT NULL,
    ts timestamp without time zone NOT NULL,
    fii_buy numeric(14,2),
    fii_sell numeric(14,2),
    dii_buy numeric(14,2),
    dii_sell numeric(14,2),
    net_flow numeric(14,2),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE fii_dii_intraday; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.fii_dii_intraday IS 'AUTO-FILLED - FII/DII intraday flow';


--
-- Name: fii_dii_intraday_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS fii_dii_intraday_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: fii_dii_intraday_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.fii_dii_intraday_id_seq OWNED BY public.fii_dii_intraday.id;


--
-- Name: gainer_loser_impact_on_nifty; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS gainer_loser_impact_on_nifty (
    id bigint NOT NULL,
    ts timestamp without time zone NOT NULL,
    symbol character varying(20) NOT NULL,
    weight_in_nifty numeric(6,3),
    impact_score numeric(8,4),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE gainer_loser_impact_on_nifty; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.gainer_loser_impact_on_nifty IS 'AUTO-FILLED - Gainer/loser impact';


--
-- Name: gainer_loser_impact_on_nifty_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS gainer_loser_impact_on_nifty_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: gainer_loser_impact_on_nifty_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.gainer_loser_impact_on_nifty_id_seq OWNED BY public.gainer_loser_impact_on_nifty.id;


--
-- Name: global_indices_3min; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS global_indices_3min (
    id bigint NOT NULL,
    ts timestamp without time zone NOT NULL,
    index_name character varying(50) NOT NULL,
    ltp numeric(10,2),
    change_pct numeric(6,2),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE global_indices_3min; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.global_indices_3min IS 'AUTO-FILLED - Global indices';


--
-- Name: global_indices_3min_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS global_indices_3min_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: global_indices_3min_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.global_indices_3min_id_seq OWNED BY public.global_indices_3min.id;


--
-- Name: global_market_3m; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS global_market_3m (
    id bigint NOT NULL,
    candle_time timestamp without time zone NOT NULL,
    dow_open numeric(10,2),
    dow_high numeric(10,2),
    dow_low numeric(10,2),
    dow_close numeric(10,2),
    nasdaq_close numeric(10,2),
    sp500_close numeric(10,2),
    nikkei_close numeric(10,2),
    hang_seng_close numeric(10,2),
    ftse_close numeric(10,2),
    dow_return numeric(10,4),
    nasdaq_return numeric(10,4),
    sp500_return numeric(10,4),
    nikkei_return numeric(10,4),
    hang_seng_return numeric(10,4),
    global_sentiment_score numeric(5,2),
    risk_on_off character varying(10),
    usd_inr numeric(10,4),
    crude_oil_price numeric(10,2),
    gold_price numeric(10,2),
    us_bond_10y_yield numeric(5,4),
    dollar_index_dxy numeric(10,4),
    global_volatility_index numeric(10,2),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE global_market_3m; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.global_market_3m IS 'AUTO-FILLED - Global market 3min data';


--
-- Name: global_market_3m_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS global_market_3m_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: global_market_3m_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.global_market_3m_id_seq OWNED BY public.global_market_3m.id;


--
-- Name: global_market_events; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS global_market_events (
    event_id integer NOT NULL,
    event_date date NOT NULL,
    event_time time without time zone,
    event_type character varying(50),
    event_description text,
    us_market_change numeric(10,4),
    asia_market_sentiment character varying(20),
    sgx_nifty numeric(10,2),
    dollar_index numeric(10,4),
    crude_oil_price numeric(10,2),
    expected_impact_on_nifty character varying(20),
    expected_gap numeric(10,4),
    actual_gap_percentage numeric(10,4),
    actual_market_direction character varying(20),
    prediction_matched boolean,
    mismatch_reason text,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE global_market_events; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.global_market_events IS 'Track global events and their impact on predictions';


--
-- Name: global_market_events_event_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS global_market_events_event_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: global_market_events_event_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.global_market_events_event_id_seq OWNED BY public.global_market_events.event_id;


--
-- Name: instrument_master; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS instrument_master (
    instrument_id bigint NOT NULL,
    instrument_token bigint NOT NULL,
    exchange_token bigint,
    symbol character varying(50) NOT NULL,
    underlying character varying(50),
    instrument_type character varying(20),
    strike_price numeric(10,2),
    option_type character varying(2),
    expiry_date date,
    lot_size integer DEFAULT 1,
    tick_size numeric(10,4) DEFAULT 0.05,
    exchange character varying(20),
    segment character varying(20),
    tradingsymbol character varying(100),
    name character varying(200),
    last_price numeric(15,2),
    is_active boolean DEFAULT true,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE instrument_master; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.instrument_master IS 'AUTO-FILLED - Zerodha instruments master';


--
-- Name: instrument_master_instrument_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS instrument_master_instrument_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: instrument_master_instrument_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.instrument_master_instrument_id_seq OWNED BY public.instrument_master.instrument_id;


--
-- Name: liquidity_and_orderflow_3m; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS liquidity_and_orderflow_3m (
    id bigint NOT NULL,
    candle_time timestamp without time zone NOT NULL,
    bid_volume_total bigint,
    ask_volume_total bigint,
    order_imbalance_ratio numeric(10,4),
    aggressive_buy_volume bigint,
    aggressive_sell_volume bigint,
    passive_buy_volume bigint,
    passive_sell_volume bigint,
    liquidity_score numeric(5,2),
    spread_points numeric(10,2),
    depth_bid_qty bigint,
    depth_ask_qty bigint,
    orderflow_momentum numeric(10,4),
    volume_delta bigint,
    cumulative_volume_delta bigint,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE liquidity_and_orderflow_3m; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.liquidity_and_orderflow_3m IS 'AUTO-FILLED - Order flow data';


--
-- Name: liquidity_and_orderflow_3m_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS liquidity_and_orderflow_3m_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: liquidity_and_orderflow_3m_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.liquidity_and_orderflow_3m_id_seq OWNED BY public.liquidity_and_orderflow_3m.id;


--
-- Name: live_trade_predictions_execution; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS live_trade_predictions_execution (
    id bigint NOT NULL,
    prediction_time timestamp without time zone NOT NULL,
    candle_time timestamp without time zone,
    model_version character varying(50),
    signal_direction character varying(10),
    signal_confidence numeric(5,2),
    predicted_move_points numeric(10,2),
    predicted_move_percent numeric(5,2),
    recommended_strike numeric(10,2),
    recommended_option_type character varying(2),
    recommended_expiry date,
    entry_price_expected numeric(10,2),
    stop_loss_expected numeric(10,2),
    target_expected numeric(10,2),
    risk_reward_expected numeric(5,2),
    position_size_percent numeric(5,2),
    volatility_regime character varying(20),
    market_regime character varying(50),
    trend_strength_score numeric(5,2),
    liquidity_score numeric(5,2),
    order_imbalance_ratio numeric(10,4),
    vix_index numeric(10,2),
    pcr numeric(10,4),
    iv_skewness numeric(10,4),
    oi_momentum_ce numeric(10,4),
    oi_momentum_pe numeric(10,4),
    global_sentiment_score numeric(5,2),
    news_sentiment_score numeric(5,2),
    execution_decision character varying(20),
    execution_time timestamp without time zone,
    actual_entry_price numeric(10,2),
    slippage_points numeric(10,2),
    slippage_percent numeric(5,2),
    order_status character varying(20),
    order_id character varying(100),
    trade_id_linked bigint,
    execution_latency_ms integer,
    live_pnl_points numeric(10,2),
    live_pnl_percent numeric(5,2),
    max_favourable_excursion numeric(10,2),
    max_adverse_excursion numeric(10,2),
    exit_price numeric(10,2),
    exit_time timestamp without time zone,
    exit_reason character varying(50),
    trade_outcome character varying(20),
    model_confidence_at_exit numeric(5,2),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE live_trade_predictions_execution; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.live_trade_predictions_execution IS 'AUTO-FILLED - Live prediction to execution';


--
-- Name: live_trade_predictions_execution_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS live_trade_predictions_execution_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: live_trade_predictions_execution_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.live_trade_predictions_execution_id_seq OWNED BY public.live_trade_predictions_execution.id;


--
-- Name: margin_utilization_log; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS margin_utilization_log (
    id bigint NOT NULL,
    user_id bigint,
    ts timestamp without time zone NOT NULL,
    available_margin numeric(15,2),
    used_margin numeric(15,2),
    exposure numeric(15,2),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE margin_utilization_log; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.margin_utilization_log IS 'AUTO-FILLED - Margin utilization';


--
-- Name: margin_utilization_log_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS margin_utilization_log_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: margin_utilization_log_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.margin_utilization_log_id_seq OWNED BY public.margin_utilization_log.id;


--
-- Name: market_breadth_3min; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS market_breadth_3min (
    id bigint NOT NULL,
    ts timestamp without time zone NOT NULL,
    advancing integer,
    declining integer,
    unchanged integer,
    breadth_ratio numeric(8,4),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE market_breadth_3min; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.market_breadth_3min IS 'AUTO-FILLED - Market breadth metrics';


--
-- Name: market_breadth_3min_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS market_breadth_3min_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: market_breadth_3min_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.market_breadth_3min_id_seq OWNED BY public.market_breadth_3min.id;


--
-- Name: market_depth_3min; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS market_depth_3min (
    id bigint NOT NULL,
    symbol character varying(50) NOT NULL,
    ts timestamp without time zone NOT NULL,
    bid_price numeric(10,2),
    bid_qty bigint,
    ask_price numeric(10,2),
    ask_qty bigint,
    spread numeric(10,2),
    imbalance numeric(10,4),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE market_depth_3min; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.market_depth_3min IS 'AUTO-FILLED - Market depth data';


--
-- Name: market_depth_3min_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS market_depth_3min_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: market_depth_3min_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.market_depth_3min_id_seq OWNED BY public.market_depth_3min.id;


--
-- Name: market_internal_indicators_3m; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS market_internal_indicators_3m (
    id bigint NOT NULL,
    candle_time timestamp without time zone NOT NULL,
    advance_decline_ratio numeric(10,4),
    advance_stocks integer,
    decline_stocks integer,
    unchanged_stocks integer,
    market_breadth_score numeric(5,2),
    sector_strength_it numeric(5,2),
    sector_strength_bank numeric(5,2),
    sector_strength_fmcg numeric(5,2),
    sector_strength_auto numeric(5,2),
    sector_strength_metal numeric(5,2),
    sector_strength_pharma numeric(5,2),
    nifty_trend_strength numeric(5,2),
    nifty_momentum_score numeric(5,2),
    intraday_volatility numeric(10,4),
    realized_volatility_5 numeric(10,4),
    realized_volatility_15 numeric(10,4),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE market_internal_indicators_3m; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.market_internal_indicators_3m IS 'AUTO-FILLED - Market breadth data';


--
-- Name: market_internal_indicators_3m_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS market_internal_indicators_3m_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: market_internal_indicators_3m_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.market_internal_indicators_3m_id_seq OWNED BY public.market_internal_indicators_3m.id;


--
-- Name: market_regime_state; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS market_regime_state (
    id bigint NOT NULL,
    candle_time timestamp without time zone NOT NULL,
    regime_label character varying(50),
    trend_strength_score numeric(5,2),
    range_bound_score numeric(5,2),
    breakout_probability numeric(5,2),
    mean_reversion_probability numeric(5,2),
    regime_confidence numeric(5,2),
    regime_duration_bars integer,
    regime_change_intensity numeric(5,2),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE market_regime_state; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.market_regime_state IS 'AUTO-FILLED - Market regime classification';


--
-- Name: market_regime_state_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS market_regime_state_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: market_regime_state_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.market_regime_state_id_seq OWNED BY public.market_regime_state.id;


--
-- Name: master_trading_feature_table; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS master_trading_feature_table (
    id bigint NOT NULL,
    candle_time timestamp without time zone NOT NULL,
    open_price numeric(10,2),
    high_price numeric(10,2),
    low_price numeric(10,2),
    close_price numeric(10,2),
    volume bigint,
    vwap numeric(10,2),
    rsi_14 numeric(5,2),
    adx_14 numeric(5,2),
    atr_14 numeric(10,2),
    supertrend_value numeric(10,2),
    ema_5 numeric(10,2),
    ema_20 numeric(10,2),
    ema_50 numeric(10,2),
    ma_8 numeric(10,2),
    ma_21 numeric(10,2),
    day_open numeric(10,2),
    day_high numeric(10,2),
    day_low numeric(10,2),
    day_close numeric(10,2),
    close_return numeric(10,4),
    candle_body numeric(10,2),
    candle_wick numeric(10,2),
    lag_close_1 numeric(10,2),
    lag_close_2 numeric(10,2),
    lag_close_3 numeric(10,2),
    rolling_vol_5 numeric(10,4),
    rolling_vol_10 numeric(10,4),
    rolling_vol_20 numeric(10,4),
    rolling_corr_price_volume numeric(10,4),
    rolling_corr_price_oi numeric(10,4),
    price_range numeric(10,2),
    atr_percent numeric(10,4),
    oi_ce bigint,
    oi_pe bigint,
    oi_change_ce bigint,
    oi_change_pe bigint,
    oi_percent_change_ce numeric(10,4),
    oi_percent_change_pe numeric(10,4),
    oi_momentum_ce numeric(10,4),
    oi_momentum_pe numeric(10,4),
    oi_skewness numeric(10,4),
    total_oi bigint,
    pcr numeric(10,4),
    change_in_pcr numeric(10,4),
    max_oi_strike_ce numeric(10,2),
    max_oi_strike_pe numeric(10,2),
    iv_ce numeric(10,4),
    iv_pe numeric(10,4),
    iv_change_ce numeric(10,4),
    iv_change_pe numeric(10,4),
    iv_skewness numeric(10,4),
    delta_ce numeric(10,6),
    delta_pe numeric(10,6),
    gamma_ce numeric(10,6),
    gamma_pe numeric(10,6),
    theta_ce numeric(10,6),
    theta_pe numeric(10,6),
    vega_ce numeric(10,6),
    vega_pe numeric(10,6),
    strike_price numeric(10,2),
    ltp_ce numeric(10,2),
    ltp_pe numeric(10,2),
    volume_ce bigint,
    volume_pe bigint,
    vwap_ce numeric(10,2),
    vwap_pe numeric(10,2),
    buy_volume bigint,
    sell_volume bigint,
    order_imbalance_ratio numeric(10,4),
    aggressive_buy_volume bigint,
    aggressive_sell_volume bigint,
    cumulative_volume_delta bigint,
    liquidity_score numeric(5,2),
    spread_points numeric(10,2),
    bid_volume_total bigint,
    ask_volume_total bigint,
    advance_decline_ratio numeric(10,4),
    market_breadth_score numeric(5,2),
    nifty_trend_strength numeric(5,2),
    intraday_volatility numeric(10,4),
    realized_volatility_5 numeric(10,4),
    realized_volatility_15 numeric(10,4),
    volatility_percentile numeric(5,2),
    volatility_regime character varying(20),
    regime_change_flag boolean DEFAULT false,
    trend_strength_score numeric(5,2),
    range_bound_score numeric(5,2),
    breakout_probability numeric(5,2),
    mean_reversion_probability numeric(5,2),
    regime_confidence numeric(5,2),
    dow_return numeric(10,4),
    nasdaq_return numeric(10,4),
    sp500_return numeric(10,4),
    nikkei_return numeric(10,4),
    hang_seng_return numeric(10,4),
    usd_inr numeric(10,4),
    crude_oil_price numeric(10,2),
    gold_price numeric(10,2),
    us_bond_10y_yield numeric(5,4),
    dollar_index_dxy numeric(10,4),
    global_sentiment_score numeric(5,2),
    sgx_return numeric(10,4),
    gap_up_down_percent numeric(5,2),
    predicted_open_price numeric(10,2),
    predicted_trend character varying(20),
    news_sentiment_score numeric(5,2),
    volatility_impact_score numeric(5,2),
    macro_event_impact numeric(5,2),
    unexpected_news_impact numeric(5,2),
    days_to_expiry integer,
    is_expiry boolean DEFAULT false,
    time_block character varying(20),
    minutes_since_open integer,
    day_of_week integer,
    vix_index numeric(10,2),
    volatility_zscore numeric(10,4),
    atr_percentile numeric(5,2),
    vix_percentile numeric(5,2),
    feature_drift_score numeric(5,2),
    drift_flag boolean DEFAULT false,
    capital_available numeric(15,2),
    risk_per_trade_percent numeric(5,2),
    volatility_adjustment_factor numeric(5,2),
    liquidity_adjustment_factor numeric(5,2),
    confidence_adjustment_factor numeric(5,2),
    final_position_size_percent numeric(5,2),
    margin_required numeric(15,2),
    leverage_used numeric(5,2),
    net_delta numeric(15,6),
    net_gamma numeric(15,6),
    net_theta numeric(15,6),
    net_vega numeric(15,6),
    margin_used numeric(15,2),
    margin_available numeric(15,2),
    portfolio_heat_percent numeric(5,2),
    signal_direction character varying(10),
    signal_confidence numeric(5,2),
    predicted_move_points numeric(10,2),
    predicted_move_percent numeric(5,2),
    recommended_strike numeric(10,2),
    recommended_option_type character varying(2),
    recommended_expiry date,
    entry_price_expected numeric(10,2),
    stop_loss_expected numeric(10,2),
    target_expected numeric(10,2),
    trailing_sl_points numeric(10,2),
    model_prediction character varying(20),
    model_probability numeric(5,2),
    execution_latency_ms integer,
    slippage_points numeric(10,2),
    slippage_percent numeric(5,2),
    execution_quality_score numeric(5,2),
    trade_outcome character varying(20),
    pnl_points numeric(10,2),
    pnl_percent numeric(5,2),
    max_favourable_excursion numeric(10,2),
    max_adverse_excursion numeric(10,2),
    prediction_correct boolean,
    error_type character varying(50),
    regime_change_flag_exit boolean,
    retrain_trigger boolean DEFAULT false,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    sma_8 numeric(10,2),
    sma_21 numeric(10,2),
    sma_8_21_crossover character varying(10),
    price_vs_sma_8 numeric(10,4),
    price_vs_sma_21 numeric(10,4),
    pivot_point numeric(10,2),
    resistance_1 numeric(10,2),
    resistance_2 numeric(10,2),
    resistance_3 numeric(10,2),
    support_1 numeric(10,2),
    support_2 numeric(10,2),
    support_3 numeric(10,2),
    price_position_vs_pivot character varying(20),
    nearest_pivot_level numeric(10,2),
    distance_to_nearest_pivot_percent numeric(5,2),
    fib_0 numeric(10,2),
    fib_236 numeric(10,2),
    fib_382 numeric(10,2),
    fib_50 numeric(10,2),
    fib_618 numeric(10,2),
    fib_786 numeric(10,2),
    fib_100 numeric(10,2),
    price_near_fib_level boolean,
    nearest_fib_level numeric(10,2),
    previous_day_close numeric(10,2),
    gap_percentage numeric(10,4),
    gap_type character varying(20),
    gap_size character varying(20),
    gap_filled boolean,
    gap_fill_percentage numeric(5,2),
    is_opening_range_breakout boolean,
    opening_range_high numeric(10,2),
    opening_range_low numeric(10,2),
    support_zone_1_high numeric(10,2),
    support_zone_1_low numeric(10,2),
    support_zone_2_high numeric(10,2),
    support_zone_2_low numeric(10,2),
    support_zone_3_high numeric(10,2),
    support_zone_3_low numeric(10,2),
    resistance_zone_1_high numeric(10,2),
    resistance_zone_1_low numeric(10,2),
    resistance_zone_2_high numeric(10,2),
    resistance_zone_2_low numeric(10,2),
    resistance_zone_3_high numeric(10,2),
    resistance_zone_3_low numeric(10,2),
    in_support_zone boolean,
    in_resistance_zone boolean,
    zone_strength_score numeric(5,2),
    value_area_high numeric(10,2),
    value_area_low numeric(10,2),
    point_of_control numeric(10,2),
    volume_profile_position character varying(20),
    high_volume_node numeric(10,2),
    low_volume_node numeric(10,2),
    us_market_close_change numeric(10,4),
    asia_market_sentiment character varying(20),
    sgx_nifty_vs_nifty_diff numeric(10,2),
    dollar_index_change numeric(10,4),
    crude_oil_change numeric(10,4),
    global_risk_sentiment character varying(20),
    expected_market_direction character varying(20),
    fii_cash_flow_today numeric(15,2),
    dii_cash_flow_today numeric(15,2),
    fii_futures_oi_change integer,
    fii_dii_net_activity numeric(15,2),
    institutional_sentiment character varying(20),
    fii_dii_divergence boolean,
    first_15min_range numeric(10,2),
    first_15min_direction character varying(10),
    morning_star_pattern boolean,
    evening_star_pattern boolean,
    doji_candle boolean,
    hammer_candle boolean,
    shooting_star_candle boolean,
    engulfing_pattern character varying(20),
    price_momentum_5min numeric(10,4),
    price_momentum_15min numeric(10,4),
    rsi_divergence character varying(20),
    macd_crossover character varying(20),
    momentum_strength_score numeric(5,2),
    bid_quantity integer,
    ask_quantity integer,
    bid_ask_ratio numeric(10,4),
    market_depth_score numeric(5,2),
    large_order_detected boolean,
    large_order_direction character varying(10),
    atm_iv_skew numeric(10,6),
    iv_rank numeric(5,2),
    max_pain_magnet_effect numeric(5,2),
    oi_buildup_pattern character varying(50),
    option_chain_bullish_score numeric(5,2),
    option_chain_bearish_score numeric(5,2),
    minutes_since_market_open integer,
    minutes_to_market_close integer,
    is_first_hour boolean,
    is_last_hour boolean,
    is_lunch_time boolean,
    typical_volatility_for_time numeric(10,6),
    volume_vs_typical_for_time numeric(10,4),
    tick_direction character varying(10),
    consecutive_upticks integer,
    consecutive_downticks integer,
    price_efficiency_ratio numeric(10,6),
    trade_intensity integer,
    average_trade_size numeric(15,2),
    signal_strength_composite numeric(5,2),
    trend_alignment_score numeric(5,2),
    risk_reward_ratio numeric(10,4),
    probability_of_success numeric(5,4),
    recommended_position_size integer,
    trade_quality_score numeric(5,2),
    days_to_next_corporate_event integer,
    upcoming_event_type character varying(50),
    event_impact_score numeric(5,2),
    is_results_week boolean DEFAULT false,
    is_dividend_week boolean DEFAULT false,
    max_pain_strike numeric(10,2),
    max_pain_distance_percent numeric(5,2),
    max_call_oi_strike numeric(10,2),
    max_put_oi_strike numeric(10,2),
    call_put_oi_ratio_atm numeric(10,4),
    pcr_oi_change_rate numeric(10,4),
    oi_concentration_call numeric(10,2),
    oi_concentration_put numeric(10,2),
    fii_index_futures_oi bigint,
    fii_index_futures_oi_change bigint,
    dii_cash_flow numeric(15,2),
    institutional_buying_pressure numeric(5,2),
    delivery_percentage numeric(5,2),
    institutional_activity_score numeric(5,2),
    bid_ask_spread_percent numeric(10,6),
    order_book_imbalance numeric(10,4),
    large_trade_count integer,
    large_trade_volume bigint,
    smart_money_indicator numeric(5,2),
    iv_percentile_rank numeric(5,2),
    iv_hv_ratio numeric(10,4),
    atm_iv_change numeric(10,4),
    vix_term_structure_slope numeric(10,4),
    realized_volatility_10d numeric(10,6),
    volatility_risk_premium numeric(10,4),
    nearest_support_level numeric(10,2),
    nearest_resistance_level numeric(10,2),
    distance_to_support_percent numeric(5,2),
    distance_to_resistance_percent numeric(5,2),
    support_strength_score numeric(5,2),
    resistance_strength_score numeric(5,2),
    volume_weighted_average_price numeric(10,2),
    days_to_expiry_normalized numeric(5,4),
    theta_decay_acceleration numeric(10,4),
    time_value_ratio numeric(10,4),
    gamma_risk_score numeric(5,2),
    nifty_banknifty_correlation numeric(10,6),
    sector_correlation_avg numeric(10,6),
    global_market_correlation numeric(10,6),
    correlation_regime character varying(20),
    put_call_volume_ratio numeric(10,4),
    advance_decline_momentum numeric(10,4),
    market_sentiment_composite numeric(5,2),
    fear_greed_index numeric(5,2),
    contrarian_indicator numeric(5,2),
    liquidity_quality_score numeric(5,2),
    execution_confidence_score numeric(5,2),
    slippage_expectation numeric(10,4),
    optimal_trade_size integer,
    regime_transition_probability numeric(5,4),
    volatility_regime_transition boolean DEFAULT false,
    trend_exhaustion_score numeric(5,2),
    reversal_probability numeric(5,4)
);


--
-- Name: TABLE master_trading_feature_table; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.master_trading_feature_table IS 'MAIN TABLE - Complete feature store for ML';


--
-- Name: COLUMN master_trading_feature_table.days_to_next_corporate_event; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.master_trading_feature_table.days_to_next_corporate_event IS 'Days until next corporate event (results/dividend/AGM)';


--
-- Name: COLUMN master_trading_feature_table.max_pain_strike; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.master_trading_feature_table.max_pain_strike IS 'Strike price where option writers have minimum loss';


--
-- Name: COLUMN master_trading_feature_table.institutional_buying_pressure; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.master_trading_feature_table.institutional_buying_pressure IS 'FII+DII buying pressure indicator (0-100)';


--
-- Name: COLUMN master_trading_feature_table.smart_money_indicator; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.master_trading_feature_table.smart_money_indicator IS 'Smart money flow indicator based on large trades';


--
-- Name: master_trading_feature_table_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS master_trading_feature_table_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: master_trading_feature_table_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.master_trading_feature_table_id_seq OWNED BY public.master_trading_feature_table.id;


--
-- Name: model_predictions_log; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS model_predictions_log (
    id bigint NOT NULL,
    ts timestamp without time zone NOT NULL,
    symbol character varying(50),
    predicted_direction character varying(10),
    probability numeric(5,2),
    model_version character varying(50),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE model_predictions_log; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.model_predictions_log IS 'AUTO-FILLED - Model predictions';


--
-- Name: model_predictions_log_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS model_predictions_log_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: model_predictions_log_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.model_predictions_log_id_seq OWNED BY public.model_predictions_log.id;


--
-- Name: model_training_datasets; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS model_training_datasets (
    id bigint NOT NULL,
    dataset_name character varying(100) NOT NULL,
    start_date date,
    end_date date,
    rows_count bigint,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE model_training_datasets; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.model_training_datasets IS 'MANUAL FILL - Training datasets';


--
-- Name: model_training_datasets_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS model_training_datasets_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: model_training_datasets_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.model_training_datasets_id_seq OWNED BY public.model_training_datasets.id;


--
-- Name: model_versioning_log; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS model_versioning_log (
    version_id bigint NOT NULL,
    version_name character varying(100) NOT NULL,
    training_start_date date,
    training_end_date date,
    dataset_version character varying(50),
    feature_set_hash character varying(64),
    model_parameters_json jsonb,
    deployed_time timestamp without time zone,
    retired_time timestamp without time zone,
    performance_score numeric(5,2),
    is_active boolean DEFAULT true,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE model_versioning_log; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.model_versioning_log IS 'AUTO-FILLED - ML model version tracking';


--
-- Name: model_versioning_log_version_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS model_versioning_log_version_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: model_versioning_log_version_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.model_versioning_log_version_id_seq OWNED BY public.model_versioning_log.version_id;


--
-- Name: news_and_events; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS news_and_events (
    id bigint NOT NULL,
    event_time timestamp without time zone NOT NULL,
    event_date date NOT NULL,
    event_type character varying(50),
    event_title character varying(500),
    event_description text,
    impact_level character varying(20),
    related_symbol character varying(50),
    sector character varying(50),
    sentiment_score numeric(5,2),
    surprise_factor numeric(5,2),
    volatility_impact_score numeric(5,2),
    expected_duration_minutes integer,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE news_and_events; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.news_and_events IS 'AUTO-FILLED - News and events';


--
-- Name: news_and_events_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS news_and_events_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: news_and_events_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.news_and_events_id_seq OWNED BY public.news_and_events.id;


--
-- Name: news_sentiment_feed; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS news_sentiment_feed (
    id bigint NOT NULL,
    ts timestamp without time zone NOT NULL,
    headline text,
    sentiment_score numeric(5,2),
    impact_level character varying(20),
    source character varying(100),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE news_sentiment_feed; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.news_sentiment_feed IS 'AUTO-FILLED - News sentiment';


--
-- Name: news_sentiment_feed_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS news_sentiment_feed_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: news_sentiment_feed_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.news_sentiment_feed_id_seq OWNED BY public.news_sentiment_feed.id;


--
-- Name: nifty_3m_candle; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS nifty_3m_candle (
    id bigint NOT NULL,
    candle_time timestamp without time zone NOT NULL,
    open_price numeric(10,2) NOT NULL,
    high_price numeric(10,2) NOT NULL,
    low_price numeric(10,2) NOT NULL,
    close_price numeric(10,2) NOT NULL,
    volume bigint DEFAULT 0,
    ma_21 numeric(10,2),
    ma_8 numeric(10,2),
    day_open numeric(10,2),
    day_low numeric(10,2),
    day_high numeric(10,2),
    day_close numeric(10,2),
    oi_ce bigint,
    oi_pe bigint,
    oi_change_ce bigint,
    oi_change_pe bigint,
    oi_percent_change_ce numeric(10,4),
    oi_percent_change_pe numeric(10,4),
    iv_ce numeric(10,4),
    iv_pe numeric(10,4),
    iv_change_ce numeric(10,4),
    iv_change_pe numeric(10,4),
    strike_price numeric(10,2),
    ltp_ce numeric(10,2),
    ltp_pe numeric(10,2),
    vwap numeric(10,2),
    rsi_14 numeric(5,2),
    adx_14 numeric(5,2),
    atr_14 numeric(10,2),
    supertrend_value numeric(10,2),
    ema_5 numeric(10,2),
    ema_20 numeric(10,2),
    ema_50 numeric(10,2),
    delta_ce numeric(10,6),
    delta_pe numeric(10,6),
    theta_ce numeric(10,6),
    theta_pe numeric(10,6),
    gamma_ce numeric(10,6),
    gamma_pe numeric(10,6),
    vega_ce numeric(10,6),
    vega_pe numeric(10,6),
    total_oi bigint,
    pcr numeric(10,4),
    change_in_pcr numeric(10,4),
    max_oi_strike_ce numeric(10,2),
    max_oi_strike_pe numeric(10,2),
    iv_skewness numeric(10,4),
    oi_momentum_ce numeric(10,4),
    oi_momentum_pe numeric(10,4),
    oi_skewness numeric(10,4),
    day_of_week integer,
    minutes_since_open integer,
    is_expiry boolean DEFAULT false,
    pre_open_gap numeric(10,2),
    time_block character varying(20),
    vix_index numeric(10,2),
    rolling_corr_price_oi numeric(10,4),
    std_oi_5 numeric(15,2),
    lag_close_1 numeric(10,2),
    lag_close_2 numeric(10,2),
    lag_close_3 numeric(10,2),
    buy_volume bigint,
    sell_volume bigint,
    close_return numeric(10,4),
    candle_body numeric(10,2),
    candle_wick numeric(10,2),
    rolling_vol_5 numeric(10,4),
    rolling_corr_price_volume numeric(10,4),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE nifty_3m_candle; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.nifty_3m_candle IS 'AUTO-FILLED - 3min Nifty candle with indicators';


--
-- Name: nifty_3m_candle_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS nifty_3m_candle_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: nifty_3m_candle_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.nifty_3m_candle_id_seq OWNED BY public.nifty_3m_candle.id;


--
-- Name: nifty_3m_options; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS nifty_3m_options (
    id bigint NOT NULL,
    candle_time timestamp without time zone NOT NULL,
    spot_open numeric(10,2),
    spot_high numeric(10,2),
    spot_low numeric(10,2),
    spot_close numeric(10,2),
    spot_volume bigint,
    spot_vwap numeric(10,2),
    spot_ma_8 numeric(10,2),
    spot_ma_21 numeric(10,2),
    spot_ema_5 numeric(10,2),
    spot_ema_20 numeric(10,2),
    spot_ema_50 numeric(10,2),
    spot_rsi_14 numeric(5,2),
    spot_adx_14 numeric(5,2),
    spot_atr_14 numeric(10,2),
    spot_supertrend_value numeric(10,2),
    spot_pre_open_gap numeric(10,2),
    spot_close_return numeric(10,4),
    spot_candle_body numeric(10,2),
    spot_candle_wick numeric(10,2),
    spot numeric(10,2),
    spot_ce numeric(10,2),
    spot_pe numeric(10,2),
    spot_minus1 numeric(10,2),
    spot_minus1_ce numeric(10,2),
    spot_minus1_pe numeric(10,2),
    spot_plus1 numeric(10,2),
    spot_plus1_ce numeric(10,2),
    spot_plus1_pe numeric(10,2),
    oi_ce bigint,
    oi_pe bigint,
    total_oi bigint,
    pcr numeric(10,4),
    delta_ce numeric(10,6),
    delta_pe numeric(10,6),
    gamma_ce numeric(10,6),
    gamma_pe numeric(10,6),
    theta_ce numeric(10,6),
    theta_pe numeric(10,6),
    vega_ce numeric(10,6),
    vega_pe numeric(10,6),
    iv_ce numeric(10,4),
    iv_pe numeric(10,4),
    iv_change_ce numeric(10,4),
    iv_change_pe numeric(10,4),
    oi_change_ce bigint,
    oi_change_pe bigint,
    oi_percent_change_ce numeric(10,4),
    oi_percent_change_pe numeric(10,4),
    oi_skewness numeric(10,4),
    oi_momentum_ce numeric(10,4),
    oi_momentum_pe numeric(10,4),
    iv_skewness numeric(10,4),
    lag_close_1 numeric(10,2),
    lag_close_2 numeric(10,2),
    lag_close_3 numeric(10,2),
    day_of_week integer,
    minutes_since_open integer,
    is_expiry boolean DEFAULT false,
    time_block character varying(20),
    vix_index numeric(10,2),
    rolling_corr_price_oi numeric(10,4),
    strike_price numeric(10,2),
    ltp_ce numeric(10,2),
    ltp_pe numeric(10,2),
    volume_ce bigint,
    volume_pe bigint,
    vwap_ce numeric(10,2),
    vwap_pe numeric(10,2),
    max_oi_strike_ce numeric(10,2),
    max_oi_strike_pe numeric(10,2),
    change_in_pcr numeric(10,4),
    days_to_expiry integer,
    expiry_date date,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE nifty_3m_options; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.nifty_3m_options IS 'AUTO-FILLED - 3min options data with Greeks';


--
-- Name: nifty_3m_options_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS nifty_3m_options_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: nifty_3m_options_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.nifty_3m_options_id_seq OWNED BY public.nifty_3m_options.id;


--
-- Name: nifty_constituent_impact_3min; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS nifty_constituent_impact_3min (
    id bigint NOT NULL,
    ts timestamp without time zone NOT NULL,
    symbol character varying(20) NOT NULL,
    ltp numeric(10,2),
    change_pct numeric(6,2),
    weight_in_nifty numeric(6,3),
    contribution_points numeric(8,3),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE nifty_constituent_impact_3min; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.nifty_constituent_impact_3min IS 'AUTO-FILLED - Nifty constituent impact';


--
-- Name: nifty_constituent_impact_3min_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS nifty_constituent_impact_3min_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: nifty_constituent_impact_3min_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.nifty_constituent_impact_3min_id_seq OWNED BY public.nifty_constituent_impact_3min.id;


--
-- Name: nifty_corporate_events; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS nifty_corporate_events (
    event_id integer NOT NULL,
    event_date date NOT NULL,
    symbol character varying(20) NOT NULL,
    event_type character varying(50) NOT NULL,
    description text,
    ex_date date,
    record_date date,
    dividend_amount numeric(10,2),
    split_ratio character varying(20),
    bonus_ratio character varying(20),
    source character varying(50) DEFAULT 'NSE'::character varying,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE nifty_corporate_events; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.nifty_corporate_events IS 'Stores corporate events for Nifty constituent companies';


--
-- Name: COLUMN nifty_corporate_events.event_type; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.nifty_corporate_events.event_type IS 'Type: RESULTS, DIVIDEND, SPLIT, BONUS, RIGHTS, AGM';


--
-- Name: COLUMN nifty_corporate_events.source; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.nifty_corporate_events.source IS 'Data source: NSE, BSE, COMPANY';


--
-- Name: nifty_corporate_events_event_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS nifty_corporate_events_event_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: nifty_corporate_events_event_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.nifty_corporate_events_event_id_seq OWNED BY public.nifty_corporate_events.event_id;


--
-- Name: nifty_daywise_data; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS nifty_daywise_data (
    id bigint NOT NULL,
    candle_date date NOT NULL,
    open_price numeric(10,2) NOT NULL,
    high_price numeric(10,2) NOT NULL,
    low_price numeric(10,2) NOT NULL,
    close_price numeric(10,2) NOT NULL,
    volume bigint,
    vwap numeric(10,2),
    ma_8 numeric(10,2),
    ma_21 numeric(10,2),
    ema_5 numeric(10,2),
    ema_20 numeric(10,2),
    ema_50 numeric(10,2),
    rsi_14 numeric(5,2),
    adx_14 numeric(5,2),
    atr_14 numeric(10,2),
    supertrend_value numeric(10,2),
    daily_return numeric(10,4),
    candle_body numeric(10,2),
    candle_wick numeric(10,2),
    pre_open_gap numeric(10,2),
    close_gap numeric(10,2),
    lag_close_1 numeric(10,2),
    lag_close_2 numeric(10,2),
    lag_close_3 numeric(10,2),
    day_of_week integer,
    vix_index numeric(10,2),
    rolling_vol_5 numeric(10,4),
    rolling_vol_10 numeric(10,4),
    rolling_vol_20 numeric(10,4),
    price_range numeric(10,2),
    atr_percent numeric(10,4),
    volume_ma_5 bigint,
    volume_ma_20 bigint,
    rolling_corr_price_volume numeric(10,4),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE nifty_daywise_data; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.nifty_daywise_data IS 'AUTO-FILLED - Daily Nifty OHLC data';


--
-- Name: nifty_daywise_data_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS nifty_daywise_data_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: nifty_daywise_data_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.nifty_daywise_data_id_seq OWNED BY public.nifty_daywise_data.id;


--
-- Name: nifty_direction_signal; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS nifty_direction_signal (
    id bigint NOT NULL,
    ts timestamp without time zone NOT NULL,
    breadth_signal character varying(10),
    gainer_loser_signal character varying(10),
    sector_signal character varying(10),
    fii_flow_signal character varying(10),
    final_bias character varying(10),
    confidence numeric(5,2),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE nifty_direction_signal; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.nifty_direction_signal IS 'AUTO-FILLED - Nifty direction signal';


--
-- Name: nifty_direction_signal_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS nifty_direction_signal_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: nifty_direction_signal_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.nifty_direction_signal_id_seq OWNED BY public.nifty_direction_signal.id;


--
-- Name: nifty_futures_data_3min; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS nifty_futures_data_3min (
    id bigint NOT NULL,
    ts timestamp without time zone NOT NULL,
    open numeric(10,2),
    high numeric(10,2),
    low numeric(10,2),
    close numeric(10,2),
    volume bigint,
    oi bigint,
    oi_change bigint,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE nifty_futures_data_3min; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.nifty_futures_data_3min IS 'AUTO-FILLED - Nifty futures data';


--
-- Name: nifty_futures_data_3min_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS nifty_futures_data_3min_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: nifty_futures_data_3min_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.nifty_futures_data_3min_id_seq OWNED BY public.nifty_futures_data_3min.id;


--
-- Name: nifty_market_breadth_3min; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS nifty_market_breadth_3min (
    id bigint NOT NULL,
    ts timestamp without time zone NOT NULL,
    advancing integer,
    declining integer,
    unchanged integer,
    breadth_ratio numeric(10,4),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE nifty_market_breadth_3min; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.nifty_market_breadth_3min IS 'AUTO-FILLED - Nifty market breadth';


--
-- Name: nifty_market_breadth_3min_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS nifty_market_breadth_3min_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: nifty_market_breadth_3min_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.nifty_market_breadth_3min_id_seq OWNED BY public.nifty_market_breadth_3min.id;


--
-- Name: nifty_metrics_daily; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS nifty_metrics_daily (
    id integer NOT NULL,
    date date NOT NULL,
    open_price numeric(10,2),
    close_price numeric(10,2),
    high_price numeric(10,2),
    low_price numeric(10,2),
    volatility_pct numeric(5,2),
    direction character varying(10),
    predictions_made integer DEFAULT 0,
    predictions_accurate integer DEFAULT 0,
    accuracy_rate_pct numeric(5,2),
    model_adjustment_needed boolean DEFAULT false,
    notes text,
    created_at timestamp without time zone DEFAULT now(),
    updated_at timestamp without time zone DEFAULT now()
);


--
-- Name: nifty_metrics_daily_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS nifty_metrics_daily_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: nifty_metrics_daily_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.nifty_metrics_daily_id_seq OWNED BY public.nifty_metrics_daily.id;


--
-- Name: nifty_sr_actuals; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS nifty_sr_actuals (
    id integer NOT NULL,
    date date NOT NULL,
    open numeric(10,2) NOT NULL,
    high numeric(10,2) NOT NULL,
    low numeric(10,2) NOT NULL,
    close numeric(10,2) NOT NULL,
    volume bigint,
    daily_range numeric(10,2) GENERATED ALWAYS AS ((high - low)) STORED,
    daily_change numeric(10,2) GENERATED ALWAYS AS ((close - open)) STORED,
    daily_change_pct numeric(5,2) GENERATED ALWAYS AS ((((close - open) / open) * (100)::numeric)) STORED,
    data_source character varying(50) DEFAULT 'zerodha'::character varying,
    captured_at timestamp without time zone DEFAULT now() NOT NULL,
    created_at timestamp without time zone DEFAULT now(),
    updated_at timestamp without time zone DEFAULT now(),
    CONSTRAINT check_high_above_low CHECK ((high >= low)),
    CONSTRAINT check_positive_ohlc CHECK (((open > (0)::numeric) AND (high > (0)::numeric) AND (low > (0)::numeric) AND (close > (0)::numeric)))
);


--
-- Name: nifty_sr_actuals_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS nifty_sr_actuals_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: nifty_sr_actuals_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.nifty_sr_actuals_id_seq OWNED BY public.nifty_sr_actuals.id;


--
-- Name: nifty_sr_predictions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS nifty_sr_predictions (
    id integer NOT NULL,
    date date NOT NULL,
    time_fetched timestamp without time zone DEFAULT now() NOT NULL,
    s3 numeric(10,2),
    s2 numeric(10,2),
    s1 numeric(10,2),
    r1 numeric(10,2),
    r2 numeric(10,2),
    r3 numeric(10,2),
    source_url text,
    extraction_method character varying(50),
    levels_found integer,
    confidence_score numeric(5,2) DEFAULT 0.0,
    data_source character varying(50) DEFAULT 'google_search'::character varying,
    created_at timestamp without time zone DEFAULT now(),
    updated_at timestamp without time zone DEFAULT now()
);


--
-- Name: nifty_sr_predictions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS nifty_sr_predictions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: nifty_sr_predictions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.nifty_sr_predictions_id_seq OWNED BY public.nifty_sr_predictions.id;


--
-- Name: options_chain_snapshot_3m; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS options_chain_snapshot_3m (
    id bigint NOT NULL,
    candle_time timestamp without time zone NOT NULL,
    strike_price numeric(10,2) NOT NULL,
    call_oi bigint,
    put_oi bigint,
    call_oi_change bigint,
    put_oi_change bigint,
    call_volume bigint,
    put_volume bigint,
    call_iv numeric(10,4),
    put_iv numeric(10,4),
    call_ltp numeric(10,2),
    put_ltp numeric(10,2),
    call_bid_qty integer,
    call_ask_qty integer,
    put_bid_qty integer,
    put_ask_qty integer,
    call_delta numeric(10,6),
    put_delta numeric(10,6),
    call_gamma numeric(10,6),
    put_gamma numeric(10,6),
    call_theta numeric(10,6),
    put_theta numeric(10,6),
    call_vega numeric(10,6),
    put_vega numeric(10,6),
    pcr_oi numeric(10,4),
    pcr_volume numeric(10,4),
    max_pain_strike numeric(10,2),
    atm_strike numeric(10,2),
    itm_call_oi bigint,
    itm_put_oi bigint,
    otm_call_oi bigint,
    otm_put_oi bigint,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE options_chain_snapshot_3m; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.options_chain_snapshot_3m IS 'AUTO-FILLED - Options chain snapshot';


--
-- Name: options_chain_snapshot_3m_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS options_chain_snapshot_3m_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: options_chain_snapshot_3m_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.options_chain_snapshot_3m_id_seq OWNED BY public.options_chain_snapshot_3m.id;


--
-- Name: pcr_oi_3min; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS pcr_oi_3min (
    id bigint NOT NULL,
    ts timestamp without time zone NOT NULL,
    put_oi bigint,
    call_oi bigint,
    pcr numeric(10,4),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE pcr_oi_3min; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.pcr_oi_3min IS 'AUTO-FILLED - PCR tracking';


--
-- Name: pcr_oi_3min_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS pcr_oi_3min_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: pcr_oi_3min_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.pcr_oi_3min_id_seq OWNED BY public.pcr_oi_3min.id;


--
-- Name: portfolio_exposure_tracking; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS portfolio_exposure_tracking (
    id bigint NOT NULL,
    "timestamp" timestamp without time zone NOT NULL,
    total_open_positions integer,
    net_delta numeric(15,6),
    net_gamma numeric(15,6),
    net_theta numeric(15,6),
    net_vega numeric(15,6),
    net_pnl numeric(15,2),
    margin_used numeric(15,2),
    margin_available numeric(15,2),
    portfolio_heat_percent numeric(5,2),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE portfolio_exposure_tracking; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.portfolio_exposure_tracking IS 'AUTO-FILLED - Portfolio exposure';


--
-- Name: portfolio_exposure_tracking_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS portfolio_exposure_tracking_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: portfolio_exposure_tracking_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.portfolio_exposure_tracking_id_seq OWNED BY public.portfolio_exposure_tracking.id;


--
-- Name: position_sizing_decisions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS position_sizing_decisions (
    id bigint NOT NULL,
    decision_time timestamp without time zone NOT NULL,
    capital_available numeric(15,2),
    risk_per_trade_percent numeric(5,2),
    volatility_adjustment_factor numeric(5,2),
    liquidity_adjustment_factor numeric(5,2),
    confidence_adjustment_factor numeric(5,2),
    final_position_size_percent numeric(5,2),
    margin_required numeric(15,2),
    leverage_used numeric(5,2),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE position_sizing_decisions; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.position_sizing_decisions IS 'AUTO-FILLED - Position sizing';


--
-- Name: position_sizing_decisions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS position_sizing_decisions_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: position_sizing_decisions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.position_sizing_decisions_id_seq OWNED BY public.position_sizing_decisions.id;


--
-- Name: post_trade_mismatch_analysis; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS post_trade_mismatch_analysis (
    mismatch_id integer NOT NULL,
    trade_id integer,
    pre_trade_analysis_id integer,
    analysis_time timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    trade_direction character varying(10),
    entry_price numeric(10,2),
    exit_price numeric(10,2),
    actual_pnl numeric(10,2),
    actual_pnl_percent numeric(10,4),
    trade_duration_minutes integer,
    exit_reason character varying(50),
    predicted_direction character varying(10),
    predicted_confidence numeric(5,4),
    expected_outcome character varying(20),
    actual_outcome character varying(20),
    outcome_matched boolean,
    mismatch_type character varying(50),
    mismatch_severity character varying(20),
    prediction_error_percent numeric(10,4),
    confidence_was_overestimated boolean,
    market_regime_changed boolean,
    unexpected_volatility_spike boolean,
    unexpected_news_event boolean,
    gap_fill_unexpected boolean,
    support_resistance_broke boolean,
    features_at_entry jsonb,
    features_at_exit jsonb,
    critical_feature_changes jsonb,
    model_used character varying(50),
    model_was_correct boolean,
    model_confidence_vs_reality numeric(10,4),
    strategy_used character varying(100),
    strategy_was_appropriate boolean,
    strategy_failure_reason text,
    primary_failure_reason text,
    secondary_failure_reasons text[],
    was_preventable boolean,
    what_should_have_been_done text,
    llm_analyzed boolean DEFAULT false,
    llm_analysis_summary text,
    llm_root_cause text,
    llm_suggestions text,
    llm_analyzed_at timestamp without time zone,
    key_learning text,
    feature_to_add character varying(100),
    rule_to_add text,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE post_trade_mismatch_analysis; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.post_trade_mismatch_analysis IS 'Detailed analysis AFTER trade if prediction was wrong';


--
-- Name: post_trade_mismatch_analysis_mismatch_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS post_trade_mismatch_analysis_mismatch_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: post_trade_mismatch_analysis_mismatch_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.post_trade_mismatch_analysis_mismatch_id_seq OWNED BY public.post_trade_mismatch_analysis.mismatch_id;


--
-- Name: pre_market_sentiment; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS pre_market_sentiment (
    id bigint NOT NULL,
    trade_date date NOT NULL,
    sgx_nifty numeric(10,2),
    sgx_return numeric(10,4),
    gap_up_down_points numeric(10,2),
    gap_up_down_percent numeric(5,2),
    pre_open_trend character varying(20),
    overnight_range numeric(10,2),
    overnight_high numeric(10,2),
    overnight_low numeric(10,2),
    news_sentiment_score numeric(5,2),
    fii_net_position numeric(15,2),
    dii_net_position numeric(15,2),
    predicted_open_price numeric(10,2),
    predicted_trend character varying(20),
    global_correlation_score numeric(5,2),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE pre_market_sentiment; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.pre_market_sentiment IS 'AUTO-FILLED - Pre-market sentiment';


--
-- Name: pre_market_sentiment_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS pre_market_sentiment_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: pre_market_sentiment_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.pre_market_sentiment_id_seq OWNED BY public.pre_market_sentiment.id;


--
-- Name: pre_trade_analysis; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS pre_trade_analysis (
    analysis_id integer NOT NULL,
    analysis_time timestamp without time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    candle_time timestamp without time zone NOT NULL,
    nifty_price numeric(10,2),
    gap_type character varying(20),
    gap_percentage numeric(10,4),
    market_regime character varying(50),
    volatility_regime character varying(50),
    time_of_day character varying(20),
    sma_8_21_crossover character varying(10),
    price_vs_pivot character varying(20),
    in_support_zone boolean,
    in_resistance_zone boolean,
    rsi_14 numeric(10,4),
    trend_strength numeric(5,2),
    xgboost_prediction character varying(10),
    xgboost_confidence numeric(5,4),
    lightgbm_prediction character varying(10),
    lightgbm_confidence numeric(5,4),
    random_forest_prediction character varying(10),
    random_forest_confidence numeric(5,4),
    lstm_prediction character varying(10),
    lstm_confidence numeric(5,4),
    ensemble_prediction character varying(10),
    ensemble_confidence numeric(5,4),
    selected_model character varying(50),
    model_selection_reason text,
    model_confidence numeric(5,4),
    selected_strategy character varying(100),
    strategy_selection_reason text,
    strategy_win_rate numeric(5,4),
    trade_signal character varying(10),
    signal_confidence numeric(5,4),
    recommended_entry numeric(10,2),
    recommended_stop_loss numeric(10,2),
    recommended_target numeric(10,2),
    risk_reward_ratio numeric(10,4),
    all_features jsonb,
    decision_made character varying(20),
    skip_reason text,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE pre_trade_analysis; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.pre_trade_analysis IS 'Analysis done BEFORE executing trade';


--
-- Name: pre_trade_analysis_analysis_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS pre_trade_analysis_analysis_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: pre_trade_analysis_analysis_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.pre_trade_analysis_analysis_id_seq OWNED BY public.pre_trade_analysis.analysis_id;


--
-- Name: prediction_error_analysis; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS prediction_error_analysis (
    id bigint NOT NULL,
    trade_id bigint,
    prediction_time timestamp without time zone,
    exit_time timestamp without time zone,
    model_version character varying(50),
    predicted_direction character varying(10),
    actual_direction character varying(10),
    prediction_correct boolean,
    confidence_score numeric(5,2),
    pnl_points numeric(10,2),
    pnl_percent numeric(5,2),
    error_type character varying(50),
    error_subtype character varying(100),
    market_regime_at_prediction character varying(50),
    market_regime_at_exit character varying(50),
    volatility_regime_at_prediction character varying(20),
    volatility_regime_shift boolean,
    liquidity_condition character varying(20),
    spread_points numeric(10,2),
    slippage_points numeric(10,2),
    feature_drift_score numeric(5,2),
    data_latency_ms integer,
    signal_delay_seconds integer,
    wrong_feature_importance text,
    overfitting_flag boolean,
    underfitting_flag boolean,
    unexpected_news_impact boolean,
    macro_event_impact boolean,
    oi_anomaly_flag boolean,
    iv_spike_flag boolean,
    regime_change_flag boolean,
    execution_issue_flag boolean,
    risk_management_issue_flag boolean,
    stoploss_hit_reason text,
    target_miss_reason text,
    model_retrain_required boolean,
    retrain_priority_score numeric(5,2),
    improvement_notes text,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE prediction_error_analysis; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.prediction_error_analysis IS 'AUTO-FILLED - Prediction error analysis';


--
-- Name: prediction_error_analysis_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS prediction_error_analysis_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: prediction_error_analysis_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.prediction_error_analysis_id_seq OWNED BY public.prediction_error_analysis.id;


--
-- Name: prediction_failure_analysis; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS prediction_failure_analysis (
    id integer NOT NULL,
    performance_id integer,
    prediction_date date NOT NULL,
    primary_reason text,
    market_context text,
    failure_type character varying(50),
    recommendation text,
    full_analysis text,
    llm_provider character varying(50),
    model_version character varying(50),
    tokens_used integer,
    analysis_quality_score numeric(3,2),
    trader_feedback text,
    model_retrain_useful boolean,
    created_at timestamp without time zone DEFAULT now(),
    updated_at timestamp without time zone DEFAULT now()
);


--
-- Name: prediction_failure_analysis_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS prediction_failure_analysis_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: prediction_failure_analysis_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.prediction_failure_analysis_id_seq OWNED BY public.prediction_failure_analysis.id;


--
-- Name: prediction_performance; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS prediction_performance (
    id integer NOT NULL,
    prediction_date date NOT NULL,
    actual_date date NOT NULL,
    s3_touched boolean,
    s2_touched boolean,
    s1_touched boolean,
    s1_accuracy character varying(20),
    s1_miss_pct numeric(5,2),
    r1_touched boolean,
    r2_touched boolean,
    r3_touched boolean,
    r1_accuracy character varying(20),
    r1_miss_pct numeric(5,2),
    levels_hit integer,
    total_levels integer,
    overall_accuracy_pct numeric(5,2),
    accuracy_grade character varying(5),
    has_llm_analysis boolean DEFAULT false,
    llm_provider character varying(50),
    llm_analysis_date timestamp without time zone,
    analysis_notes text,
    created_at timestamp without time zone DEFAULT now(),
    updated_at timestamp without time zone DEFAULT now(),
    CONSTRAINT check_accuracy_pct CHECK (((overall_accuracy_pct >= (0)::numeric) AND (overall_accuracy_pct <= (100)::numeric))),
    CONSTRAINT check_hit_count CHECK (((levels_hit >= 0) AND (levels_hit <= total_levels)))
);


--
-- Name: prediction_performance_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS prediction_performance_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: prediction_performance_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.prediction_performance_id_seq OWNED BY public.prediction_performance.id;


--
-- Name: retraining_schedule; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS retraining_schedule (
    id bigint NOT NULL,
    model_version character varying(50),
    next_retrain timestamp without time zone,
    last_retrain timestamp without time zone,
    status character varying(20) DEFAULT 'SCHEDULED'::character varying,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE retraining_schedule; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.retraining_schedule IS 'AUTO-FILLED - Retraining schedule';


--
-- Name: retraining_schedule_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS retraining_schedule_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: retraining_schedule_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.retraining_schedule_id_seq OWNED BY public.retraining_schedule.id;


--
-- Name: risk_management_config; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS risk_management_config (
    config_id bigint NOT NULL,
    rule_name character varying(100) NOT NULL,
    max_risk_per_trade_percent numeric(5,2) DEFAULT 2.00,
    max_daily_loss_percent numeric(5,2) DEFAULT 5.00,
    max_open_trades integer DEFAULT 5,
    max_open_positions integer DEFAULT 5,
    position_sizing_model character varying(50) DEFAULT 'FIXED'::character varying,
    max_margin_utilization numeric(5,2) DEFAULT 50.00,
    stop_trading_after_losses integer DEFAULT 3,
    capital_allocation_percent numeric(5,2) DEFAULT 100.00,
    slippage_tolerance_percent numeric(5,2) DEFAULT 0.10,
    volatility_position_adjustment boolean DEFAULT true,
    kill_switch_drawdown_percent numeric(5,2) DEFAULT 10.00,
    is_active boolean DEFAULT true,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE risk_management_config; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.risk_management_config IS 'MANUAL FILL - Risk management rules';


--
-- Name: risk_management_config_config_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS risk_management_config_config_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: risk_management_config_config_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.risk_management_config_config_id_seq OWNED BY public.risk_management_config.config_id;


--
-- Name: sector_strength_3min; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS sector_strength_3min (
    id bigint NOT NULL,
    ts timestamp without time zone NOT NULL,
    sector character varying(50) NOT NULL,
    sector_change_pct numeric(6,2),
    bullish_stocks integer,
    bearish_stocks integer,
    strength_score numeric(8,4),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE sector_strength_3min; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.sector_strength_3min IS 'AUTO-FILLED - Sector strength analysis';


--
-- Name: sector_strength_3min_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS sector_strength_3min_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: sector_strength_3min_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.sector_strength_3min_id_seq OWNED BY public.sector_strength_3min.id;


--
-- Name: sectoral_indices_3min; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS sectoral_indices_3min (
    id bigint NOT NULL,
    ts timestamp without time zone NOT NULL,
    sector_name character varying(50) NOT NULL,
    ltp numeric(10,2),
    change_pct numeric(6,2),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE sectoral_indices_3min; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.sectoral_indices_3min IS 'AUTO-FILLED - Sectoral indices';


--
-- Name: sectoral_indices_3min_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS sectoral_indices_3min_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: sectoral_indices_3min_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.sectoral_indices_3min_id_seq OWNED BY public.sectoral_indices_3min.id;


--
-- Name: slippage_and_execution_quality; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS slippage_and_execution_quality (
    id bigint NOT NULL,
    order_time timestamp without time zone NOT NULL,
    execution_time timestamp without time zone,
    expected_price numeric(10,2),
    executed_price numeric(10,2),
    slippage_points numeric(10,2),
    slippage_percent numeric(5,2),
    bid_ask_spread_points numeric(10,2),
    liquidity_score numeric(5,2),
    market_impact_cost numeric(10,2),
    execution_quality_score numeric(5,2),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE slippage_and_execution_quality; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.slippage_and_execution_quality IS 'AUTO-FILLED - Execution quality';


--
-- Name: slippage_and_execution_quality_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS slippage_and_execution_quality_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: slippage_and_execution_quality_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.slippage_and_execution_quality_id_seq OWNED BY public.slippage_and_execution_quality.id;


--
-- Name: stoploss_target_tracker; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS stoploss_target_tracker (
    id bigint NOT NULL,
    trade_id bigint,
    stoploss numeric(10,2),
    target numeric(10,2),
    trailing_sl numeric(10,2),
    updated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE stoploss_target_tracker; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.stoploss_target_tracker IS 'AUTO-FILLED - SL/Target tracking';


--
-- Name: stoploss_target_tracker_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS stoploss_target_tracker_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: stoploss_target_tracker_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.stoploss_target_tracker_id_seq OWNED BY public.stoploss_target_tracker.id;


--
-- Name: strategy_master; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS strategy_master (
    strategy_id bigint NOT NULL,
    strategy_name character varying(100) NOT NULL,
    strategy_type character varying(50) NOT NULL,
    market_condition character varying(50),
    volatility_regime character varying(20),
    trend_requirement character varying(20),
    preferred_time_block character varying(50),
    min_confidence_threshold numeric(5,2) DEFAULT 60.00,
    avg_win_rate numeric(5,2),
    avg_rr_ratio numeric(5,2),
    max_drawdown_percent numeric(5,2),
    optimal_expiry_day character varying(20),
    description text,
    parameters jsonb,
    is_active boolean DEFAULT true,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE strategy_master; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.strategy_master IS 'MANUAL FILL - Trading strategy configurations';


--
-- Name: strategy_master_strategy_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS strategy_master_strategy_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: strategy_master_strategy_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.strategy_master_strategy_id_seq OWNED BY public.strategy_master.strategy_id;


--
-- Name: strategy_performance_summary; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS strategy_performance_summary (
    strategy_id bigint NOT NULL,
    strategy_name character varying(100),
    total_trades integer DEFAULT 0,
    winning_trades integer DEFAULT 0,
    losing_trades integer DEFAULT 0,
    win_rate_percent numeric(5,2),
    avg_profit_points numeric(10,2),
    avg_loss_points numeric(10,2),
    max_drawdown_percent numeric(5,2),
    sharpe_ratio numeric(10,4),
    expectancy_score numeric(10,2),
    last_updated timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE strategy_performance_summary; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.strategy_performance_summary IS 'AUTO-FILLED - Strategy performance';


--
-- Name: subscription_and_billing; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS subscription_and_billing (
    subscription_id bigint NOT NULL,
    user_id bigint NOT NULL,
    plan_name character varying(50) NOT NULL,
    billing_cycle character varying(20) DEFAULT 'MONTHLY'::character varying,
    plan_amount numeric(10,2),
    discount_amount numeric(10,2) DEFAULT 0,
    gst_amount numeric(10,2),
    total_payable numeric(10,2),
    payment_status character varying(20) DEFAULT 'PENDING'::character varying,
    billing_start_date date,
    billing_end_date date,
    payment_gateway character varying(50),
    transaction_id character varying(200),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE subscription_and_billing; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.subscription_and_billing IS 'AUTO-FILLED - Subscription management';


--
-- Name: subscription_and_billing_subscription_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS subscription_and_billing_subscription_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: subscription_and_billing_subscription_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.subscription_and_billing_subscription_id_seq OWNED BY public.subscription_and_billing.subscription_id;


--
-- Name: system_health_logs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS system_health_logs (
    id bigint NOT NULL,
    ts timestamp without time zone NOT NULL,
    component character varying(100),
    status character varying(20),
    latency_ms integer,
    error_message text,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE system_health_logs; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.system_health_logs IS 'AUTO-FILLED - System health monitoring';


--
-- Name: system_health_logs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS system_health_logs_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: system_health_logs_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.system_health_logs_id_seq OWNED BY public.system_health_logs.id;


--
-- Name: top_gainers_3min; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS top_gainers_3min (
    id bigint NOT NULL,
    ts timestamp without time zone NOT NULL,
    symbol character varying(20) NOT NULL,
    ltp numeric(10,2),
    change_pct numeric(6,2),
    open numeric(10,2),
    high numeric(10,2),
    low numeric(10,2),
    prev_close numeric(10,2),
    volume bigint,
    sector character varying(50),
    nifty_weight numeric(6,3),
    impact_score numeric(8,4),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE top_gainers_3min; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.top_gainers_3min IS 'AUTO-FILLED - Top gainers tracking';


--
-- Name: top_gainers_3min_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS top_gainers_3min_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: top_gainers_3min_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.top_gainers_3min_id_seq OWNED BY public.top_gainers_3min.id;


--
-- Name: top_losers_3min; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS top_losers_3min (
    id bigint NOT NULL,
    ts timestamp without time zone NOT NULL,
    symbol character varying(20) NOT NULL,
    ltp numeric(10,2),
    change_pct numeric(6,2),
    open numeric(10,2),
    high numeric(10,2),
    low numeric(10,2),
    prev_close numeric(10,2),
    volume bigint,
    sector character varying(50),
    nifty_weight numeric(6,3),
    impact_score numeric(8,4),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE top_losers_3min; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.top_losers_3min IS 'AUTO-FILLED - Top losers tracking';


--
-- Name: top_losers_3min_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS top_losers_3min_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: top_losers_3min_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.top_losers_3min_id_seq OWNED BY public.top_losers_3min.id;


--
-- Name: trade_execution_log; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS trade_execution_log (
    trade_id bigint NOT NULL,
    trade_time timestamp without time zone NOT NULL,
    signal_time timestamp without time zone,
    strategy_name character varying(100),
    strategy_id bigint,
    trade_direction character varying(10),
    option_type character varying(2),
    strike_price numeric(10,2),
    entry_price numeric(10,2),
    exit_price numeric(10,2),
    quantity integer,
    sl_price numeric(10,2),
    target_price numeric(10,2),
    trailing_sl numeric(10,2),
    pnl_points numeric(10,2),
    pnl_percent numeric(5,2),
    max_favourable_excursion numeric(10,2),
    max_adverse_excursion numeric(10,2),
    execution_slippage numeric(10,2),
    execution_latency_ms integer,
    confidence_score numeric(5,2),
    model_version character varying(50),
    trade_status character varying(20),
    exit_reason character varying(50),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE trade_execution_log; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.trade_execution_log IS 'AUTO-FILLED - Trade execution log';


--
-- Name: trade_execution_log_trade_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS trade_execution_log_trade_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: trade_execution_log_trade_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.trade_execution_log_trade_id_seq OWNED BY public.trade_execution_log.trade_id;


--
-- Name: trade_mistake_journal; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS trade_mistake_journal (
    id bigint NOT NULL,
    trade_id bigint,
    mistake_type character varying(50),
    description text,
    corrective_action text,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE trade_mistake_journal; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.trade_mistake_journal IS 'MANUAL FILL - Mistake journal';


--
-- Name: trade_mistake_journal_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS trade_mistake_journal_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: trade_mistake_journal_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.trade_mistake_journal_id_seq OWNED BY public.trade_mistake_journal.id;


--
-- Name: trading_account_master; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS trading_account_master (
    account_id bigint NOT NULL,
    user_id bigint NOT NULL,
    broker_name character varying(50) DEFAULT 'ZERODHA'::character varying,
    broker_client_id character varying(100) NOT NULL,
    api_key character varying(200),
    api_secret character varying(200),
    exchange character varying(20) DEFAULT 'NSE'::character varying,
    account_type character varying(20) DEFAULT 'LIVE'::character varying,
    margin_available numeric(15,2) DEFAULT 0,
    account_status character varying(20) DEFAULT 'ACTIVE'::character varying,
    last_synced_at timestamp without time zone,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE trading_account_master; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.trading_account_master IS 'MANUAL FILL - Broker account linkage';


--
-- Name: trading_account_master_account_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS trading_account_master_account_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: trading_account_master_account_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.trading_account_master_account_id_seq OWNED BY public.trading_account_master.account_id;


--
-- Name: trading_calendar; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS trading_calendar (
    trade_date date NOT NULL,
    is_trading_day boolean DEFAULT true,
    is_holiday boolean DEFAULT false,
    is_expiry_day boolean DEFAULT false,
    expiry_type character varying(20),
    market_open_time time without time zone DEFAULT '09:15:00'::time without time zone,
    market_close_time time without time zone DEFAULT '15:30:00'::time without time zone,
    pre_open_start time without time zone DEFAULT '09:00:00'::time without time zone,
    pre_open_end time without time zone DEFAULT '09:15:00'::time without time zone,
    special_session_flag boolean DEFAULT false,
    holiday_name character varying(200),
    event character varying(500),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE trading_calendar; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.trading_calendar IS 'MANUAL FILL - Trading calendar with holidays';


--
-- Name: trading_knowledge_library; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS trading_knowledge_library (
    id bigint NOT NULL,
    topic character varying(200),
    content text,
    source character varying(200),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE trading_knowledge_library; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.trading_knowledge_library IS 'MANUAL FILL - Knowledge library';


--
-- Name: trading_knowledge_library_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS trading_knowledge_library_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: trading_knowledge_library_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.trading_knowledge_library_id_seq OWNED BY public.trading_knowledge_library.id;


--
-- Name: twitter_sentiment_nifty; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS twitter_sentiment_nifty (
    id bigint NOT NULL,
    ts timestamp without time zone NOT NULL,
    keyword character varying(100),
    sentiment numeric(5,2),
    volume bigint,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE twitter_sentiment_nifty; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.twitter_sentiment_nifty IS 'AUTO-FILLED - Social sentiment';


--
-- Name: twitter_sentiment_nifty_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS twitter_sentiment_nifty_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: twitter_sentiment_nifty_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.twitter_sentiment_nifty_id_seq OWNED BY public.twitter_sentiment_nifty.id;


--
-- Name: user_broker_tokens; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS user_broker_tokens (
    id bigint NOT NULL,
    user_id bigint NOT NULL,
    account_id bigint NOT NULL,
    access_token text,
    refresh_token text,
    token_expiry timestamp without time zone,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE user_broker_tokens; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.user_broker_tokens IS 'AUTO-FILLED - OAuth tokens for broker API';


--
-- Name: user_broker_tokens_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS user_broker_tokens_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: user_broker_tokens_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.user_broker_tokens_id_seq OWNED BY public.user_broker_tokens.id;


--
-- Name: user_daily_trading_pnl_ledger; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS user_daily_trading_pnl_ledger (
    ledger_id bigint NOT NULL,
    user_id bigint NOT NULL,
    account_id bigint,
    trade_date date NOT NULL,
    opening_balance numeric(15,2),
    capital_added numeric(15,2),
    capital_withdrawn numeric(15,2),
    total_capital_available numeric(15,2),
    margin_used_intraday numeric(15,2),
    margin_used_positional numeric(15,2),
    total_trades_executed integer DEFAULT 0,
    gross_profit numeric(15,2),
    gross_loss numeric(15,2),
    net_trading_pnl numeric(15,2),
    brokerage_charges numeric(10,2),
    exchange_transaction_charges numeric(10,2),
    sebi_charges numeric(10,2),
    gst_charges numeric(10,2),
    stamp_duty numeric(10,2),
    other_charges numeric(10,2),
    total_trade_charges numeric(10,2),
    slippage_cost numeric(10,2),
    net_pnl_after_charges numeric(15,2),
    platform_fee numeric(10,2),
    subscription_fee numeric(10,2),
    cumulative_pnl numeric(15,2),
    closing_balance numeric(15,2),
    max_intraday_drawdown numeric(15,2),
    roi_percent numeric(5,2),
    winning_trades_count integer DEFAULT 0,
    losing_trades_count integer DEFAULT 0,
    largest_win_trade numeric(15,2),
    largest_loss_trade numeric(15,2),
    reconciliation_difference numeric(15,2),
    remarks text,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE user_daily_trading_pnl_ledger; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.user_daily_trading_pnl_ledger IS 'AUTO-FILLED - Daily P&L ledger';


--
-- Name: user_daily_trading_pnl_ledger_ledger_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS user_daily_trading_pnl_ledger_ledger_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: user_daily_trading_pnl_ledger_ledger_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.user_daily_trading_pnl_ledger_ledger_id_seq OWNED BY public.user_daily_trading_pnl_ledger.ledger_id;


--
-- Name: user_level_trade_log; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS user_level_trade_log (
    trade_id bigint NOT NULL,
    user_id bigint NOT NULL,
    account_id bigint,
    trade_time timestamp without time zone NOT NULL,
    symbol character varying(50),
    strike_price numeric(10,2),
    option_type character varying(2),
    entry_price numeric(10,2),
    exit_price numeric(10,2),
    quantity integer,
    pnl_points numeric(10,2),
    pnl_amount numeric(15,2),
    brokerage numeric(10,2),
    taxes numeric(10,2),
    net_pnl numeric(15,2),
    strategy_name character varying(100),
    model_version character varying(50),
    trade_status character varying(20),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE user_level_trade_log; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.user_level_trade_log IS 'AUTO-FILLED - User trade log';


--
-- Name: user_level_trade_log_trade_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS user_level_trade_log_trade_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: user_level_trade_log_trade_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.user_level_trade_log_trade_id_seq OWNED BY public.user_level_trade_log.trade_id;


--
-- Name: user_master; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS user_master (
    user_id bigint NOT NULL,
    user_name character varying(100) NOT NULL,
    email character varying(255) NOT NULL,
    mobile_number character varying(15),
    user_status character varying(20) DEFAULT 'ACTIVE'::character varying,
    risk_profile character varying(20) DEFAULT 'MODERATE'::character varying,
    default_capital numeric(15,2) DEFAULT 100000.00,
    subscription_plan character varying(50) DEFAULT 'FREE'::character varying,
    is_active boolean DEFAULT true,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    last_login timestamp without time zone,
    updated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE user_master; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.user_master IS 'MANUAL FILL - Core user identity management';


--
-- Name: user_master_user_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS user_master_user_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: user_master_user_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.user_master_user_id_seq OWNED BY public.user_master.user_id;


--
-- Name: user_risk_profiles; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS user_risk_profiles (
    id bigint NOT NULL,
    user_id bigint NOT NULL,
    risk_level character varying(20) DEFAULT 'MODERATE'::character varying,
    max_capital numeric(15,2) DEFAULT 100000.00,
    max_drawdown_allowed numeric(5,2) DEFAULT 10.00,
    max_loss_per_trade numeric(5,2) DEFAULT 2.00,
    max_daily_loss numeric(5,2) DEFAULT 5.00,
    max_open_positions integer DEFAULT 5,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE user_risk_profiles; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.user_risk_profiles IS 'MANUAL FILL - User risk parameters';


--
-- Name: user_risk_profiles_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS user_risk_profiles_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: user_risk_profiles_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.user_risk_profiles_id_seq OWNED BY public.user_risk_profiles.id;


--
-- Name: v_active_strategies_performance; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_active_strategies_performance AS
 SELECT sm.strategy_id,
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
   FROM (public.strategy_master sm
     LEFT JOIN public.strategy_performance_summary sps ON ((sm.strategy_id = sps.strategy_id)))
  WHERE (sm.is_active = true);


--
-- Name: vix_data_3min; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS vix_data_3min (
    id bigint NOT NULL,
    ts timestamp without time zone NOT NULL,
    open numeric(10,2),
    high numeric(10,2),
    low numeric(10,2),
    close numeric(10,2),
    change_pct numeric(6,2),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE vix_data_3min; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.vix_data_3min IS 'AUTO-FILLED - VIX data';


--
-- Name: volatility_regime_classification; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE IF NOT EXISTS volatility_regime_classification (
    id bigint NOT NULL,
    candle_time timestamp without time zone NOT NULL,
    realized_volatility numeric(10,4),
    implied_volatility numeric(10,4),
    volatility_percentile numeric(5,2),
    volatility_regime character varying(20),
    regime_change_flag boolean DEFAULT false,
    vol_expansion_score numeric(5,2),
    vol_contraction_score numeric(5,2),
    volatility_zscore numeric(10,4),
    atr_percentile numeric(5,2),
    vix_percentile numeric(5,2),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: TABLE volatility_regime_classification; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.volatility_regime_classification IS 'AUTO-FILLED - Volatility regime tracking';


--
-- Name: v_current_market_regime; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_current_market_regime AS
 SELECT mrs.candle_time,
    mrs.regime_label,
    mrs.trend_strength_score,
    mrs.range_bound_score,
    vrc.volatility_regime,
    vrc.volatility_percentile,
    vd.close AS vix_close
   FROM ((public.market_regime_state mrs
     LEFT JOIN public.volatility_regime_classification vrc ON ((mrs.candle_time = vrc.candle_time)))
     LEFT JOIN public.vix_data_3min vd ON ((mrs.candle_time = vd.ts)))
  ORDER BY mrs.candle_time DESC
 LIMIT 1;


--
-- Name: v_model_prediction_accuracy; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_model_prediction_accuracy AS
 SELECT model_version,
    count(*) AS total_predictions,
    sum(
        CASE
            WHEN (prediction_correct = true) THEN 1
            ELSE 0
        END) AS correct_predictions,
    round(((100.0 * (sum(
        CASE
            WHEN (prediction_correct = true) THEN 1
            ELSE 0
        END))::numeric) / (count(*))::numeric), 2) AS accuracy_percent,
    avg(confidence_score) AS avg_confidence,
    count(
        CASE
            WHEN (model_retrain_required = true) THEN 1
            ELSE NULL::integer
        END) AS retrain_required_count
   FROM public.prediction_error_analysis
  GROUP BY model_version
  ORDER BY (round(((100.0 * (sum(
        CASE
            WHEN (prediction_correct = true) THEN 1
            ELSE 0
        END))::numeric) / (count(*))::numeric), 2)) DESC;


--
-- Name: v_open_positions; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_open_positions AS
 SELECT te.trade_id,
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
   FROM (public.trade_execution_log te
     LEFT JOIN public.instrument_master im ON (((te.strike_price = im.strike_price) AND ((te.option_type)::text = (im.option_type)::text))))
  WHERE ((te.trade_status)::text = 'OPEN'::text)
  ORDER BY te.trade_time DESC;


--
-- Name: v_todays_trading_activity; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_todays_trading_activity AS
 SELECT date(trade_time) AS trade_date,
    count(*) AS total_trades,
    sum(
        CASE
            WHEN (((trade_status)::text = 'CLOSED'::text) AND (pnl_points > (0)::numeric)) THEN 1
            ELSE 0
        END) AS winning_trades,
    sum(
        CASE
            WHEN (((trade_status)::text = 'CLOSED'::text) AND (pnl_points < (0)::numeric)) THEN 1
            ELSE 0
        END) AS losing_trades,
    sum(pnl_points) AS total_pnl_points,
    avg(pnl_points) AS avg_pnl_points,
    max(pnl_points) AS best_trade,
    min(pnl_points) AS worst_trade
   FROM public.trade_execution_log
  WHERE (date(trade_time) = CURRENT_DATE)
  GROUP BY (date(trade_time));


--
-- Name: v_user_portfolio_summary; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_user_portfolio_summary AS
 SELECT um.user_id,
    um.user_name,
    um.email,
    tam.account_id,
    tam.broker_name,
    tam.margin_available,
    count(DISTINCT utl.trade_id) AS total_trades,
    sum(
        CASE
            WHEN (utl.net_pnl > (0)::numeric) THEN 1
            ELSE 0
        END) AS winning_trades,
    sum(utl.net_pnl) AS total_pnl,
    avg(utl.net_pnl) AS avg_pnl_per_trade
   FROM ((public.user_master um
     LEFT JOIN public.trading_account_master tam ON ((um.user_id = tam.user_id)))
     LEFT JOIN public.user_level_trade_log utl ON ((um.user_id = utl.user_id)))
  GROUP BY um.user_id, um.user_name, um.email, tam.account_id, tam.broker_name, tam.margin_available;


--
-- Name: vix_data_3min_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS vix_data_3min_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: vix_data_3min_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.vix_data_3min_id_seq OWNED BY public.vix_data_3min.id;


--
-- Name: volatility_regime_classification_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE IF NOT EXISTS volatility_regime_classification_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: volatility_regime_classification_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.volatility_regime_classification_id_seq OWNED BY public.volatility_regime_classification.id;


--
-- Name: vw_failure_reasons; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.vw_failure_reasons AS
 SELECT failure_type,
    count(*) AS count,
    round((((count(*))::numeric * 100.0) / (( SELECT count(*) AS count
           FROM public.prediction_failure_analysis))::numeric), 2) AS percentage
   FROM public.prediction_failure_analysis pfa
  WHERE (created_at >= (CURRENT_DATE - '90 days'::interval))
  GROUP BY failure_type
  ORDER BY (count(*)) DESC;


--
-- Name: vw_feature_quality; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.vw_feature_quality AS
 SELECT count(*) AS total_records,
    count(
        CASE
            WHEN (nearest_support_level IS NOT NULL) THEN 1
            ELSE NULL::integer
        END) AS support_resistance_calculated,
    count(
        CASE
            WHEN (volume_weighted_average_price IS NOT NULL) THEN 1
            ELSE NULL::integer
        END) AS volume_profile_calculated,
    count(
        CASE
            WHEN (liquidity_quality_score IS NOT NULL) THEN 1
            ELSE NULL::integer
        END) AS liquidity_calculated,
    count(
        CASE
            WHEN (market_sentiment_composite IS NOT NULL) THEN 1
            ELSE NULL::integer
        END) AS sentiment_calculated,
    round(((100.0 * (count(
        CASE
            WHEN (nearest_support_level IS NOT NULL) THEN 1
            ELSE NULL::integer
        END))::numeric) / (count(*))::numeric), 2) AS completion_percent
   FROM public.master_trading_feature_table
  WHERE (candle_time >= (now() - '7 days'::interval));


--
-- Name: vw_latest_features; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.vw_latest_features AS
 SELECT id,
    candle_time,
    close_price,
    nearest_support_level,
    nearest_resistance_level,
    distance_to_support_percent,
    distance_to_resistance_percent,
    volume_weighted_average_price,
    point_of_control,
    value_area_high,
    value_area_low,
    pivot_point,
    support_strength_score,
    resistance_strength_score,
    liquidity_quality_score,
    execution_confidence_score,
    slippage_expectation,
    optimal_trade_size,
    market_sentiment_composite,
    fear_greed_index,
    contrarian_indicator,
    trend_strength_score,
    volatility_zscore,
    volatility_regime_transition,
    put_call_volume_ratio,
    regime_transition_probability,
    reversal_probability,
    signal_direction,
    signal_confidence,
    predicted_move_percent
   FROM public.master_trading_feature_table
  WHERE (candle_time >= (now() - '30 days'::interval))
  ORDER BY candle_time DESC;


--
-- Name: vw_prediction_accuracy_30d; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.vw_prediction_accuracy_30d AS
 SELECT (date_trunc('day'::text, (prediction_date)::timestamp with time zone))::date AS date,
    count(*) AS total_predictions,
    sum(
        CASE
            WHEN (overall_accuracy_pct >= (70)::numeric) THEN 1
            ELSE 0
        END) AS high_accuracy_count,
    round(avg(overall_accuracy_pct), 2) AS avg_accuracy_pct,
    round(min(overall_accuracy_pct), 2) AS min_accuracy_pct,
    round(max(overall_accuracy_pct), 2) AS max_accuracy_pct
   FROM public.prediction_performance pp
  WHERE (prediction_date >= (CURRENT_DATE - '30 days'::interval))
  GROUP BY (date_trunc('day'::text, (prediction_date)::timestamp with time zone))
  ORDER BY ((date_trunc('day'::text, (prediction_date)::timestamp with time zone))::date) DESC;


--
-- Name: vw_quality_analyses_recent; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.vw_quality_analyses_recent AS
 SELECT id,
    prediction_date,
    failure_type,
    analysis_quality_score,
    llm_provider,
    primary_reason,
    recommendation,
    created_at
   FROM public.prediction_failure_analysis pfa
  WHERE ((analysis_quality_score >= 0.7) AND (created_at >= (CURRENT_DATE - '30 days'::interval)))
  ORDER BY analysis_quality_score DESC, created_at DESC;


--
-- Name: api_rate_limit_logs id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.api_rate_limit_logs ALTER COLUMN id SET DEFAULT nextval('public.api_rate_limit_logs_id_seq'::regclass);


--
-- Name: best_time_strategy_tracker tracker_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.best_time_strategy_tracker ALTER COLUMN tracker_id SET DEFAULT nextval('public.best_time_strategy_tracker_tracker_id_seq'::regclass);


--
-- Name: bond_yield_data id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bond_yield_data ALTER COLUMN id SET DEFAULT nextval('public.bond_yield_data_id_seq'::regclass);


--
-- Name: budget_and_macro_events id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.budget_and_macro_events ALTER COLUMN id SET DEFAULT nextval('public.budget_and_macro_events_id_seq'::regclass);


--
-- Name: capital_and_fund_flow entry_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.capital_and_fund_flow ALTER COLUMN entry_id SET DEFAULT nextval('public.capital_and_fund_flow_entry_id_seq'::regclass);


--
-- Name: charges_breakdown_per_trade charge_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.charges_breakdown_per_trade ALTER COLUMN charge_id SET DEFAULT nextval('public.charges_breakdown_per_trade_charge_id_seq'::regclass);


--
-- Name: confidence_score_tracking tracking_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.confidence_score_tracking ALTER COLUMN tracking_id SET DEFAULT nextval('public.confidence_score_tracking_tracking_id_seq'::regclass);


--
-- Name: crude_gold_3min id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.crude_gold_3min ALTER COLUMN id SET DEFAULT nextval('public.crude_gold_3min_id_seq'::regclass);


--
-- Name: currency_data_3min id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.currency_data_3min ALTER COLUMN id SET DEFAULT nextval('public.currency_data_3min_id_seq'::regclass);


--
-- Name: drawdown_tracking id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.drawdown_tracking ALTER COLUMN id SET DEFAULT nextval('public.drawdown_tracking_id_seq'::regclass);


--
-- Name: execution_playbooks id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.execution_playbooks ALTER COLUMN id SET DEFAULT nextval('public.execution_playbooks_id_seq'::regclass);


--
-- Name: feature_drift_monitor id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.feature_drift_monitor ALTER COLUMN id SET DEFAULT nextval('public.feature_drift_monitor_id_seq'::regclass);


--
-- Name: feature_importance_log id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.feature_importance_log ALTER COLUMN id SET DEFAULT nextval('public.feature_importance_log_id_seq'::regclass);


--
-- Name: fii_dii_data_daily id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.fii_dii_data_daily ALTER COLUMN id SET DEFAULT nextval('public.fii_dii_data_daily_id_seq'::regclass);


--
-- Name: fii_dii_intraday id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.fii_dii_intraday ALTER COLUMN id SET DEFAULT nextval('public.fii_dii_intraday_id_seq'::regclass);


--
-- Name: gainer_loser_impact_on_nifty id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.gainer_loser_impact_on_nifty ALTER COLUMN id SET DEFAULT nextval('public.gainer_loser_impact_on_nifty_id_seq'::regclass);


--
-- Name: global_indices_3min id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.global_indices_3min ALTER COLUMN id SET DEFAULT nextval('public.global_indices_3min_id_seq'::regclass);


--
-- Name: global_market_3m id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.global_market_3m ALTER COLUMN id SET DEFAULT nextval('public.global_market_3m_id_seq'::regclass);


--
-- Name: global_market_events event_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.global_market_events ALTER COLUMN event_id SET DEFAULT nextval('public.global_market_events_event_id_seq'::regclass);


--
-- Name: instrument_master instrument_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.instrument_master ALTER COLUMN instrument_id SET DEFAULT nextval('public.instrument_master_instrument_id_seq'::regclass);


--
-- Name: liquidity_and_orderflow_3m id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.liquidity_and_orderflow_3m ALTER COLUMN id SET DEFAULT nextval('public.liquidity_and_orderflow_3m_id_seq'::regclass);


--
-- Name: live_trade_predictions_execution id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.live_trade_predictions_execution ALTER COLUMN id SET DEFAULT nextval('public.live_trade_predictions_execution_id_seq'::regclass);


--
-- Name: margin_utilization_log id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.margin_utilization_log ALTER COLUMN id SET DEFAULT nextval('public.margin_utilization_log_id_seq'::regclass);


--
-- Name: market_breadth_3min id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.market_breadth_3min ALTER COLUMN id SET DEFAULT nextval('public.market_breadth_3min_id_seq'::regclass);


--
-- Name: market_depth_3min id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.market_depth_3min ALTER COLUMN id SET DEFAULT nextval('public.market_depth_3min_id_seq'::regclass);


--
-- Name: market_internal_indicators_3m id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.market_internal_indicators_3m ALTER COLUMN id SET DEFAULT nextval('public.market_internal_indicators_3m_id_seq'::regclass);


--
-- Name: market_regime_state id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.market_regime_state ALTER COLUMN id SET DEFAULT nextval('public.market_regime_state_id_seq'::regclass);


--
-- Name: master_trading_feature_table id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.master_trading_feature_table ALTER COLUMN id SET DEFAULT nextval('public.master_trading_feature_table_id_seq'::regclass);


--
-- Name: model_predictions_log id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.model_predictions_log ALTER COLUMN id SET DEFAULT nextval('public.model_predictions_log_id_seq'::regclass);


--
-- Name: model_training_datasets id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.model_training_datasets ALTER COLUMN id SET DEFAULT nextval('public.model_training_datasets_id_seq'::regclass);


--
-- Name: model_versioning_log version_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.model_versioning_log ALTER COLUMN version_id SET DEFAULT nextval('public.model_versioning_log_version_id_seq'::regclass);


--
-- Name: news_and_events id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.news_and_events ALTER COLUMN id SET DEFAULT nextval('public.news_and_events_id_seq'::regclass);


--
-- Name: news_sentiment_feed id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.news_sentiment_feed ALTER COLUMN id SET DEFAULT nextval('public.news_sentiment_feed_id_seq'::regclass);


--
-- Name: nifty_3m_candle id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nifty_3m_candle ALTER COLUMN id SET DEFAULT nextval('public.nifty_3m_candle_id_seq'::regclass);


--
-- Name: nifty_3m_options id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nifty_3m_options ALTER COLUMN id SET DEFAULT nextval('public.nifty_3m_options_id_seq'::regclass);


--
-- Name: nifty_constituent_impact_3min id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nifty_constituent_impact_3min ALTER COLUMN id SET DEFAULT nextval('public.nifty_constituent_impact_3min_id_seq'::regclass);


--
-- Name: nifty_corporate_events event_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nifty_corporate_events ALTER COLUMN event_id SET DEFAULT nextval('public.nifty_corporate_events_event_id_seq'::regclass);


--
-- Name: nifty_daywise_data id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nifty_daywise_data ALTER COLUMN id SET DEFAULT nextval('public.nifty_daywise_data_id_seq'::regclass);


--
-- Name: nifty_direction_signal id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nifty_direction_signal ALTER COLUMN id SET DEFAULT nextval('public.nifty_direction_signal_id_seq'::regclass);


--
-- Name: nifty_futures_data_3min id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nifty_futures_data_3min ALTER COLUMN id SET DEFAULT nextval('public.nifty_futures_data_3min_id_seq'::regclass);


--
-- Name: nifty_market_breadth_3min id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nifty_market_breadth_3min ALTER COLUMN id SET DEFAULT nextval('public.nifty_market_breadth_3min_id_seq'::regclass);


--
-- Name: nifty_metrics_daily id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nifty_metrics_daily ALTER COLUMN id SET DEFAULT nextval('public.nifty_metrics_daily_id_seq'::regclass);


--
-- Name: nifty_sr_actuals id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nifty_sr_actuals ALTER COLUMN id SET DEFAULT nextval('public.nifty_sr_actuals_id_seq'::regclass);


--
-- Name: nifty_sr_predictions id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nifty_sr_predictions ALTER COLUMN id SET DEFAULT nextval('public.nifty_sr_predictions_id_seq'::regclass);


--
-- Name: options_chain_snapshot_3m id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.options_chain_snapshot_3m ALTER COLUMN id SET DEFAULT nextval('public.options_chain_snapshot_3m_id_seq'::regclass);


--
-- Name: pcr_oi_3min id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pcr_oi_3min ALTER COLUMN id SET DEFAULT nextval('public.pcr_oi_3min_id_seq'::regclass);


--
-- Name: portfolio_exposure_tracking id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.portfolio_exposure_tracking ALTER COLUMN id SET DEFAULT nextval('public.portfolio_exposure_tracking_id_seq'::regclass);


--
-- Name: position_sizing_decisions id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.position_sizing_decisions ALTER COLUMN id SET DEFAULT nextval('public.position_sizing_decisions_id_seq'::regclass);


--
-- Name: post_trade_mismatch_analysis mismatch_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.post_trade_mismatch_analysis ALTER COLUMN mismatch_id SET DEFAULT nextval('public.post_trade_mismatch_analysis_mismatch_id_seq'::regclass);


--
-- Name: pre_market_sentiment id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pre_market_sentiment ALTER COLUMN id SET DEFAULT nextval('public.pre_market_sentiment_id_seq'::regclass);


--
-- Name: pre_trade_analysis analysis_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pre_trade_analysis ALTER COLUMN analysis_id SET DEFAULT nextval('public.pre_trade_analysis_analysis_id_seq'::regclass);


--
-- Name: prediction_error_analysis id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.prediction_error_analysis ALTER COLUMN id SET DEFAULT nextval('public.prediction_error_analysis_id_seq'::regclass);


--
-- Name: prediction_failure_analysis id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.prediction_failure_analysis ALTER COLUMN id SET DEFAULT nextval('public.prediction_failure_analysis_id_seq'::regclass);


--
-- Name: prediction_performance id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.prediction_performance ALTER COLUMN id SET DEFAULT nextval('public.prediction_performance_id_seq'::regclass);


--
-- Name: retraining_schedule id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.retraining_schedule ALTER COLUMN id SET DEFAULT nextval('public.retraining_schedule_id_seq'::regclass);


--
-- Name: risk_management_config config_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.risk_management_config ALTER COLUMN config_id SET DEFAULT nextval('public.risk_management_config_config_id_seq'::regclass);


--
-- Name: sector_strength_3min id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sector_strength_3min ALTER COLUMN id SET DEFAULT nextval('public.sector_strength_3min_id_seq'::regclass);


--
-- Name: sectoral_indices_3min id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sectoral_indices_3min ALTER COLUMN id SET DEFAULT nextval('public.sectoral_indices_3min_id_seq'::regclass);


--
-- Name: slippage_and_execution_quality id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.slippage_and_execution_quality ALTER COLUMN id SET DEFAULT nextval('public.slippage_and_execution_quality_id_seq'::regclass);


--
-- Name: stoploss_target_tracker id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stoploss_target_tracker ALTER COLUMN id SET DEFAULT nextval('public.stoploss_target_tracker_id_seq'::regclass);


--
-- Name: strategy_master strategy_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.strategy_master ALTER COLUMN strategy_id SET DEFAULT nextval('public.strategy_master_strategy_id_seq'::regclass);


--
-- Name: subscription_and_billing subscription_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.subscription_and_billing ALTER COLUMN subscription_id SET DEFAULT nextval('public.subscription_and_billing_subscription_id_seq'::regclass);


--
-- Name: system_health_logs id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.system_health_logs ALTER COLUMN id SET DEFAULT nextval('public.system_health_logs_id_seq'::regclass);


--
-- Name: top_gainers_3min id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.top_gainers_3min ALTER COLUMN id SET DEFAULT nextval('public.top_gainers_3min_id_seq'::regclass);


--
-- Name: top_losers_3min id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.top_losers_3min ALTER COLUMN id SET DEFAULT nextval('public.top_losers_3min_id_seq'::regclass);


--
-- Name: trade_execution_log trade_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.trade_execution_log ALTER COLUMN trade_id SET DEFAULT nextval('public.trade_execution_log_trade_id_seq'::regclass);


--
-- Name: trade_mistake_journal id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.trade_mistake_journal ALTER COLUMN id SET DEFAULT nextval('public.trade_mistake_journal_id_seq'::regclass);


--
-- Name: trading_account_master account_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.trading_account_master ALTER COLUMN account_id SET DEFAULT nextval('public.trading_account_master_account_id_seq'::regclass);


--
-- Name: trading_knowledge_library id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.trading_knowledge_library ALTER COLUMN id SET DEFAULT nextval('public.trading_knowledge_library_id_seq'::regclass);


--
-- Name: twitter_sentiment_nifty id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.twitter_sentiment_nifty ALTER COLUMN id SET DEFAULT nextval('public.twitter_sentiment_nifty_id_seq'::regclass);


--
-- Name: user_broker_tokens id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_broker_tokens ALTER COLUMN id SET DEFAULT nextval('public.user_broker_tokens_id_seq'::regclass);


--
-- Name: user_daily_trading_pnl_ledger ledger_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_daily_trading_pnl_ledger ALTER COLUMN ledger_id SET DEFAULT nextval('public.user_daily_trading_pnl_ledger_ledger_id_seq'::regclass);


--
-- Name: user_level_trade_log trade_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_level_trade_log ALTER COLUMN trade_id SET DEFAULT nextval('public.user_level_trade_log_trade_id_seq'::regclass);


--
-- Name: user_master user_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_master ALTER COLUMN user_id SET DEFAULT nextval('public.user_master_user_id_seq'::regclass);


--
-- Name: user_risk_profiles id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_risk_profiles ALTER COLUMN id SET DEFAULT nextval('public.user_risk_profiles_id_seq'::regclass);


--
-- Name: vix_data_3min id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.vix_data_3min ALTER COLUMN id SET DEFAULT nextval('public.vix_data_3min_id_seq'::regclass);


--
-- Name: volatility_regime_classification id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.volatility_regime_classification ALTER COLUMN id SET DEFAULT nextval('public.volatility_regime_classification_id_seq'::regclass);


--
-- Name: api_rate_limit_logs api_rate_limit_logs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.api_rate_limit_logs
    ADD CONSTRAINT api_rate_limit_logs_pkey PRIMARY KEY (id);


--
-- Name: best_time_strategy_tracker best_time_strategy_tracker_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.best_time_strategy_tracker
    ADD CONSTRAINT best_time_strategy_tracker_pkey PRIMARY KEY (tracker_id);


--
-- Name: bond_yield_data bond_yield_data_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bond_yield_data
    ADD CONSTRAINT bond_yield_data_pkey PRIMARY KEY (id);


--
-- Name: broker_orderbook_raw broker_orderbook_raw_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.broker_orderbook_raw
    ADD CONSTRAINT broker_orderbook_raw_pkey PRIMARY KEY (order_id);


--
-- Name: budget_and_macro_events budget_and_macro_events_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.budget_and_macro_events
    ADD CONSTRAINT budget_and_macro_events_pkey PRIMARY KEY (id);


--
-- Name: capital_and_fund_flow capital_and_fund_flow_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.capital_and_fund_flow
    ADD CONSTRAINT capital_and_fund_flow_pkey PRIMARY KEY (entry_id);


--
-- Name: charges_breakdown_per_trade charges_breakdown_per_trade_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.charges_breakdown_per_trade
    ADD CONSTRAINT charges_breakdown_per_trade_pkey PRIMARY KEY (charge_id);


--
-- Name: confidence_score_tracking confidence_score_tracking_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.confidence_score_tracking
    ADD CONSTRAINT confidence_score_tracking_pkey PRIMARY KEY (tracking_id);


--
-- Name: crude_gold_3min crude_gold_3min_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.crude_gold_3min
    ADD CONSTRAINT crude_gold_3min_pkey PRIMARY KEY (id);


--
-- Name: currency_data_3min currency_data_3min_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.currency_data_3min
    ADD CONSTRAINT currency_data_3min_pkey PRIMARY KEY (id);


--
-- Name: drawdown_tracking drawdown_tracking_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.drawdown_tracking
    ADD CONSTRAINT drawdown_tracking_pkey PRIMARY KEY (id);


--
-- Name: execution_playbooks execution_playbooks_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.execution_playbooks
    ADD CONSTRAINT execution_playbooks_pkey PRIMARY KEY (id);


--
-- Name: feature_drift_monitor feature_drift_monitor_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.feature_drift_monitor
    ADD CONSTRAINT feature_drift_monitor_pkey PRIMARY KEY (id);


--
-- Name: feature_importance_log feature_importance_log_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.feature_importance_log
    ADD CONSTRAINT feature_importance_log_pkey PRIMARY KEY (id);


--
-- Name: fii_dii_data_daily fii_dii_data_daily_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.fii_dii_data_daily
    ADD CONSTRAINT fii_dii_data_daily_pkey PRIMARY KEY (id);


--
-- Name: fii_dii_data_daily fii_dii_data_daily_trade_date_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.fii_dii_data_daily
    ADD CONSTRAINT fii_dii_data_daily_trade_date_key UNIQUE (trade_date);


--
-- Name: fii_dii_intraday fii_dii_intraday_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.fii_dii_intraday
    ADD CONSTRAINT fii_dii_intraday_pkey PRIMARY KEY (id);


--
-- Name: fii_dii_intraday fii_dii_intraday_ts_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.fii_dii_intraday
    ADD CONSTRAINT fii_dii_intraday_ts_key UNIQUE (ts);


--
-- Name: gainer_loser_impact_on_nifty gainer_loser_impact_on_nifty_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.gainer_loser_impact_on_nifty
    ADD CONSTRAINT gainer_loser_impact_on_nifty_pkey PRIMARY KEY (id);


--
-- Name: global_indices_3min global_indices_3min_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.global_indices_3min
    ADD CONSTRAINT global_indices_3min_pkey PRIMARY KEY (id);


--
-- Name: global_market_3m global_market_3m_candle_time_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.global_market_3m
    ADD CONSTRAINT global_market_3m_candle_time_key UNIQUE (candle_time);


--
-- Name: global_market_3m global_market_3m_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.global_market_3m
    ADD CONSTRAINT global_market_3m_pkey PRIMARY KEY (id);


--
-- Name: global_market_events global_market_events_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.global_market_events
    ADD CONSTRAINT global_market_events_pkey PRIMARY KEY (event_id);


--
-- Name: instrument_master instrument_master_instrument_token_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.instrument_master
    ADD CONSTRAINT instrument_master_instrument_token_key UNIQUE (instrument_token);


--
-- Name: instrument_master instrument_master_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.instrument_master
    ADD CONSTRAINT instrument_master_pkey PRIMARY KEY (instrument_id);


--
-- Name: liquidity_and_orderflow_3m liquidity_and_orderflow_3m_candle_time_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.liquidity_and_orderflow_3m
    ADD CONSTRAINT liquidity_and_orderflow_3m_candle_time_key UNIQUE (candle_time);


--
-- Name: liquidity_and_orderflow_3m liquidity_and_orderflow_3m_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.liquidity_and_orderflow_3m
    ADD CONSTRAINT liquidity_and_orderflow_3m_pkey PRIMARY KEY (id);


--
-- Name: live_trade_predictions_execution live_trade_predictions_execution_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.live_trade_predictions_execution
    ADD CONSTRAINT live_trade_predictions_execution_pkey PRIMARY KEY (id);


--
-- Name: margin_utilization_log margin_utilization_log_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.margin_utilization_log
    ADD CONSTRAINT margin_utilization_log_pkey PRIMARY KEY (id);


--
-- Name: market_breadth_3min market_breadth_3min_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.market_breadth_3min
    ADD CONSTRAINT market_breadth_3min_pkey PRIMARY KEY (id);


--
-- Name: market_breadth_3min market_breadth_3min_ts_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.market_breadth_3min
    ADD CONSTRAINT market_breadth_3min_ts_key UNIQUE (ts);


--
-- Name: market_depth_3min market_depth_3min_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.market_depth_3min
    ADD CONSTRAINT market_depth_3min_pkey PRIMARY KEY (id);


--
-- Name: market_internal_indicators_3m market_internal_indicators_3m_candle_time_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.market_internal_indicators_3m
    ADD CONSTRAINT market_internal_indicators_3m_candle_time_key UNIQUE (candle_time);


--
-- Name: market_internal_indicators_3m market_internal_indicators_3m_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.market_internal_indicators_3m
    ADD CONSTRAINT market_internal_indicators_3m_pkey PRIMARY KEY (id);


--
-- Name: market_regime_state market_regime_state_candle_time_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.market_regime_state
    ADD CONSTRAINT market_regime_state_candle_time_key UNIQUE (candle_time);


--
-- Name: market_regime_state market_regime_state_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.market_regime_state
    ADD CONSTRAINT market_regime_state_pkey PRIMARY KEY (id);


--
-- Name: master_trading_feature_table master_trading_feature_table_candle_time_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.master_trading_feature_table
    ADD CONSTRAINT master_trading_feature_table_candle_time_key UNIQUE (candle_time);


--
-- Name: master_trading_feature_table master_trading_feature_table_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.master_trading_feature_table
    ADD CONSTRAINT master_trading_feature_table_pkey PRIMARY KEY (id);


--
-- Name: model_predictions_log model_predictions_log_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.model_predictions_log
    ADD CONSTRAINT model_predictions_log_pkey PRIMARY KEY (id);


--
-- Name: model_training_datasets model_training_datasets_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.model_training_datasets
    ADD CONSTRAINT model_training_datasets_pkey PRIMARY KEY (id);


--
-- Name: model_versioning_log model_versioning_log_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.model_versioning_log
    ADD CONSTRAINT model_versioning_log_pkey PRIMARY KEY (version_id);


--
-- Name: model_versioning_log model_versioning_log_version_name_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.model_versioning_log
    ADD CONSTRAINT model_versioning_log_version_name_key UNIQUE (version_name);


--
-- Name: news_and_events news_and_events_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.news_and_events
    ADD CONSTRAINT news_and_events_pkey PRIMARY KEY (id);


--
-- Name: news_sentiment_feed news_sentiment_feed_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.news_sentiment_feed
    ADD CONSTRAINT news_sentiment_feed_pkey PRIMARY KEY (id);


--
-- Name: nifty_3m_candle nifty_3m_candle_candle_time_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nifty_3m_candle
    ADD CONSTRAINT nifty_3m_candle_candle_time_key UNIQUE (candle_time);


--
-- Name: nifty_3m_candle nifty_3m_candle_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nifty_3m_candle
    ADD CONSTRAINT nifty_3m_candle_pkey PRIMARY KEY (id);


--
-- Name: nifty_3m_options nifty_3m_options_candle_time_strike_price_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nifty_3m_options
    ADD CONSTRAINT nifty_3m_options_candle_time_strike_price_key UNIQUE (candle_time, strike_price);


--
-- Name: nifty_3m_options nifty_3m_options_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nifty_3m_options
    ADD CONSTRAINT nifty_3m_options_pkey PRIMARY KEY (id);


--
-- Name: nifty_constituent_impact_3min nifty_constituent_impact_3min_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nifty_constituent_impact_3min
    ADD CONSTRAINT nifty_constituent_impact_3min_pkey PRIMARY KEY (id);


--
-- Name: nifty_corporate_events nifty_corporate_events_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nifty_corporate_events
    ADD CONSTRAINT nifty_corporate_events_pkey PRIMARY KEY (event_id);


--
-- Name: nifty_daywise_data nifty_daywise_data_candle_date_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nifty_daywise_data
    ADD CONSTRAINT nifty_daywise_data_candle_date_key UNIQUE (candle_date);


--
-- Name: nifty_daywise_data nifty_daywise_data_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nifty_daywise_data
    ADD CONSTRAINT nifty_daywise_data_pkey PRIMARY KEY (id);


--
-- Name: nifty_direction_signal nifty_direction_signal_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nifty_direction_signal
    ADD CONSTRAINT nifty_direction_signal_pkey PRIMARY KEY (id);


--
-- Name: nifty_direction_signal nifty_direction_signal_ts_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nifty_direction_signal
    ADD CONSTRAINT nifty_direction_signal_ts_key UNIQUE (ts);


--
-- Name: nifty_futures_data_3min nifty_futures_data_3min_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nifty_futures_data_3min
    ADD CONSTRAINT nifty_futures_data_3min_pkey PRIMARY KEY (id);


--
-- Name: nifty_futures_data_3min nifty_futures_data_3min_ts_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nifty_futures_data_3min
    ADD CONSTRAINT nifty_futures_data_3min_ts_key UNIQUE (ts);


--
-- Name: nifty_market_breadth_3min nifty_market_breadth_3min_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nifty_market_breadth_3min
    ADD CONSTRAINT nifty_market_breadth_3min_pkey PRIMARY KEY (id);


--
-- Name: nifty_market_breadth_3min nifty_market_breadth_3min_ts_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nifty_market_breadth_3min
    ADD CONSTRAINT nifty_market_breadth_3min_ts_key UNIQUE (ts);


--
-- Name: nifty_metrics_daily nifty_metrics_daily_date_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nifty_metrics_daily
    ADD CONSTRAINT nifty_metrics_daily_date_key UNIQUE (date);


--
-- Name: nifty_metrics_daily nifty_metrics_daily_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nifty_metrics_daily
    ADD CONSTRAINT nifty_metrics_daily_pkey PRIMARY KEY (id);


--
-- Name: nifty_sr_actuals nifty_sr_actuals_date_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nifty_sr_actuals
    ADD CONSTRAINT nifty_sr_actuals_date_key UNIQUE (date);


--
-- Name: nifty_sr_actuals nifty_sr_actuals_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nifty_sr_actuals
    ADD CONSTRAINT nifty_sr_actuals_pkey PRIMARY KEY (id);


--
-- Name: nifty_sr_predictions nifty_sr_predictions_date_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nifty_sr_predictions
    ADD CONSTRAINT nifty_sr_predictions_date_key UNIQUE (date);


--
-- Name: nifty_sr_predictions nifty_sr_predictions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nifty_sr_predictions
    ADD CONSTRAINT nifty_sr_predictions_pkey PRIMARY KEY (id);


--
-- Name: options_chain_snapshot_3m options_chain_snapshot_3m_candle_time_strike_price_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.options_chain_snapshot_3m
    ADD CONSTRAINT options_chain_snapshot_3m_candle_time_strike_price_key UNIQUE (candle_time, strike_price);


--
-- Name: options_chain_snapshot_3m options_chain_snapshot_3m_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.options_chain_snapshot_3m
    ADD CONSTRAINT options_chain_snapshot_3m_pkey PRIMARY KEY (id);


--
-- Name: pcr_oi_3min pcr_oi_3min_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pcr_oi_3min
    ADD CONSTRAINT pcr_oi_3min_pkey PRIMARY KEY (id);


--
-- Name: pcr_oi_3min pcr_oi_3min_ts_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pcr_oi_3min
    ADD CONSTRAINT pcr_oi_3min_ts_key UNIQUE (ts);


--
-- Name: portfolio_exposure_tracking portfolio_exposure_tracking_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.portfolio_exposure_tracking
    ADD CONSTRAINT portfolio_exposure_tracking_pkey PRIMARY KEY (id);


--
-- Name: position_sizing_decisions position_sizing_decisions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.position_sizing_decisions
    ADD CONSTRAINT position_sizing_decisions_pkey PRIMARY KEY (id);


--
-- Name: post_trade_mismatch_analysis post_trade_mismatch_analysis_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.post_trade_mismatch_analysis
    ADD CONSTRAINT post_trade_mismatch_analysis_pkey PRIMARY KEY (mismatch_id);


--
-- Name: pre_market_sentiment pre_market_sentiment_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pre_market_sentiment
    ADD CONSTRAINT pre_market_sentiment_pkey PRIMARY KEY (id);


--
-- Name: pre_market_sentiment pre_market_sentiment_trade_date_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pre_market_sentiment
    ADD CONSTRAINT pre_market_sentiment_trade_date_key UNIQUE (trade_date);


--
-- Name: pre_trade_analysis pre_trade_analysis_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pre_trade_analysis
    ADD CONSTRAINT pre_trade_analysis_pkey PRIMARY KEY (analysis_id);


--
-- Name: prediction_error_analysis prediction_error_analysis_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.prediction_error_analysis
    ADD CONSTRAINT prediction_error_analysis_pkey PRIMARY KEY (id);


--
-- Name: prediction_failure_analysis prediction_failure_analysis_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.prediction_failure_analysis
    ADD CONSTRAINT prediction_failure_analysis_pkey PRIMARY KEY (id);


--
-- Name: prediction_performance prediction_performance_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.prediction_performance
    ADD CONSTRAINT prediction_performance_pkey PRIMARY KEY (id);


--
-- Name: retraining_schedule retraining_schedule_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.retraining_schedule
    ADD CONSTRAINT retraining_schedule_pkey PRIMARY KEY (id);


--
-- Name: risk_management_config risk_management_config_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.risk_management_config
    ADD CONSTRAINT risk_management_config_pkey PRIMARY KEY (config_id);


--
-- Name: risk_management_config risk_management_config_rule_name_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.risk_management_config
    ADD CONSTRAINT risk_management_config_rule_name_key UNIQUE (rule_name);


--
-- Name: sector_strength_3min sector_strength_3min_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sector_strength_3min
    ADD CONSTRAINT sector_strength_3min_pkey PRIMARY KEY (id);


--
-- Name: sectoral_indices_3min sectoral_indices_3min_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sectoral_indices_3min
    ADD CONSTRAINT sectoral_indices_3min_pkey PRIMARY KEY (id);


--
-- Name: slippage_and_execution_quality slippage_and_execution_quality_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.slippage_and_execution_quality
    ADD CONSTRAINT slippage_and_execution_quality_pkey PRIMARY KEY (id);


--
-- Name: stoploss_target_tracker stoploss_target_tracker_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stoploss_target_tracker
    ADD CONSTRAINT stoploss_target_tracker_pkey PRIMARY KEY (id);


--
-- Name: strategy_master strategy_master_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.strategy_master
    ADD CONSTRAINT strategy_master_pkey PRIMARY KEY (strategy_id);


--
-- Name: strategy_master strategy_master_strategy_name_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.strategy_master
    ADD CONSTRAINT strategy_master_strategy_name_key UNIQUE (strategy_name);


--
-- Name: strategy_performance_summary strategy_performance_summary_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.strategy_performance_summary
    ADD CONSTRAINT strategy_performance_summary_pkey PRIMARY KEY (strategy_id);


--
-- Name: subscription_and_billing subscription_and_billing_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.subscription_and_billing
    ADD CONSTRAINT subscription_and_billing_pkey PRIMARY KEY (subscription_id);


--
-- Name: system_health_logs system_health_logs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.system_health_logs
    ADD CONSTRAINT system_health_logs_pkey PRIMARY KEY (id);


--
-- Name: top_gainers_3min top_gainers_3min_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.top_gainers_3min
    ADD CONSTRAINT top_gainers_3min_pkey PRIMARY KEY (id);


--
-- Name: top_losers_3min top_losers_3min_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.top_losers_3min
    ADD CONSTRAINT top_losers_3min_pkey PRIMARY KEY (id);


--
-- Name: trade_execution_log trade_execution_log_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.trade_execution_log
    ADD CONSTRAINT trade_execution_log_pkey PRIMARY KEY (trade_id);


--
-- Name: trade_mistake_journal trade_mistake_journal_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.trade_mistake_journal
    ADD CONSTRAINT trade_mistake_journal_pkey PRIMARY KEY (id);


--
-- Name: trading_account_master trading_account_master_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.trading_account_master
    ADD CONSTRAINT trading_account_master_pkey PRIMARY KEY (account_id);


--
-- Name: trading_calendar trading_calendar_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.trading_calendar
    ADD CONSTRAINT trading_calendar_pkey PRIMARY KEY (trade_date);


--
-- Name: trading_knowledge_library trading_knowledge_library_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.trading_knowledge_library
    ADD CONSTRAINT trading_knowledge_library_pkey PRIMARY KEY (id);


--
-- Name: twitter_sentiment_nifty twitter_sentiment_nifty_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.twitter_sentiment_nifty
    ADD CONSTRAINT twitter_sentiment_nifty_pkey PRIMARY KEY (id);


--
-- Name: user_broker_tokens user_broker_tokens_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_broker_tokens
    ADD CONSTRAINT user_broker_tokens_pkey PRIMARY KEY (id);


--
-- Name: user_daily_trading_pnl_ledger user_daily_trading_pnl_ledger_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_daily_trading_pnl_ledger
    ADD CONSTRAINT user_daily_trading_pnl_ledger_pkey PRIMARY KEY (ledger_id);


--
-- Name: user_daily_trading_pnl_ledger user_daily_trading_pnl_ledger_user_id_trade_date_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_daily_trading_pnl_ledger
    ADD CONSTRAINT user_daily_trading_pnl_ledger_user_id_trade_date_key UNIQUE (user_id, trade_date);


--
-- Name: user_level_trade_log user_level_trade_log_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_level_trade_log
    ADD CONSTRAINT user_level_trade_log_pkey PRIMARY KEY (trade_id);


--
-- Name: user_master user_master_email_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_master
    ADD CONSTRAINT user_master_email_key UNIQUE (email);


--
-- Name: user_master user_master_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_master
    ADD CONSTRAINT user_master_pkey PRIMARY KEY (user_id);


--
-- Name: user_risk_profiles user_risk_profiles_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_risk_profiles
    ADD CONSTRAINT user_risk_profiles_pkey PRIMARY KEY (id);


--
-- Name: user_risk_profiles user_risk_profiles_user_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_risk_profiles
    ADD CONSTRAINT user_risk_profiles_user_id_key UNIQUE (user_id);


--
-- Name: vix_data_3min vix_data_3min_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.vix_data_3min
    ADD CONSTRAINT vix_data_3min_pkey PRIMARY KEY (id);


--
-- Name: vix_data_3min vix_data_3min_ts_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.vix_data_3min
    ADD CONSTRAINT vix_data_3min_ts_key UNIQUE (ts);


--
-- Name: volatility_regime_classification volatility_regime_classification_candle_time_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.volatility_regime_classification
    ADD CONSTRAINT volatility_regime_classification_candle_time_key UNIQUE (candle_time);


--
-- Name: volatility_regime_classification volatility_regime_classification_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.volatility_regime_classification
    ADD CONSTRAINT volatility_regime_classification_pkey PRIMARY KEY (id);


--
-- Name: idx_api_rate_limit_ts; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_api_rate_limit_ts ON public.api_rate_limit_logs USING btree (ts DESC);


--
-- Name: idx_best_time_slot; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_best_time_slot ON public.best_time_strategy_tracker USING btree (time_slot, market_condition);


--
-- Name: idx_bond_yield_country; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_bond_yield_country ON public.bond_yield_data USING btree (country);


--
-- Name: idx_bond_yield_ts; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_bond_yield_ts ON public.bond_yield_data USING btree (ts DESC);


--
-- Name: idx_broker_orderbook_symbol; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_broker_orderbook_symbol ON public.broker_orderbook_raw USING btree (symbol);


--
-- Name: idx_broker_orderbook_time; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_broker_orderbook_time ON public.broker_orderbook_raw USING btree (order_time DESC);


--
-- Name: idx_budget_macro_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_budget_macro_date ON public.budget_and_macro_events USING btree (event_date DESC);


--
-- Name: idx_charges_trade; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_charges_trade ON public.charges_breakdown_per_trade USING btree (trade_id);


--
-- Name: idx_confidence_tracking_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_confidence_tracking_date ON public.confidence_score_tracking USING btree (trade_date);


--
-- Name: idx_constituent_impact_symbol; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_constituent_impact_symbol ON public.nifty_constituent_impact_3min USING btree (symbol);


--
-- Name: idx_constituent_impact_ts; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_constituent_impact_ts ON public.nifty_constituent_impact_3min USING btree (ts DESC);


--
-- Name: idx_corp_events_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_corp_events_date ON public.nifty_corporate_events USING btree (event_date);


--
-- Name: idx_corp_events_symbol; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_corp_events_symbol ON public.nifty_corporate_events USING btree (symbol);


--
-- Name: idx_corp_events_symbol_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_corp_events_symbol_date ON public.nifty_corporate_events USING btree (symbol, event_date);


--
-- Name: idx_corp_events_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_corp_events_type ON public.nifty_corporate_events USING btree (event_type);


--
-- Name: idx_crude_gold_instrument; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_crude_gold_instrument ON public.crude_gold_3min USING btree (instrument);


--
-- Name: idx_crude_gold_ts; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_crude_gold_ts ON public.crude_gold_3min USING btree (ts DESC);


--
-- Name: idx_currency_data_pair; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_currency_data_pair ON public.currency_data_3min USING btree (pair);


--
-- Name: idx_currency_data_ts; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_currency_data_ts ON public.currency_data_3min USING btree (ts DESC);


--
-- Name: idx_daily_ledger_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_daily_ledger_date ON public.user_daily_trading_pnl_ledger USING btree (trade_date DESC);


--
-- Name: idx_daily_ledger_user; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_daily_ledger_user ON public.user_daily_trading_pnl_ledger USING btree (user_id);


--
-- Name: idx_direction_signal_ts; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_direction_signal_ts ON public.nifty_direction_signal USING btree (ts DESC);


--
-- Name: idx_drawdown_ts; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_drawdown_ts ON public.drawdown_tracking USING btree (ts DESC);


--
-- Name: idx_drawdown_user; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_drawdown_user ON public.drawdown_tracking USING btree (user_id);


--
-- Name: idx_error_analysis_model; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_error_analysis_model ON public.prediction_error_analysis USING btree (model_version);


--
-- Name: idx_error_analysis_retrain; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_error_analysis_retrain ON public.prediction_error_analysis USING btree (model_retrain_required);


--
-- Name: idx_error_analysis_trade; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_error_analysis_trade ON public.prediction_error_analysis USING btree (trade_id);


--
-- Name: idx_failure_analysis_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_failure_analysis_date ON public.prediction_failure_analysis USING btree (prediction_date DESC);


--
-- Name: idx_failure_analysis_quality; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_failure_analysis_quality ON public.prediction_failure_analysis USING btree (analysis_quality_score DESC);


--
-- Name: idx_failure_analysis_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_failure_analysis_type ON public.prediction_failure_analysis USING btree (failure_type);


--
-- Name: idx_feature_drift_flag; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_feature_drift_flag ON public.feature_drift_monitor USING btree (drift_flag);


--
-- Name: idx_feature_drift_time; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_feature_drift_time ON public.feature_drift_monitor USING btree (candle_time DESC);


--
-- Name: idx_feature_importance_model; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_feature_importance_model ON public.feature_importance_log USING btree (model_version);


--
-- Name: idx_fii_dii_daily_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_fii_dii_daily_date ON public.fii_dii_data_daily USING btree (trade_date DESC);


--
-- Name: idx_fii_dii_intraday_ts; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_fii_dii_intraday_ts ON public.fii_dii_intraday USING btree (ts DESC);


--
-- Name: idx_fund_flow_time; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_fund_flow_time ON public.capital_and_fund_flow USING btree (entry_time DESC);


--
-- Name: idx_fund_flow_user; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_fund_flow_user ON public.capital_and_fund_flow USING btree (user_id);


--
-- Name: idx_futures_data_ts; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_futures_data_ts ON public.nifty_futures_data_3min USING btree (ts DESC);


--
-- Name: idx_gainer_loser_impact_ts; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_gainer_loser_impact_ts ON public.gainer_loser_impact_on_nifty USING btree (ts DESC);


--
-- Name: idx_global_events_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_global_events_date ON public.global_market_events USING btree (event_date);


--
-- Name: idx_global_indices_name; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_global_indices_name ON public.global_indices_3min USING btree (index_name);


--
-- Name: idx_global_indices_ts; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_global_indices_ts ON public.global_indices_3min USING btree (ts DESC);


--
-- Name: idx_global_market_3m_time; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_global_market_3m_time ON public.global_market_3m USING btree (candle_time DESC);


--
-- Name: idx_instrument_expiry; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_instrument_expiry ON public.instrument_master USING btree (expiry_date);


--
-- Name: idx_instrument_symbol; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_instrument_symbol ON public.instrument_master USING btree (symbol);


--
-- Name: idx_instrument_token; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_instrument_token ON public.instrument_master USING btree (instrument_token);


--
-- Name: idx_instrument_tradingsymbol; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_instrument_tradingsymbol ON public.instrument_master USING btree (tradingsymbol);


--
-- Name: idx_instrument_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_instrument_type ON public.instrument_master USING btree (instrument_type);


--
-- Name: idx_liquidity_orderflow_time; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_liquidity_orderflow_time ON public.liquidity_and_orderflow_3m USING btree (candle_time DESC);


--
-- Name: idx_live_predictions_model; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_live_predictions_model ON public.live_trade_predictions_execution USING btree (model_version);


--
-- Name: idx_live_predictions_time; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_live_predictions_time ON public.live_trade_predictions_execution USING btree (prediction_time DESC);


--
-- Name: idx_margin_log_ts; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_margin_log_ts ON public.margin_utilization_log USING btree (ts DESC);


--
-- Name: idx_margin_log_user; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_margin_log_user ON public.margin_utilization_log USING btree (user_id);


--
-- Name: idx_market_breadth_ts; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_market_breadth_ts ON public.market_breadth_3min USING btree (ts DESC);


--
-- Name: idx_market_depth_symbol; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_market_depth_symbol ON public.market_depth_3min USING btree (symbol);


--
-- Name: idx_market_depth_ts; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_market_depth_ts ON public.market_depth_3min USING btree (ts DESC);


--
-- Name: idx_market_internal_time; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_market_internal_time ON public.market_internal_indicators_3m USING btree (candle_time DESC);


--
-- Name: idx_market_regime_label; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_market_regime_label ON public.market_regime_state USING btree (regime_label);


--
-- Name: idx_market_regime_time; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_market_regime_time ON public.market_regime_state USING btree (candle_time DESC);


--
-- Name: idx_master_feature_outcome; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_master_feature_outcome ON public.master_trading_feature_table USING btree (trade_outcome);


--
-- Name: idx_master_feature_retrain; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_master_feature_retrain ON public.master_trading_feature_table USING btree (retrain_trigger);


--
-- Name: idx_master_feature_signal; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_master_feature_signal ON public.master_trading_feature_table USING btree (signal_direction);


--
-- Name: idx_master_feature_time; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_master_feature_time ON public.master_trading_feature_table USING btree (candle_time DESC);


--
-- Name: idx_master_features_event_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_master_features_event_date ON public.master_trading_feature_table USING btree (days_to_next_corporate_event);


--
-- Name: idx_master_features_liquidity; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_master_features_liquidity ON public.master_trading_feature_table USING btree (liquidity_quality_score) WHERE (liquidity_quality_score IS NOT NULL);


--
-- Name: idx_master_features_max_pain; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_master_features_max_pain ON public.master_trading_feature_table USING btree (max_pain_strike);


--
-- Name: idx_master_features_resistance; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_master_features_resistance ON public.master_trading_feature_table USING btree (nearest_resistance_level) WHERE (nearest_resistance_level IS NOT NULL);


--
-- Name: idx_master_features_sentiment; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_master_features_sentiment ON public.master_trading_feature_table USING btree (market_sentiment_composite);


--
-- Name: idx_master_features_signal; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_master_features_signal ON public.master_trading_feature_table USING btree (signal_confidence) WHERE (signal_confidence IS NOT NULL);


--
-- Name: idx_master_features_support; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_master_features_support ON public.master_trading_feature_table USING btree (nearest_support_level) WHERE (nearest_support_level IS NOT NULL);


--
-- Name: idx_master_features_trend; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_master_features_trend ON public.master_trading_feature_table USING btree (trend_strength_score) WHERE (trend_strength_score IS NOT NULL);


--
-- Name: idx_master_features_vwap; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_master_features_vwap ON public.master_trading_feature_table USING btree (volume_weighted_average_price) WHERE (volume_weighted_average_price IS NOT NULL);


--
-- Name: idx_master_gap_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_master_gap_type ON public.master_trading_feature_table USING btree (gap_type);


--
-- Name: idx_master_pivot_position; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_master_pivot_position ON public.master_trading_feature_table USING btree (price_position_vs_pivot);


--
-- Name: idx_master_signal_strength; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_master_signal_strength ON public.master_trading_feature_table USING btree (signal_strength_composite);


--
-- Name: idx_master_sma_crossover; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_master_sma_crossover ON public.master_trading_feature_table USING btree (sma_8_21_crossover);


--
-- Name: idx_metrics_daily_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_metrics_daily_date ON public.nifty_metrics_daily USING btree (date DESC);


--
-- Name: idx_metrics_daily_volatility; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_metrics_daily_volatility ON public.nifty_metrics_daily USING btree (volatility_pct DESC);


--
-- Name: idx_model_version_active; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_model_version_active ON public.model_versioning_log USING btree (is_active);


--
-- Name: idx_news_events_impact; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_news_events_impact ON public.news_and_events USING btree (impact_level);


--
-- Name: idx_news_events_time; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_news_events_time ON public.news_and_events USING btree (event_time DESC);


--
-- Name: idx_news_sentiment_impact; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_news_sentiment_impact ON public.news_sentiment_feed USING btree (impact_level);


--
-- Name: idx_news_sentiment_ts; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_news_sentiment_ts ON public.news_sentiment_feed USING btree (ts DESC);


--
-- Name: idx_nifty_3m_candle_day; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_nifty_3m_candle_day ON public.nifty_3m_candle USING btree (day_of_week);


--
-- Name: idx_nifty_3m_candle_time; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_nifty_3m_candle_time ON public.nifty_3m_candle USING btree (candle_time DESC);


--
-- Name: idx_nifty_3m_options_strike; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_nifty_3m_options_strike ON public.nifty_3m_options USING btree (strike_price);


--
-- Name: idx_nifty_3m_options_time; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_nifty_3m_options_time ON public.nifty_3m_options USING btree (candle_time DESC);


--
-- Name: idx_nifty_actuals_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_nifty_actuals_date ON public.nifty_sr_actuals USING btree (date DESC);


--
-- Name: idx_nifty_actuals_range; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_nifty_actuals_range ON public.nifty_sr_actuals USING btree (daily_range DESC);


--
-- Name: idx_nifty_breadth_ts; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_nifty_breadth_ts ON public.nifty_market_breadth_3min USING btree (ts DESC);


--
-- Name: idx_nifty_daywise_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_nifty_daywise_date ON public.nifty_daywise_data USING btree (candle_date DESC);


--
-- Name: idx_nifty_predictions_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_nifty_predictions_created ON public.nifty_sr_predictions USING btree (created_at DESC);


--
-- Name: idx_nifty_predictions_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_nifty_predictions_date ON public.nifty_sr_predictions USING btree (date DESC);


--
-- Name: idx_options_chain_strike; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_options_chain_strike ON public.options_chain_snapshot_3m USING btree (strike_price);


--
-- Name: idx_options_chain_time; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_options_chain_time ON public.options_chain_snapshot_3m USING btree (candle_time DESC);


--
-- Name: idx_pcr_oi_ts; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_pcr_oi_ts ON public.pcr_oi_3min USING btree (ts DESC);


--
-- Name: idx_portfolio_exposure_ts; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_portfolio_exposure_ts ON public.portfolio_exposure_tracking USING btree ("timestamp" DESC);


--
-- Name: idx_position_sizing_time; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_position_sizing_time ON public.position_sizing_decisions USING btree (decision_time DESC);


--
-- Name: idx_post_mismatch_trade; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_post_mismatch_trade ON public.post_trade_mismatch_analysis USING btree (trade_id);


--
-- Name: idx_post_mismatch_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_post_mismatch_type ON public.post_trade_mismatch_analysis USING btree (mismatch_type);


--
-- Name: idx_pre_market_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_pre_market_date ON public.pre_market_sentiment USING btree (trade_date DESC);


--
-- Name: idx_pre_trade_signal; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_pre_trade_signal ON public.pre_trade_analysis USING btree (trade_signal);


--
-- Name: idx_pre_trade_time; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_pre_trade_time ON public.pre_trade_analysis USING btree (analysis_time);


--
-- Name: idx_prediction_perf_accuracy; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_prediction_perf_accuracy ON public.prediction_performance USING btree (overall_accuracy_pct DESC);


--
-- Name: idx_prediction_perf_dates; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_prediction_perf_dates ON public.prediction_performance USING btree (prediction_date DESC, actual_date DESC);


--
-- Name: idx_prediction_perf_llm; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_prediction_perf_llm ON public.prediction_performance USING btree (has_llm_analysis, llm_provider);


--
-- Name: idx_predictions_log_symbol; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_predictions_log_symbol ON public.model_predictions_log USING btree (symbol);


--
-- Name: idx_predictions_log_ts; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_predictions_log_ts ON public.model_predictions_log USING btree (ts DESC);


--
-- Name: idx_sector_strength_sector; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_sector_strength_sector ON public.sector_strength_3min USING btree (sector);


--
-- Name: idx_sector_strength_ts; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_sector_strength_ts ON public.sector_strength_3min USING btree (ts DESC);


--
-- Name: idx_sectoral_indices_sector; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_sectoral_indices_sector ON public.sectoral_indices_3min USING btree (sector_name);


--
-- Name: idx_sectoral_indices_ts; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_sectoral_indices_ts ON public.sectoral_indices_3min USING btree (ts DESC);


--
-- Name: idx_sl_target_trade; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_sl_target_trade ON public.stoploss_target_tracker USING btree (trade_id);


--
-- Name: idx_slippage_exec_time; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_slippage_exec_time ON public.slippage_and_execution_quality USING btree (execution_time DESC);


--
-- Name: idx_strategy_active; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_strategy_active ON public.strategy_master USING btree (is_active);


--
-- Name: idx_strategy_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_strategy_type ON public.strategy_master USING btree (strategy_type);


--
-- Name: idx_subscription_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_subscription_status ON public.subscription_and_billing USING btree (payment_status);


--
-- Name: idx_subscription_user; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_subscription_user ON public.subscription_and_billing USING btree (user_id);


--
-- Name: idx_system_health_component; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_system_health_component ON public.system_health_logs USING btree (component);


--
-- Name: idx_system_health_ts; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_system_health_ts ON public.system_health_logs USING btree (ts DESC);


--
-- Name: idx_top_gainers_symbol; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_top_gainers_symbol ON public.top_gainers_3min USING btree (symbol);


--
-- Name: idx_top_gainers_ts; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_top_gainers_ts ON public.top_gainers_3min USING btree (ts DESC);


--
-- Name: idx_top_losers_symbol; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_top_losers_symbol ON public.top_losers_3min USING btree (symbol);


--
-- Name: idx_top_losers_ts; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_top_losers_ts ON public.top_losers_3min USING btree (ts DESC);


--
-- Name: idx_trade_execution_strategy; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_trade_execution_strategy ON public.trade_execution_log USING btree (strategy_id);


--
-- Name: idx_trade_execution_time; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_trade_execution_time ON public.trade_execution_log USING btree (trade_time DESC);


--
-- Name: idx_trading_account_broker; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_trading_account_broker ON public.trading_account_master USING btree (broker_name);


--
-- Name: idx_trading_account_user; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_trading_account_user ON public.trading_account_master USING btree (user_id);


--
-- Name: idx_trading_calendar_expiry; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_trading_calendar_expiry ON public.trading_calendar USING btree (is_expiry_day);


--
-- Name: idx_trading_calendar_is_trading; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_trading_calendar_is_trading ON public.trading_calendar USING btree (is_trading_day);


--
-- Name: idx_twitter_sentiment_ts; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_twitter_sentiment_ts ON public.twitter_sentiment_nifty USING btree (ts DESC);


--
-- Name: idx_user_broker_tokens_user; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_user_broker_tokens_user ON public.user_broker_tokens USING btree (user_id);


--
-- Name: idx_user_master_email; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_user_master_email ON public.user_master USING btree (email);


--
-- Name: idx_user_master_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_user_master_status ON public.user_master USING btree (user_status);


--
-- Name: idx_user_trade_log_time; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_user_trade_log_time ON public.user_level_trade_log USING btree (trade_time DESC);


--
-- Name: idx_user_trade_log_user; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_user_trade_log_user ON public.user_level_trade_log USING btree (user_id);


--
-- Name: idx_vix_data_ts; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_vix_data_ts ON public.vix_data_3min USING btree (ts DESC);


--
-- Name: idx_vol_regime_flag; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_vol_regime_flag ON public.volatility_regime_classification USING btree (regime_change_flag);


--
-- Name: idx_vol_regime_time; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX IF NOT EXISTS idx_vol_regime_time ON public.volatility_regime_classification USING btree (candle_time DESC);


--
-- Name: master_trading_feature_table trg_calculate_master_features; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_calculate_master_features BEFORE INSERT OR UPDATE ON public.master_trading_feature_table FOR EACH ROW EXECUTE FUNCTION public.calculate_master_features();


--
-- Name: nifty_corporate_events trigger_update_corporate_events_timestamp; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trigger_update_corporate_events_timestamp BEFORE UPDATE ON public.nifty_corporate_events FOR EACH ROW EXECUTE FUNCTION public.update_corporate_events_timestamp();


--
-- Name: broker_orderbook_raw update_broker_orderbook_timestamp; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER update_broker_orderbook_timestamp BEFORE UPDATE ON public.broker_orderbook_raw FOR EACH ROW EXECUTE FUNCTION public.update_updated_at_column();


--
-- Name: user_daily_trading_pnl_ledger update_daily_ledger_timestamp; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER update_daily_ledger_timestamp BEFORE UPDATE ON public.user_daily_trading_pnl_ledger FOR EACH ROW EXECUTE FUNCTION public.update_updated_at_column();


--
-- Name: live_trade_predictions_execution update_live_predictions_timestamp; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER update_live_predictions_timestamp BEFORE UPDATE ON public.live_trade_predictions_execution FOR EACH ROW EXECUTE FUNCTION public.update_updated_at_column();


--
-- Name: strategy_master update_strategy_master_timestamp; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER update_strategy_master_timestamp BEFORE UPDATE ON public.strategy_master FOR EACH ROW EXECUTE FUNCTION public.update_updated_at_column();


--
-- Name: trade_execution_log update_trade_execution_timestamp; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER update_trade_execution_timestamp BEFORE UPDATE ON public.trade_execution_log FOR EACH ROW EXECUTE FUNCTION public.update_updated_at_column();


--
-- Name: trading_account_master update_trading_account_timestamp; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER update_trading_account_timestamp BEFORE UPDATE ON public.trading_account_master FOR EACH ROW EXECUTE FUNCTION public.update_updated_at_column();


--
-- Name: user_master update_user_master_timestamp; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER update_user_master_timestamp BEFORE UPDATE ON public.user_master FOR EACH ROW EXECUTE FUNCTION public.update_updated_at_column();


--
-- Name: user_level_trade_log update_user_trade_log_timestamp; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER update_user_trade_log_timestamp BEFORE UPDATE ON public.user_level_trade_log FOR EACH ROW EXECUTE FUNCTION public.update_updated_at_column();


--
-- Name: capital_and_fund_flow capital_and_fund_flow_account_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.capital_and_fund_flow
    ADD CONSTRAINT capital_and_fund_flow_account_id_fkey FOREIGN KEY (account_id) REFERENCES public.trading_account_master(account_id);


--
-- Name: capital_and_fund_flow capital_and_fund_flow_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.capital_and_fund_flow
    ADD CONSTRAINT capital_and_fund_flow_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.user_master(user_id);


--
-- Name: charges_breakdown_per_trade charges_breakdown_per_trade_trade_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.charges_breakdown_per_trade
    ADD CONSTRAINT charges_breakdown_per_trade_trade_id_fkey FOREIGN KEY (trade_id) REFERENCES public.user_level_trade_log(trade_id);


--
-- Name: charges_breakdown_per_trade charges_breakdown_per_trade_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.charges_breakdown_per_trade
    ADD CONSTRAINT charges_breakdown_per_trade_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.user_master(user_id);


--
-- Name: drawdown_tracking drawdown_tracking_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.drawdown_tracking
    ADD CONSTRAINT drawdown_tracking_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.user_master(user_id);


--
-- Name: live_trade_predictions_execution live_trade_predictions_execution_model_version_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.live_trade_predictions_execution
    ADD CONSTRAINT live_trade_predictions_execution_model_version_fkey FOREIGN KEY (model_version) REFERENCES public.model_versioning_log(version_name);


--
-- Name: margin_utilization_log margin_utilization_log_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.margin_utilization_log
    ADD CONSTRAINT margin_utilization_log_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.user_master(user_id);


--
-- Name: post_trade_mismatch_analysis post_trade_mismatch_analysis_pre_trade_analysis_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.post_trade_mismatch_analysis
    ADD CONSTRAINT post_trade_mismatch_analysis_pre_trade_analysis_id_fkey FOREIGN KEY (pre_trade_analysis_id) REFERENCES public.pre_trade_analysis(analysis_id);


--
-- Name: prediction_error_analysis prediction_error_analysis_trade_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.prediction_error_analysis
    ADD CONSTRAINT prediction_error_analysis_trade_id_fkey FOREIGN KEY (trade_id) REFERENCES public.trade_execution_log(trade_id);


--
-- Name: prediction_failure_analysis prediction_failure_analysis_performance_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.prediction_failure_analysis
    ADD CONSTRAINT prediction_failure_analysis_performance_id_fkey FOREIGN KEY (performance_id) REFERENCES public.prediction_performance(id) ON DELETE CASCADE;


--
-- Name: stoploss_target_tracker stoploss_target_tracker_trade_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stoploss_target_tracker
    ADD CONSTRAINT stoploss_target_tracker_trade_id_fkey FOREIGN KEY (trade_id) REFERENCES public.trade_execution_log(trade_id);


--
-- Name: strategy_performance_summary strategy_performance_summary_strategy_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.strategy_performance_summary
    ADD CONSTRAINT strategy_performance_summary_strategy_id_fkey FOREIGN KEY (strategy_id) REFERENCES public.strategy_master(strategy_id);


--
-- Name: subscription_and_billing subscription_and_billing_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.subscription_and_billing
    ADD CONSTRAINT subscription_and_billing_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.user_master(user_id) ON DELETE CASCADE;


--
-- Name: trade_execution_log trade_execution_log_strategy_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.trade_execution_log
    ADD CONSTRAINT trade_execution_log_strategy_id_fkey FOREIGN KEY (strategy_id) REFERENCES public.strategy_master(strategy_id);


--
-- Name: trade_mistake_journal trade_mistake_journal_trade_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.trade_mistake_journal
    ADD CONSTRAINT trade_mistake_journal_trade_id_fkey FOREIGN KEY (trade_id) REFERENCES public.trade_execution_log(trade_id);


--
-- Name: trading_account_master trading_account_master_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.trading_account_master
    ADD CONSTRAINT trading_account_master_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.user_master(user_id) ON DELETE CASCADE;


--
-- Name: user_broker_tokens user_broker_tokens_account_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_broker_tokens
    ADD CONSTRAINT user_broker_tokens_account_id_fkey FOREIGN KEY (account_id) REFERENCES public.trading_account_master(account_id) ON DELETE CASCADE;


--
-- Name: user_broker_tokens user_broker_tokens_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_broker_tokens
    ADD CONSTRAINT user_broker_tokens_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.user_master(user_id) ON DELETE CASCADE;


--
-- Name: user_daily_trading_pnl_ledger user_daily_trading_pnl_ledger_account_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_daily_trading_pnl_ledger
    ADD CONSTRAINT user_daily_trading_pnl_ledger_account_id_fkey FOREIGN KEY (account_id) REFERENCES public.trading_account_master(account_id);


--
-- Name: user_daily_trading_pnl_ledger user_daily_trading_pnl_ledger_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_daily_trading_pnl_ledger
    ADD CONSTRAINT user_daily_trading_pnl_ledger_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.user_master(user_id);


--
-- Name: user_level_trade_log user_level_trade_log_account_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_level_trade_log
    ADD CONSTRAINT user_level_trade_log_account_id_fkey FOREIGN KEY (account_id) REFERENCES public.trading_account_master(account_id);


--
-- Name: user_level_trade_log user_level_trade_log_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_level_trade_log
    ADD CONSTRAINT user_level_trade_log_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.user_master(user_id);


--
-- Name: user_risk_profiles user_risk_profiles_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_risk_profiles
    ADD CONSTRAINT user_risk_profiles_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.user_master(user_id) ON DELETE CASCADE;


--
-- PostgreSQL database dump complete
--



-- ============================================================================
-- ============================================================================
-- SECTION: MANUAL DATA INSERTION TEMPLATES
-- ============================================================================
-- HOW TO USE: Fill in the VALUES sections with real data
-- 
-- TOTAL TABLES: 75 (+ 8 views)
-- AUTO-POPULATED (by pipelines, needs Zerodha): 47 tables
-- MANUAL ENTRY REQUIRED: 11 tables
-- SYSTEM/AUDIT (auto-filled by system): 17 tables
-- ============================================================================

-- ============================================================================
-- [MANUAL-ONE-TIME] INITIAL SETUP (run ONCE before starting)
-- ============================================================================

-- TABLE: user_master      [MANUAL-ONE-TIME]
-- PURPOSE: Your trading user account
INSERT INTO user_master (user_name, email, mobile_number, user_status, risk_profile, default_capital, max_drawdown_limit, is_algo_enabled, is_paper_trading)
VALUES 
    ('Your Full Name', 'your@email.com', '9999999999', 'ACTIVE', 'MODERATE', 500000.00, 10.00, TRUE, TRUE)
ON CONFLICT (email) DO NOTHING;

-- TABLE: trading_account_master  [MANUAL-ONE-TIME]
-- PURPOSE: Zerodha broker account details
INSERT INTO trading_account_master (user_id, account_name, broker_name, broker_client_id, api_key, account_type, default_capital, is_active)
VALUES 
    (1, 'Zerodha Main Account', 'ZERODHA', 'YOUR_ZERODHA_CLIENT_ID', 'YOUR_API_KEY', 'TRADING', 500000.00, TRUE)
ON CONFLICT DO NOTHING;

-- TABLE: user_risk_profiles  [MANUAL-ONE-TIME, update MONTHLY]
-- PURPOSE: Risk management rules per user
INSERT INTO user_risk_profiles (user_id, risk_level, max_capital, max_risk_per_trade_pct, max_drawdown_allowed, max_open_positions, risk_score)
VALUES 
    (1, 'MODERATE', 500000.00, 2.00, 10.00, 5, 50)
ON CONFLICT (user_id) DO UPDATE 
    SET max_capital = EXCLUDED.max_capital,
        updated_at = NOW();

-- TABLE: risk_management_config  [MANUAL-ONE-TIME, update MONTHLY]
-- PURPOSE: Global risk rules
INSERT INTO risk_management_config (user_id, rule_name, max_risk_per_trade_percent, max_daily_loss_percent, max_open_positions, min_confidence_to_trade, min_r_r_ratio)
VALUES 
    (1, 'Default Rules', 2.00, 5.00, 5, 70.00, 1.5)
ON CONFLICT DO NOTHING;

-- TABLE: strategy_master  [MANUAL-ONE-TIME]
-- PURPOSE: Active trading strategies
-- Note: 5 strategies are pre-loaded. Add custom ones here:
-- INSERT INTO strategy_master (strategy_name, strategy_type, description, instrument, min_confidence_threshold, is_active)
-- VALUES ('My Custom Strategy', 'INTRADAY', 'Description', 'NIFTY', 70.00, TRUE);

-- TABLE: instrument_master  [MANUAL-ONE-TIME, update MONTHLY]
-- PURPOSE: NIFTY futures and options instrument tokens from Zerodha
-- This is AUTO-POPULATED when you run: python pipelines/historical_data_pipeline.py --load-instruments
-- Manual override example:
-- INSERT INTO instrument_master (instrument_token, tradingsymbol, name, exchange, instrument_type, lot_size, tick_size)
-- VALUES (256265, 'NIFTY BANK', 'NIFTY BANK', 'NSE', 'INDEX', 75, 0.05);

-- TABLE: trading_knowledge_library  [MANUAL-ONE-TIME, add as you learn]  
-- PURPOSE: Store trading rules, lessons learned, market wisdom
-- INSERT INTO trading_knowledge_library (category, title, content, applicability, confidence_level, source)
-- VALUES ('RISK', 'Never risk more than 2% per trade', 'Rule content...', 'ALL', 'HIGH', 'Manual');

-- TABLE: execution_playbooks  [MANUAL-ONE-TIME]
-- PURPOSE: Predefined execution rules per strategy
-- AUTO-GENERATED after 30 sessions of backtesting

-- ============================================================================
-- [MANUAL-DAILY] Fill EVERY TRADING DAY before 9:15 AM
-- ============================================================================

-- TABLE: trading_calendar  [MANUAL-DAILY for holidays / MONTHLY for full month]
-- PURPOSE: Mark trading days, holidays, expiry days
-- Fill entire month at once at the start of each month:
/*
INSERT INTO trading_calendar (trade_date, is_trading_day, is_holiday, is_expiry_day, expiry_type, market_open_time, market_close_time, pre_open_start, pre_open_end, holiday_name)
VALUES 
    ('2025-01-01', FALSE, TRUE, FALSE, NULL, NULL, NULL, NULL, NULL, 'New Year'),
    ('2025-01-02', TRUE, FALSE, FALSE, NULL, '09:15:00', '15:30:00', '09:00:00', '09:08:00', NULL),
    -- Weekly expiry (every Thursday):
    ('2025-01-02', TRUE, FALSE, TRUE, 'WEEKLY', '09:15:00', '15:30:00', '09:00:00', '09:08:00', NULL),
    -- Monthly expiry (last Thursday of month):
    ('2025-01-30', TRUE, FALSE, TRUE, 'MONTHLY', '09:15:00', '15:30:00', '09:00:00', '09:08:00', NULL)
ON CONFLICT (trade_date) DO UPDATE 
    SET is_holiday = EXCLUDED.is_holiday,
        is_expiry_day = EXCLUDED.is_expiry_day;
*/

-- TABLE: pre_market_sentiment  [MANUAL-DAILY at 9:00 AM]
-- PURPOSE: Daily pre-market conditions (SGX Nifty, global cues)
/*
INSERT INTO pre_market_sentiment (trade_date, sgx_nifty, sgx_return, gap_up_down_points, gap_up_down_percent, pre_open_trend, news_sentiment_score, fii_net_position, dii_net_position, predicted_open_price, predicted_trend)
VALUES 
    (CURRENT_DATE, 24500.00, 0.50, 120.00, 0.49, 'BULLISH', 6.5, -500.00, 800.00, 24450.00, 'UP');
*/

-- TABLE: fii_dii_data_daily  [MANUAL-DAILY after 5 PM, OR auto-fetched]
-- PURPOSE: FII/DII buy/sell data from NSE website
-- Source: https://www.nseindia.com/products-services/institutional-investment-in-securities
/*
INSERT INTO fii_dii_data_daily (trade_date, fii_buy, fii_sell, dii_buy, dii_sell, net_flow)
VALUES 
    (CURRENT_DATE, 5000.00, 4500.00, 3000.00, 2500.00, 1000.00)
ON CONFLICT (trade_date) DO UPDATE
    SET fii_buy = EXCLUDED.fii_buy, fii_sell = EXCLUDED.fii_sell,
        dii_buy = EXCLUDED.dii_buy, dii_sell = EXCLUDED.dii_sell,
        net_flow = EXCLUDED.net_flow;
*/

-- TABLE: nifty_corporate_events  [MANUAL-DAILY or before known events]
-- PURPOSE: Track ex-dividend, earnings, splits that affect NIFTY movement
/*
INSERT INTO nifty_corporate_events (symbol, event_type, event_date, impact, description)
VALUES 
    ('RELIANCE', 'DIVIDEND', '2025-02-10', 'HIGH', 'Quarterly dividend Rs 10/share')
ON CONFLICT DO NOTHING;
*/

-- TABLE: news_and_events  [MANUAL-DAILY or as events occur]
-- PURPOSE: Major news impacting NIFTY for that trading day
/*
INSERT INTO news_and_events (event_time, headline, source, impact_level, related_symbol, sentiment_score)
VALUES 
    (NOW(), 'RBI keeps repo rate unchanged', 'RBI', 'HIGH', 'BANKNIFTY', 0.6);
*/

-- ============================================================================
-- [MANUAL-WEEKLY] Fill every Monday morning or after week ends
-- ============================================================================

-- TABLE: budget_and_macro_events  [MANUAL-WEEKLY or as announced]
-- PURPOSE: Upcoming major economic events (budget, RBI policy, CPI, etc.)
/*
INSERT INTO budget_and_macro_events (event_date, event_name, event_type, impact_level, expected_value, previous_value, consensus_estimate)
VALUES 
    ('2025-03-01', 'RBI MPC Decision', 'MONETARY_POLICY', 'CRITICAL', NULL, 6.50, 6.50),
    ('2025-02-28', 'GDP Q3 Data', 'MACRO_DATA', 'HIGH', NULL, 5.40, 5.80);
*/

-- TABLE: global_market_events  [MANUAL-WEEKLY]
-- PURPOSE: US Fed meetings, global events affecting Indian markets
/*
INSERT INTO global_market_events (event_date, event_name, country, impact_on_india, description)
VALUES 
    ('2025-03-19', 'US Fed Rate Decision', 'USA', 'HIGH', 'FOMC meeting - possible rate cut signal');
*/

-- TABLE: strategy_performance_summary  [MANUAL-WEEKLY review]  
-- PURPOSE: Weekly PnL by strategy (AUTO-generated but validate manually)
-- This is AUTO-POPULATED from trade_execution_log via scheduled jobs

-- ============================================================================
-- [MANUAL-MONTHLY] Fill at start of each month
-- ============================================================================

-- TABLE: subscription_and_billing  [MANUAL-MONTHLY]
-- PURPOSE: Track trading costs, subscriptions (Zerodha, data feeds, etc.)
/*
INSERT INTO subscription_and_billing (user_id, service_name, billing_date, amount, billing_cycle, next_renewal_date, status)
VALUES 
    (1, 'Zerodha Premium', CURRENT_DATE, 999.00, 'MONTHLY', CURRENT_DATE + INTERVAL '1 month', 'ACTIVE'),
    (1, 'NSE Data Feed', CURRENT_DATE, 500.00, 'MONTHLY', CURRENT_DATE + INTERVAL '1 month', 'ACTIVE');
*/

-- TABLE: capital_and_fund_flow  [MANUAL-MONTHLY or as funds change]
-- PURPOSE: Track capital added/withdrawn to trading account
/*
INSERT INTO capital_and_fund_flow (user_id, account_id, transaction_type, amount, notes)
VALUES 
    (1, 1, 'DEPOSIT', 50000.00, 'Monthly top-up'),
    (1, 1, 'PROFIT_WITHDRAWAL', 10000.00, 'Monthly profit withdrawal');
*/

-- ============================================================================
-- [MANUAL-QUARTERLY] Fill once every 3 months
-- ============================================================================

-- TABLE: user_risk_profiles  [REVIEW QUARTERLY]
-- PURPOSE: Adjust risk tolerance based on performance
-- UPDATE user_risk_profiles SET max_risk_per_trade_pct = 2.5 WHERE user_id = 1;

-- ============================================================================
-- [MANUAL-HALF-YEARLY] Fill twice a year (June, December)
-- ============================================================================

-- Review and update strategy_master max_drawdown, confidence thresholds
-- UPDATE strategy_master SET min_confidence_threshold = 75.00 WHERE strategy_name = 'Momentum Breakout';

-- ============================================================================
-- [MANUAL-YEARLY] Fill once a year (January)
-- ============================================================================

-- Populate trading_calendar for entire year
-- Run the calendar population script: python scripts/populate_trading_calendar.py --year 2025

-- ============================================================================
-- TABLE POPULATION SUMMARY
-- ============================================================================
/*
TABLES BY POPULATION METHOD:
============================

[MANUAL-ONE-TIME] (Set up once):
  - user_master
  - trading_account_master  
  - user_risk_profiles (initial)
  - risk_management_config
  - strategy_master (comes pre-seeded with 5 strategies)
  - instrument_master (auto from Zerodha on first run)
  - trading_knowledge_library
  - execution_playbooks (auto-generated after backtesting)

[MANUAL-DAILY] (Every trading day):
  - trading_calendar (monthly batch preferred)
  - pre_market_sentiment  <- CRITICAL for model prediction accuracy
  - fii_dii_data_daily    <- Significant market indicator
  - nifty_corporate_events (when applicable)
  - news_and_events (when significant events)
  
[MANUAL-WEEKLY]:
  - budget_and_macro_events
  - global_market_events

[MANUAL-MONTHLY]:
  - subscription_and_billing
  - capital_and_fund_flow
  - user_risk_profiles (review)

[SEMI-ANNUAL]:
  - strategy_master (review thresholds)

[AUTO - Zerodha Pipeline] (runs automatically after API keys set):
  - nifty_3m_candle (every 3 mins during market)
  - nifty_3m_options (every 3 mins during market)
  - options_chain_snapshot_3m
  - global_market_3m
  - crude_gold_3min
  - currency_data_3min
  - global_indices_3min
  - bond_yield_data
  - vix_data_3min
  - pcr_oi_3min
  - fii_dii_intraday
  - market_breadth_3min
  - market_depth_3min
  - nifty_futures_data_3min
  - sector_strength_3min
  - sectoral_indices_3min
  - nifty_constituent_impact_3min
  - top_gainers_3min
  - top_losers_3min
  - gainer_loser_impact_on_nifty
  - nifty_direction_signal
  - liquidity_and_orderflow_3m
  - market_internal_indicators_3m
  - nifty_market_breadth_3min
  - news_sentiment_feed
  - twitter_sentiment_nifty
  - nifty_daywise_data

[AUTO - Feature Calculators] (runs after candles are inserted):
  - master_trading_feature_table  <- CORE TABLE (333 columns, auto-calculated)
  - market_regime_state
  - volatility_regime_classification

[AUTO - Model Pipeline]:
  - model_training_datasets
  - model_predictions_log
  - model_versioning_log
  - feature_importance_log
  - feature_drift_monitor
  - retraining_schedule
  - live_trade_predictions_execution
  - nifty_direction_signal
  - best_time_strategy_tracker

[AUTO - Trading Pipeline]:
  - pre_trade_analysis
  - trade_execution_log
  - user_level_trade_log
  - charges_breakdown_per_trade
  - slippage_and_execution_quality
  - stoploss_target_tracker
  - margin_utilization_log
  - user_daily_trading_pnl_ledger
  - portfolio_exposure_tracking
  - position_sizing_decisions
  - drawdown_tracking

[AUTO - Analysis/Audit]:
  - prediction_error_analysis
  - post_trade_mismatch_analysis
  - trade_mistake_journal
  - confidence_score_tracking
  - system_health_logs
  - api_rate_limit_logs
  - broker_orderbook_raw
  - strategy_performance_summary

[AUTO - NIFTY Prediction System]:
  - nifty_sr_predictions (auto-fetched at 9:30 AM by daily_nifty_job.py)
  - nifty_sr_actuals (auto-captured at 3:50 PM by daily_nifty_job.py)
  - prediction_performance (auto-calculated)
  - prediction_failure_analysis (auto when accuracy < 70%)
  - nifty_metrics_daily (auto-calculated EOD)

TOTAL: 75 tables
  - Manual required: 11 tables
  - Auto by pipelines: 47 tables
  - System/audit auto: 17 tables
*/

-- ============================================================================
-- END OF SCHEMA - TRADING SYSTEM v1.0
-- ============================================================================
