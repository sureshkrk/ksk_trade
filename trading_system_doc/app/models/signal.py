"""
Signal Model
============
Pydantic schema for a trading signal produced by the signal engine.
"""

from datetime import datetime
from typing import Optional, Literal
from pydantic import BaseModel, Field


class Signal(BaseModel):
    """Trading signal payload."""

    signal: Literal["BUY", "SELL", "HOLD"] = "HOLD"
    confidence: float = Field(default=0.0, ge=0.0, le=100.0)
    tier: str = "RULE_BASED"          # RULE_BASED | ML | ENSEMBLE
    strategy: str = ""
    generated_at: datetime = Field(default_factory=datetime.utcnow)

    # Technical indicator values that produced this signal
    ema9: Optional[float] = None
    ema21: Optional[float] = None
    rsi: Optional[float] = None
    vwap: Optional[float] = None
    atr: Optional[float] = None

    # Risk levels
    stop_loss: Optional[float] = None
    target: Optional[float] = None

    @property
    def is_actionable(self) -> bool:
        return self.signal != "HOLD" and self.confidence >= 62

    def to_dict(self) -> dict:
        return self.model_dump()
