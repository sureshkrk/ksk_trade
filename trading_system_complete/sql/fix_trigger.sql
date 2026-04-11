CREATE OR REPLACE FUNCTION public.calculate_master_features()
RETURNS trigger LANGUAGE plpgsql AS $function$
DECLARE
    v_recent_high NUMERIC(10,2);
    v_recent_low NUMERIC(10,2);
    v_recent_close NUMERIC(10,2);
    v_pivot NUMERIC(10,2);
    v_s1 NUMERIC(10,2);
    v_r1 NUMERIC(10,2);
    v_current_price NUMERIC(10,2);
    v_volume_sum BIGINT;
    v_volume_weighted_sum NUMERIC;
    v_realized_vol NUMERIC(10,4);
    v_avg_atr NUMERIC(10,2);
BEGIN
    -- Support/Resistance from last 20 days
    -- Fixed: split aggregate query from row-level query (mixed aggregates + non-agg was invalid)
    SELECT MAX(high_price), MIN(low_price)
    INTO v_recent_high, v_recent_low
    FROM master_trading_feature_table
    WHERE candle_time >= (NEW.candle_time - INTERVAL '20 days');

    SELECT close_price
    INTO v_recent_close
    FROM master_trading_feature_table
    WHERE candle_time < NEW.candle_time
    ORDER BY candle_time DESC LIMIT 1;

    IF v_recent_high IS NOT NULL AND v_recent_low IS NOT NULL THEN
        v_pivot := (v_recent_high + v_recent_low + COALESCE(v_recent_close, NEW.close_price)) / 3;
        v_s1 := (2 * v_pivot) - v_recent_high;
        v_r1 := (2 * v_pivot) - v_recent_low;
        v_current_price := NEW.close_price;
        NEW.nearest_support_level := v_s1;
        NEW.nearest_resistance_level := v_r1;
        NEW.pivot_point := v_pivot;
        IF v_s1 > 0 THEN
            NEW.distance_to_support_percent := ABS((v_current_price - v_s1) / v_s1) * 100;
        END IF;
        IF v_current_price > 0 THEN
            NEW.distance_to_resistance_percent := ABS((v_r1 - v_current_price) / v_current_price) * 100;
        END IF;
    END IF;

    -- Volume profile metrics
    SELECT SUM(volume), SUM(close_price * volume)
    INTO v_volume_sum, v_volume_weighted_sum
    FROM master_trading_feature_table
    WHERE candle_time >= (NEW.candle_time - INTERVAL '20 days')
      AND volume > 0;
    IF v_volume_sum > 0 AND v_volume_weighted_sum > 0 THEN
        NEW.volume_weighted_average_price := v_volume_weighted_sum / v_volume_sum;
    END IF;

    -- Volatility metrics
    SELECT AVG(close_return::NUMERIC), AVG(atr_14)
    INTO v_realized_vol, v_avg_atr
    FROM master_trading_feature_table
    WHERE candle_time >= (NEW.candle_time - INTERVAL '10 days');

    RETURN NEW;
END;
$function$;
