"""
Configuration Manager for Trading Application
Loads and validates environment variables
"""

import os
from typing import Optional
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, field_validator
from dotenv import load_dotenv

# Load environment variables
load_dotenv()


class SettingsBase(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=False,
        extra="ignore",
        populate_by_name=True,
    )


class DatabaseConfig(SettingsBase):
    """Database configuration"""
    host: str = Field(default="localhost", env="DB_HOST", alias="db_host")
    port: int = Field(default=5432, env="DB_PORT", alias="db_port")
    name: str = Field(default="trading_db", env="DB_NAME", alias="db_name")
    user: str = Field(default="postgres", env="DB_USER", alias="db_user")
    password: str = Field(env="DB_PASSWORD", alias="db_password")
    
    @property
    def connection_string(self) -> str:
        return f"postgresql://{self.user}:{self.password}@{self.host}:{self.port}/{self.name}"


class ZerodhaConfig(SettingsBase):
    """Zerodha API configuration"""
    api_key:      Optional[str] = Field(default=None, env="ZERODHA_API_KEY",    alias="zerodha_api_key")
    api_secret:   Optional[str] = Field(default=None, env="ZERODHA_API_SECRET", alias="zerodha_api_secret")
    user_id:      Optional[str] = Field(default=None, env="ZERODHA_USER_ID",    alias="zerodha_user_id")
    password:     Optional[str] = Field(default=None, env="ZERODHA_PASSWORD",   alias="zerodha_password")
    totp_secret:  Optional[str] = Field(default=None, env="ZERODHA_TOTP_SECRET",alias="zerodha_totp_secret")
    access_token: Optional[str] = Field(default=None, env="ZERODHA_ACCESS_TOKEN",alias="zerodha_access_token")

    # Well-known placeholder values that mean "not configured"
    _PLACEHOLDERS = {
        "your_zerodha_api_key", "your_zerodha_api_secret",
        "your_zerodha_user_id", "your_zerodha_password",
        "your_totp_secret", "", None,
    }

    @property
    def is_configured(self) -> bool:
        """True only when all three required credential fields are real values."""
        return (
            bool(self.api_key)    and self.api_key    not in self._PLACEHOLDERS and
            bool(self.api_secret) and self.api_secret not in self._PLACEHOLDERS and
            bool(self.user_id)    and self.user_id    not in self._PLACEHOLDERS
        )

    @property
    def is_connected(self) -> bool:
        """True when an access_token is stored (valid for today's session)."""
        return self.is_configured and bool(self.access_token)


class TradingConfig(SettingsBase):
    """Trading configuration"""
    mode: str = Field(default="PAPER", env="TRADING_MODE", alias="trading_mode")
    default_capital: float = Field(default=500000.0, env="DEFAULT_CAPITAL", alias="default_capital")
    max_risk_per_trade: float = Field(default=2.0, env="MAX_RISK_PER_TRADE", alias="max_risk_per_trade")
    max_daily_loss: float = Field(default=5.0, env="MAX_DAILY_LOSS", alias="max_daily_loss")
    max_open_positions: int = Field(default=5, env="MAX_OPEN_POSITIONS", alias="max_open_positions")
    
    @field_validator('mode')
    @classmethod
    def validate_mode(cls, v):
        if v not in ['PAPER', 'LIVE']:
            raise ValueError('Trading mode must be PAPER or LIVE')
        return v


class DataConfig(SettingsBase):
    """Data pipeline configuration"""
    historical_days: int = Field(default=30, env="HISTORICAL_DAYS")
    real_time_enabled: bool = Field(default=True, env="REAL_TIME_ENABLED")
    data_update_interval: int = Field(default=180, env="DATA_UPDATE_INTERVAL")


class ModelConfig(SettingsBase):
    """ML Model configuration"""
    version: str = Field(default="v1.0", env="MODEL_VERSION", alias="model_version")
    confidence_threshold: float = Field(default=0.70, env="MODEL_CONFIDENCE_THRESHOLD", alias="model_confidence_threshold")
    enable_auto_trading: bool = Field(default=False, env="ENABLE_AUTO_TRADING", alias="enable_auto_trading")


class LoggingConfig(SettingsBase):
    """Logging configuration"""
    level: str = Field(default="INFO", env="LOG_LEVEL", alias="log_level")
    file_path: str = Field(default="logs/trading_app.log", env="LOG_FILE_PATH", alias="log_file_path")


class NotificationConfig(SettingsBase):
    """Notification configuration"""
    # Email
    enable_email: bool = Field(default=False, env="ENABLE_EMAIL_ALERTS", alias="enable_email_alerts")
    email_smtp_host: Optional[str] = Field(default=None, env="EMAIL_SMTP_HOST", alias="email_smtp_host")
    email_smtp_port: Optional[int] = Field(default=None, env="EMAIL_SMTP_PORT", alias="email_smtp_port")
    email_from: Optional[str] = Field(default=None, env="EMAIL_FROM", alias="email_from")
    email_password: Optional[str] = Field(default=None, env="EMAIL_PASSWORD", alias="email_password")
    email_to: Optional[str] = Field(default=None, env="EMAIL_TO", alias="email_to")
    
    # Telegram
    enable_telegram: bool = Field(default=False, env="ENABLE_TELEGRAM_ALERTS")
    telegram_bot_token: Optional[str] = Field(default=None, env="TELEGRAM_BOT_TOKEN")
    telegram_chat_id: Optional[str] = Field(default=None, env="TELEGRAM_CHAT_ID")


class SystemConfig(SettingsBase):
    """System configuration"""
    max_workers: int = Field(default=4, env="MAX_WORKERS")
    request_timeout: int = Field(default=30, env="REQUEST_TIMEOUT")
    retry_attempts: int = Field(default=3, env="RETRY_ATTEMPTS")
    rate_limit_calls_per_second: int = Field(default=10, env="RATE_LIMIT_CALLS_PER_SECOND")


class FeatureFlags(SettingsBase):
    """Feature flags"""
    enable_feature_drift: bool = Field(default=True, env="ENABLE_FEATURE_DRIFT_MONITORING", alias="enable_feature_drift_monitoring")
    enable_auto_retraining: bool = Field(default=False, env="ENABLE_AUTO_RETRAINING", alias="enable_auto_retraining")
    enable_paper_trading: bool = Field(default=True, env="ENABLE_PAPER_TRADING", alias="enable_paper_trading")
    enable_live_trading: bool = Field(default=False, env="ENABLE_LIVE_TRADING", alias="enable_live_trading")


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
            # Only DB is required to start the app
            if not self.database.password:
                raise ValueError("Missing DB_PASSWORD")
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
