"""
Configuration Manager – Trading System New Architecture
Loads and validates all environment variables via Pydantic-Settings.
"""

import os
from typing import Optional
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, field_validator
from dotenv import load_dotenv

load_dotenv()


class _Base(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=False,
        extra="ignore",
        populate_by_name=True,
    )


class DatabaseConfig(_Base):
    host: str = Field(default="localhost", alias="db_host")
    port: int = Field(default=5432, alias="db_port")
    name: str = Field(default="trading_db", alias="db_name")
    user: str = Field(default="postgres", alias="db_user")
    password: str = Field(default="kskraju", alias="db_password")

    @property
    def connection_string(self) -> str:
        return f"postgresql://{self.user}:{self.password}@{self.host}:{self.port}/{self.name}"


class ZerodhaConfig(_Base):
    api_key: Optional[str] = Field(default=None, alias="zerodha_api_key")
    api_secret: Optional[str] = Field(default=None, alias="zerodha_api_secret")
    user_id: Optional[str] = Field(default=None, alias="zerodha_user_id")
    password: Optional[str] = Field(default=None, alias="zerodha_password")
    totp_secret: Optional[str] = Field(default=None, alias="zerodha_totp_secret")
    access_token: Optional[str] = Field(default=None, alias="zerodha_access_token")

    _PLACEHOLDERS = {
        "your_zerodha_api_key", "your_zerodha_api_secret",
        "your_zerodha_user_id", "your_zerodha_password",
        "your_totp_secret", "", None,
    }

    @property
    def is_configured(self) -> bool:
        return (
            bool(self.api_key) and self.api_key not in self._PLACEHOLDERS
            and bool(self.api_secret) and self.api_secret not in self._PLACEHOLDERS
            and bool(self.user_id) and self.user_id not in self._PLACEHOLDERS
        )

    @property
    def is_connected(self) -> bool:
        return self.is_configured and bool(self.access_token)


class TradingConfig(_Base):
    mode: str = Field(default="PAPER", alias="trading_mode")
    default_capital: float = Field(default=500_000.0, alias="default_capital")
    max_risk_per_trade: float = Field(default=2.0, alias="max_risk_per_trade")
    max_daily_loss: float = Field(default=5.0, alias="max_daily_loss")
    max_open_positions: int = Field(default=5, alias="max_open_positions")
    enable_live_trading: bool = Field(default=False, alias="enable_live_trading")

    @field_validator("mode")
    @classmethod
    def validate_mode(cls, v: str) -> str:
        if v.upper() not in ("PAPER", "LIVE"):
            raise ValueError("TRADING_MODE must be PAPER or LIVE")
        return v.upper()


class DataConfig(_Base):
    historical_days: int = Field(default=30, alias="historical_days")
    real_time_enabled: bool = Field(default=True, alias="real_time_enabled")
    data_update_interval: int = Field(default=180, alias="data_update_interval")


class ModelConfig(_Base):
    version: str = Field(default="v1.0", alias="model_version")
    confidence_threshold: float = Field(default=0.70, alias="model_confidence_threshold")
    enable_auto_trading: bool = Field(default=False, alias="enable_auto_trading")


class LoggingConfig(_Base):
    level: str = Field(default="INFO", alias="log_level")
    file_path: str = Field(default="logs/trading.log", alias="log_file_path")


class EmailConfig(_Base):
    enabled: bool = Field(default=False, alias="email_enabled")
    sender: Optional[str] = Field(default=None, alias="email_sender")
    password: Optional[str] = Field(default=None, alias="email_password")
    recipient: Optional[str] = Field(default=None, alias="email_recipient")


class BrowserConfig(_Base):
    headless: bool = Field(default=True, alias="llm_browser_headless")


class AppConfig:
    """Aggregated configuration — use `config.*` everywhere."""

    def __init__(self):
        self.database = DatabaseConfig()
        self.zerodha = ZerodhaConfig()
        self.trading = TradingConfig()
        self.data = DataConfig()
        self.model = ModelConfig()
        self.logging = LoggingConfig()
        self.email = EmailConfig()
        self.browser = BrowserConfig()


# Singleton
config = AppConfig()
