from dataclasses import dataclass, field
from typing import List, Optional, Union

from model.enum import (
    BreakEvenStatus,
    Direction,
    Exchange,
    OpenOrderType,
    OrderDurationType,
    OrderStatus,
)


@dataclass
class Quote:
    bid: float
    ask: float
    market_state: str


@dataclass
class OpenOrder:
    order_id: str
    account_key: str
    uic: int
    asset_type: str
    direction: Direction
    open_order_type: Union[OpenOrderType, str]
    price: float
    amount: float
    status: Union[OrderStatus, str]
    duration_type: Union[OrderDurationType, str]
    expiration: Optional[str] = None
    limit_price: Optional[float] = None


@dataclass
class ProtectiveStop:
    order_id: str
    order_type: OpenOrderType
    price: float
    amount: float
    direction: Direction
    duration_type: Union[OrderDurationType, str]
    expiration: Optional[str] = None
    limit_price: Optional[float] = None


@dataclass
class DerivativePosition:
    net_position_id: str
    uic: int
    asset_type: str
    symbol: str
    description: str
    direction: Direction
    amount: float
    average_open_price: float
    current_price: float
    pnl_account_currency: float
    decimals: int
    exchange: Exchange = Exchange.SAXO
    stops: List[ProtectiveStop] = field(default_factory=list)

    @property
    def pnl_points(self) -> float:
        delta = self.current_price - self.average_open_price
        return delta if self.direction == Direction.BUY else -delta


@dataclass
class PositionRow:
    position: DerivativePosition
    break_even_price: float
    status: BreakEvenStatus
    status_reason: Optional[str]
    creates_standalone_stop: bool


@dataclass
class StopChange:
    order_id: str
    previous_price: Optional[float]
    new_price: float


@dataclass
class BreakEvenResult:
    net_position_id: str
    break_even_price: float
    stop: StopChange
    standalone_stop_created: bool = False
