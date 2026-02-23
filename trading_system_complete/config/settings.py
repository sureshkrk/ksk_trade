"""
Configuration Manager for Trading Application
Loads and validates environment variables
"""

import os
from typing import Optional
from pydantic_settings import BaseSettings
from pydantic import Field, validator
from dotenv import load_dotenv

# Load environment variables
load_dotenv()


class DatabaseConfig(BaseSettings):
    """Database configuration"""
    host: str = Field(default="localhost", env="DB_HOST")
    port: int = Field(default=5432, env="DB_PORT")
    name: str = Field(default="trading_db", env="DB_NAME")
    user: str = Field(default="postgres", env="DB_USER")
    password: str = Field(env="DB_PASSWORD")
    
    @property
    def connection_string(self) -> str:
        return f"postgresql://{self.user}:{self.password}@{self.host}:{self.port}/{self.name}"
    
    class Config:
        env_file = ".env"


class ZerodhaConfig(BaseSettings):
    """Zerodha API configuration"""
    api_key: str = Field(env="ZERODHA_API_KEY")
    api_secret: str = Field(env="ZERODHA_API_SECRET")
    user_id: str = Field(env="ZERODHA_USER_ID")
    password: Optional[str] = Field(default=None, env="ZERODHA_PASSWORD")
    totp_secret: Optional[str] = Field(default=None, env="ZERODHA_TOTP_SECRET")
    
    class Config:
        env_file = ".env"


class TradingConfig(BaseSettings):
    """Trading configuration"""
    mode: str = Field(default="PAPER", env="TRADING_MODE")
    default_capital: float = Field(default=500000.0, env="DEFAULT_CAPITAL")
    max_risk_per_trade: float = Field(default=2.0, env="MAX_RISK_PER_TRADE")
    max_daily_loss: float = Field(default=5.0, env="MAX_DAILY_LOSS")
    max_open_positions: int = Field(default=5, env="MAX_OPEN_POSITIONS")
    
    @validator('mode')
    def validate_mode(cls, v):
        if v not in ['PAPER', 'LIVE']:
            raise ValueError('Trading mode must be PAPER or LIVE')
        return v
    
    class Config:
        env_file = ".env"


class DataConfig(BaseSettings):
    """Data pipeline configuration"""
    historical_days: int = Field(default=30, env="HISTORICAL_DAYS")
    real_time_enabled: bool = Field(default=True, env="REAL_TIME_ENABLED")
    data_update_interval: int = Field(default=180, env="DATA_UPDATE_INTERVAL")
    
    class Config:
        env_file = ".env"


class ModelConfig(BaseSettings):
    """ML Model configuration"""
    version: str = Field(default="v1.0", env="MODEL_VERSION")
    confidence_threshold: float = Field(default=0.70, env="MODEL_CONFIDENCE_THRESHOLD")
    enable_auto_trading: bool = Field(default=False, env="ENABLE_AUTO_TRADING")
    
    class Config:
        env_file = ".env"


class LoggingConfig(BaseSettings):
    """Logging configuration"""
    level: str = Field(default="INFO", env="LOG_LEVEL")
    file_path: str = Field(default="logs/trading_app.log", env="LOG_FILE_PATH")
    
    class Config:
        env_file = ".env"


class NotificationConfig(BaseSettings):
    """Notification configuration"""
    # Email
    enable_email: bool = Field(default=False, env="ENABLE_EMAIL_ALERTS")
    email_smtp_host: Optional[str] = Field(default=None, env="EMAIL_SMTP_HOST")
    email_smtp_port: Optional[int] = Field(default=None, env="EMAIL_SMTP_PORT")
    email_from: Optional[str] = Field(default=None, env="EMAIL_FROM")
    email_password: Optional[str] = Field(default=None, env="EMAIL_PASSWORD")
    email_to: Optional[str] = Field(default=None, env="EMAIL_TO")
    
    # Telegram
    enable_telegram: bool = Field(default=False, env="ENABLE_TELEGRAM_ALERTS")
    telegram_bot_token: Optional[str] = Field(default=None, env="TELEGRAM_BOT_TOKEN")
    telegram_chat_id: Optional[str] = Field(default=None, env="TELEGRAM_CHAT_ID")
    
    class Config:
        env_file = ".env"


class SystemConfig(BaseSettings):
    """System configuration"""
    max_workers: int = Field(default=4, env="MAX_WORKERS")
    request_timeout: int = Field(default=30, env="REQUEST_TIMEOUT")
    retry_attempts: int = Field(default=3, env="RETRY_ATTEMPTS")
    rate_limit_calls_per_second: int = Field(default=10, env="RATE_LIMIT_CALLS_PER_SECOND")
    
    class Config:
        env_file = ".env"


class FeatureFlags(BaseSettings):
    """Feature flags"""
    enable_feature_drift: bool = Field(default=True, env="ENABLE_FEATURE_DRIFT_MONITORING")
    enable_auto_retraining: bool = Field(default=False, env="ENABLE_AUTO_RETRAINING")
    enable_paper_trading: bool = Field(default=True, env="ENABLE_PAPER_TRADING")
    enable_live_trading: bool = Field(default=False, env="ENABLE_LIVE_TRADING")
    
    class Config:
        env_file = ".env"


class Config:
    """Main configuration class"""
    def __init__(self):
        self.database = DatabaseConfig()
        self.zerodha = ZerodhaConfig()
        self.trading = TradingConfig()
        self.data = DataConfig()
        self.model = ModelConfig()
        self.logging = LoggingConfig()
        self.notifications = NotificationConfig()
        self.system = SystemConfig()
        self.features = FeatureFlags()
    
    def validate(self) -> bool:
        """Validate all configurations"""
        try:
            # Check required fields
            required_configs = [
                self.database.password,
                self.zerodha.api_key,
                self.zerodha.api_secret,
                self.zerodha.user_id,
            ]
            
            if not all(required_configs):
                raise ValueError("Missing required configuration fields")
            
            # Check database connection string
            if not self.database.connection_string:
                raise ValueError("Invalid database connection string")
            
            return True
        except Exception as e:
            print(f"Configuration validation failed: {e}")
            return False


# Global config instance
config = Config()


if __name__ == "__main__":
    # Test configuration
    print("Testing configuration...")
    print(f"Database: {config.database.connection_string}")
    print(f"Trading Mode: {config.trading.mode}")
    print(f"Model Version: {config.model.version}")
    print(f"Validation: {config.validate()}")
