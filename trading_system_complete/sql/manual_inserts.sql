-- Manual data to populate before running the application

-- 1. Add your user
INSERT INTO user_master (user_name, email, mobile_number, default_capital)
VALUES ('Your Name', 'your@email.com', '9999999999', 500000.00);

-- 2. Add trading account
INSERT INTO trading_account_master (user_id, broker_name, broker_client_id, api_key)
VALUES (1, 'ZERODHA', 'YOUR_CLIENT_ID', 'YOUR_API_KEY');

-- 3. Add risk profile
INSERT INTO user_risk_profiles (user_id, risk_level, max_capital, max_drawdown_allowed)
VALUES (1, 'MODERATE', 500000.00, 10.00);

-- 4. Add strategies
INSERT INTO strategy_master (strategy_name, strategy_type, description, min_confidence_threshold)
VALUES 
('Momentum Breakout', 'INTRADAY', 'Momentum-based breakout strategy', 70.00),
('Mean Reversion', 'INTRADAY', 'Mean reversion in range-bound markets', 65.00);

-- 5. Add risk config
INSERT INTO risk_management_config (rule_name, max_risk_per_trade_percent, max_daily_loss_percent)
VALUES ('Default Rules', 2.00, 5.00);

-- Done! You can now run the application.
