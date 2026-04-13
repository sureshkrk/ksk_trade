-- ============================================================
-- 15 NEW NIFTY OPTIONS BUYING STRATEGIES
-- Adds strategies with IDs 21-35 to strategy_master
-- All are CE/PE directional BUYING strategies (no naked short)
-- ============================================================

INSERT INTO strategy_master
    (strategy_id, strategy_name, strategy_type, market_condition,
     volatility_regime, trend_requirement, preferred_time_block,
     min_confidence_threshold, avg_win_rate, avg_rr_ratio,
     max_drawdown_percent, optimal_expiry_day, description, parameters, is_active)
VALUES

-- 21: Bull Call Spread
(21, 'Bull Call Spread', 'OPTIONS_BUYING', 'BULLISH',
 'MEDIUM', 'UPTREND', '09:15-11:00',
 62.00, 55.00, 1.80, 15.00, 'WEDNESDAY',
 'ATM CE buy + OTM CE sell to reduce premium cost. Enter on EMA9>EMA21 with RSI 45-65 and rising MACD. Best in medium-volatility bullish trending market.',
 '{"entry_trigger": "EMA9>EMA21 AND RSI>45 AND RSI<65 AND MACD_cross_bullish", "buy_strike": "ATM", "sell_strike": "ATM+100", "qty_ratio": "1:1", "target_profit_pct": 60, "max_loss_pct": 100, "exit_near_expiry_hours": 2}'::jsonb,
 true),

-- 22: Bear Put Spread
(22, 'Bear Put Spread', 'OPTIONS_BUYING', 'BEARISH',
 'MEDIUM', 'DOWNTREND', '09:15-11:00',
 62.00, 54.00, 1.75, 15.00, 'WEDNESDAY',
 'ATM PE buy + OTM PE sell to reduce premium cost. Enter on EMA9<EMA21 with RSI 35-55 and falling MACD. Best in medium-volatility bearish trending market.',
 '{"entry_trigger": "EMA9<EMA21 AND RSI<55 AND RSI>35 AND MACD_cross_bearish", "buy_strike": "ATM", "sell_strike": "ATM-100", "qty_ratio": "1:1", "target_profit_pct": 60, "max_loss_pct": 100, "exit_near_expiry_hours": 2}'::jsonb,
 true),

-- 23: Long Straddle (Pre-Event Volatility Play)
(23, 'Long Straddle Pre-Event', 'OPTIONS_BUYING', 'NEUTRAL',
 'LOW_EXPANDING', 'SIDEWAYS', '09:15-10:00',
 58.00, 48.00, 2.20, 20.00, 'THURSDAY',
 'Buy ATM CE + ATM PE simultaneously before high-impact events (RBI, Budget, FOMC). Profit when NIFTY makes a large move in either direction. Enter only when IV < 15 and macro_event_impact > 50.',
 '{"entry_trigger": "IV_rank<30 AND macro_event_impact>50 AND days_to_expiry>=3", "buy_ce_strike": "ATM", "buy_pe_strike": "ATM", "exit_trigger": "either_leg_profit>40_pct OR total_loss>50_pct", "max_hold_candles": 40}'::jsonb,
 true),

-- 24: Long Strangle (Wide Move Play)
(24, 'Long Strangle Wide Move', 'OPTIONS_BUYING', 'NEUTRAL',
 'LOW_EXPANDING', 'SIDEWAYS', '09:15-10:15',
 55.00, 42.00, 2.50, 18.00, 'THURSDAY',
 'Buy OTM CE + OTM PE (ATM ± 100-150 pts) for budget/election events. Cheaper than straddle, needs bigger move to profit. Enter when IV_rank < 25.',
 '{"entry_trigger": "IV_rank<25 AND macro_event_impact>60 AND days_to_expiry>=2", "ce_strike": "ATM+100", "pe_strike": "ATM-100", "exit_trigger": "either_leg_profit>60_pct OR total_loss>60_pct", "max_hold_candles": 50}'::jsonb,
 true),

-- 25: Resistance Breakout CE Buy
(25, 'Resistance Breakout CE Buy', 'OPTIONS_BUYING', 'BULLISH',
 'MEDIUM_HIGH', 'BREAKOUT', '09:30-12:00',
 65.00, 57.00, 1.90, 12.00, 'WEDNESDAY',
 'Buy CE when NIFTY decisively breaks above key resistance level with above-average volume. Requires price > resistance AND volume > 1.3x average AND ATR expanding. Best on weekly expiry day for gamma leverage.',
 '{"entry_trigger": "price>resistance_level AND volume>1.3x_avg AND ATR_expanding AND RSI>55", "strike": "ATM OR OTM+50", "target_move_pts": 80, "sl_pts": 40, "exit_on_close_below_breakout": true}'::jsonb,
 true),

-- 26: Support Breakdown PE Buy
(26, 'Support Breakdown PE Buy', 'OPTIONS_BUYING', 'BEARISH',
 'MEDIUM_HIGH', 'BREAKDOWN', '09:30-12:00',
 65.00, 56.00, 1.85, 12.00, 'WEDNESDAY',
 'Buy PE when NIFTY breaks below key support level with expanding volume. Requires price < support AND volume > 1.3x average AND momentum negative. Ride the breakdown momentum.',
 '{"entry_trigger": "price<support_level AND volume>1.3x_avg AND ATR_expanding AND RSI<45", "strike": "ATM OR OTM-50", "target_move_pts": 80, "sl_pts": 40, "exit_on_close_above_breakdown": true}'::jsonb,
 true),

-- 27: Gap-Up CE Buy
(27, 'Gap-Up Momentum CE Buy', 'OPTIONS_BUYING', 'STRONG_BULLISH',
 'MEDIUM', 'GAP_UP', '09:15-09:45',
 68.00, 60.00, 2.00, 10.00, 'ANY',
 'Buy CE within first 15 minutes when NIFTY gaps up >0.4% and sustains above gap level. Strong follow-through potential on positive global cues or strong FII buying. Exit if gap fills.',
 '{"entry_trigger": "gap_percentage>0.4 AND gap_type=UP AND is_first_15min AND price>prev_close*1.004", "strike": "ATM OR OTM+50", "exit_trigger": "gap_filled OR candle_close_below_open_gap", "max_hold_candles": 10}'::jsonb,
 true),

-- 28: Gap-Down PE Buy
(28, 'Gap-Down Momentum PE Buy', 'OPTIONS_BUYING', 'STRONG_BEARISH',
 'MEDIUM', 'GAP_DOWN', '09:15-09:45',
 68.00, 59.00, 1.95, 10.00, 'ANY',
 'Buy PE within first 15 minutes when NIFTY gaps down >0.4% and sustains below gap level. Continuation of weakness from global selloff or negative Indian macro data.',
 '{"entry_trigger": "gap_percentage<-0.4 AND gap_type=DOWN AND is_first_15min AND price<prev_close*0.996", "strike": "ATM OR OTM-50", "exit_trigger": "gap_filled OR candle_close_above_open_gap", "max_hold_candles": 10}'::jsonb,
 true),

-- 29: Expiry Day Gamma Scalp
(29, 'Expiry Day 0DTE Options', 'OPTIONS_BUYING', 'TRENDING',
 'HIGH', 'ANY_STRONG', '10:00-14:30',
 70.00, 52.00, 2.60, 25.00, 'THURSDAY',
 'Buy CE or PE on expiry Thursday morning when NIFTY has established a clear direction. 0DTE options have extreme gamma — small moves create large % gains. Only trade when confidence >70 and trend is clear.',
 '{"entry_trigger": "is_expiry AND candle_count>4 AND strong_signal AND confidence>70", "strike": "ATM", "max_premium": 200, "exit_rule": "trail_50pct_of_peak_profit OR time_exit_14:30", "position_size_pct": 50}'::jsonb,
 true),

-- 30: Max Pain Reversal
(30, 'Max Pain Reversal Options', 'OPTIONS_BUYING', 'REVERSAL',
 'MEDIUM', 'COUNTER_TREND', '13:00-15:00',
 60.00, 50.00, 1.70, 12.00, 'THURSDAY',
 'Buy CE when NIFTY is significantly below max pain level near expiry (market makers push price toward max pain). Buy PE when significantly above max pain. Best in last 2 hours of expiry day.',
 '{"entry_trigger": "days_to_expiry<=1 AND abs(price-max_pain)>100pts AND afternoon_session", "ce_trigger": "price<max_pain-100 AND time>13:00", "pe_trigger": "price>max_pain+100 AND time>13:00", "target": "max_pain_level", "exit_time": "15:00"}'::jsonb,
 true),

-- 31: PCR Extreme Reversal CE/PE
(31, 'PCR Extreme Reversal Options', 'OPTIONS_BUYING', 'REVERSAL',
 'MEDIUM', 'COUNTER_TREND', '10:00-14:00',
 62.00, 53.00, 1.80, 12.00, 'ANY',
 'Buy CE when Put-Call Ratio >1.5 (extreme bearishness = contrarian buy). Buy PE when PCR <0.7 (extreme bullishness = contrarian sell). Uses sentiment exhaustion principle.',
 '{"ce_trigger": "put_call_volume_ratio>1.5 AND RSI<40 AND price_at_support", "pe_trigger": "put_call_volume_ratio<0.7 AND RSI>60 AND price_at_resistance", "confirmation": "reversal_candle_pattern", "exit_on_pcr_normalise": true}'::jsonb,
 true),

-- 32: VWAP Retest CE/PE
(32, 'VWAP Retest Options', 'OPTIONS_BUYING', 'TRENDING',
 'LOW_MEDIUM', 'TRENDING', '10:00-13:30',
 63.00, 56.00, 1.85, 11.00, 'ANY',
 'Buy CE when NIFTY retests VWAP from above (pullback to VWAP in uptrend). Buy PE when retests from below (pullback to VWAP in downtrend). High-probability continuation setup after VWAP holds.',
 '{"ce_trigger": "price_near_vwap AND price_above_vwap AND EMA9>EMA21 AND RSI>45 AND previous_candle_close>vwap", "pe_trigger": "price_near_vwap AND price_below_vwap AND EMA9<EMA21 AND RSI<55 AND previous_candle_close<vwap", "vwap_proximity_pts": 15}'::jsonb,
 true),

-- 33: ORB Options (First 15-Min Breakout)
(33, 'Opening Range Breakout Options', 'OPTIONS_BUYING', 'VOLATILE',
 'EXPANDING', 'BREAKOUT', '09:30-10:30',
 65.00, 58.00, 2.00, 13.00, 'ANY',
 'Extended version of ORB: buy CE when price breaks above first-15-min high with volume. Buy PE when breaks below first-15-min low. Uses options leverage for amplified returns on ORB.',
 '{"ce_trigger": "price>opening_range_high AND volume_surge AND time>09:30 AND time<10:30", "pe_trigger": "price<opening_range_low AND volume_surge AND time>09:30 AND time<10:30", "opening_range_candles": 5, "sl": "opposite_side_of_opening_range"}'::jsonb,
 true),

-- 34: IV Crush Post-Event CE/PE
(34, 'Post-Event IV Crush Options', 'OPTIONS_BUYING', 'DIRECTIONAL',
 'DECLINING', 'POST_EVENT', '09:15-10:30',
 66.00, 55.00, 1.90, 14.00, 'ANY',
 'Buy deep ITM CE or PE AFTER high-impact events (not before) when the direction is clear but IV is rapidly declining. Avoid buying before events when IV is inflated. Time entry 10-30 min after event.',
 '{"entry_trigger": "macro_event_happened AND IV_declining AND clear_direction AND unexpected_news_impact<30", "ce_trigger": "event_outcome_bullish AND price_momentum_positive", "pe_trigger": "event_outcome_bearish AND price_momentum_negative", "min_post_event_minutes": 10}'::jsonb,
 true),

-- 35: Supertrend CE/PE
(35, 'Supertrend Directional Options', 'OPTIONS_BUYING', 'TRENDING',
 'MEDIUM', 'TRENDING', '09:45-14:00',
 64.00, 57.00, 1.95, 11.00, 'ANY',
 'Buy CE when Supertrend shows bullish trend (price above supertrend line). Buy PE when Supertrend shows bearish trend. Add RSI and MACD confirmation. Exit on Supertrend flip.',
 '{"ce_trigger": "price>supertrend_value AND supertrend_bullish AND RSI>50 AND EMA9>EMA21", "pe_trigger": "price<supertrend_value AND supertrend_bearish AND RSI<50 AND EMA9<EMA21", "exit_on_supertrend_flip": true, "min_trend_candles": 3}'::jsonb,
 true)

ON CONFLICT (strategy_name) DO UPDATE SET
    description  = EXCLUDED.description,
    parameters   = EXCLUDED.parameters,
    is_active    = EXCLUDED.is_active,
    updated_at   = CURRENT_TIMESTAMP;
