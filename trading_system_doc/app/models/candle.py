"""
Candle Model
============
Pydantic schema for a single OHLCV candle (1-min or 3-min).
Used by the LangGraph state, API responses, and DB inserts.
"""

from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field


class Candle(BaseModel):
    """Single OHLCV candle."""

    candle_time: datetime
    open: float = Field(..., gt=0)
    high: float = Field(..., gt=0)
    low: float = Field(..., gt=0)
    close: float = Field(..., gt=0)
    volume: int = Field(..., ge=0)
    # Optional enrichments
    vwap: Optional[float] = None
    oi: Optional[int] = None          # Open Interest (futures/options)

    @property
    def body(self) -> float:
        """Candle body size."""
        return abs(self.close - self.open)

    @property
    def range(self) -> float:
        """High-Low range."""
        return self.high - self.low

    @property
    def is_bullish(self) -> bool:
        return self.close >= self.open

    def to_dict(self) -> dict:
        return {
            "t": self.candle_time.isoformat(),
            "o": self.open,
            "h": self.high,
            "l": self.low,
            "c": self.close,
            "v": self.volume,
        }


class CandleDB(Candle):
    """Candle as stored in nifty_3m_candle table – includes all 70 cols."""

    nifty_spot: Optional[float] = None
    nifty_future: Optional[float] = None
    # … additional columns are handled as extras in DB inserts
    model_config = {"extra": "allow"}
