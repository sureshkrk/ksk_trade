"""
Trade Model
===========
Pydantic schema for a paper/live trade record.
"""

from datetime import datetime
from typing import Optional, Literal
from pydantic import BaseModel, Field


class Trade(BaseModel):
    """A single trade record."""

    trade_id: Optional[int] = None
    strategy_name: str = "PAPER_TRADING"
    trade_type: Literal["BUY", "SELL"]
    entry_price: float = Field(..., gt=0)
    exit_price: Optional[float] = None
    quantity: int = Field(..., gt=0)
    stop_loss: Optional[float] = None
    target: Optional[float] = None
    entry_time: datetime = Field(default_factory=datetime.utcnow)
    exit_time: Optional[datetime] = None
    pnl: Optional[float] = None
    status: Literal["OPEN", "CLOSED", "SL_HIT", "TARGET_HIT"] = "OPEN"
    mode: Literal["PAPER", "LIVE"] = "PAPER"

    @property
    def is_open(self) -> bool:
        return self.status == "OPEN"

    @property
    def net_pnl(self) -> float:
        if self.exit_price is None:
            return 0.0
        mult = 1 if self.trade_type == "BUY" else -1
        return mult * (self.exit_price - self.entry_price) * self.quantity
