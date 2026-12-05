from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field

from model import BreakEvenStatus, Direction
from model.enum import Exchange


class DerivativePositionResponse(BaseModel):
    net_position_id: str = Field(description="Saxo NetPositionId (opaque)")
    symbol: str
    description: str
    exchange: Exchange
    asset_type: str
    direction: Direction
    amount: float
    average_open_price: float
    current_price: float
    pnl_points: float
    pnl_account_currency: float
    decimals: int
    stop_prices: List[float]
    break_even_price: float
    status: BreakEvenStatus
    status_reason: Optional[str] = None
    creates_standalone_stop: bool


class DerivativePositionsResponse(BaseModel):
    account_id: str
    account_name: str
    currency: str
    break_even_offset_points: float
    total_pnl: float
    positions: List[DerivativePositionResponse]
    updated_at: datetime


class StopChangeResponse(BaseModel):
    order_id: str
    previous_price: Optional[float] = None
    new_price: float


class BreakEvenResultResponse(BaseModel):
    net_position_id: str
    break_even_price: float
    stop: StopChangeResponse
    standalone_stop_created: bool
