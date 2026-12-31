import datetime
from dataclasses import dataclass
from decimal import Decimal
from typing import Dict, List, Optional, Union

from model.enum import AssetType, Direction, OrderType
from model.enum_with_get_value import EnumWithGetValue


class UnitTime(EnumWithGetValue):

    D = "daily"
    M5 = "5m"
    M15 = "15m"
    M30 = "30m"
    H1 = "h1"
    H4 = "h4"
    W = "weekly"
    M = "monthly"


class SignalStrength(EnumWithGetValue):

    STRONG = "strong"
    WEAK = "weak"
    MEDIUM = "medium"


class WorkflowDirection(EnumWithGetValue):

    BELOW = "below"
    ABOVE = "above"


class WorkflowLocation(EnumWithGetValue):

    LOWER = "lower"
    HIGHER = "higher"


class WorkflowSignal(EnumWithGetValue):

    BREAKOUT = "breakout"


class IndicatorType(EnumWithGetValue):
    MA7 = "ma7"
    MA50 = "ma50"
    MA200 = "ma200"
    COMBO = "combo"
    BBB = "bbb"
    BBH = "bbh"
    POL = "polarite"
    ZONE = "zone"
    INCLINED = "inclined"


INDICATOR_LABELS: Dict[IndicatorType, str] = {
    IndicatorType.MA7: "MA7",
    IndicatorType.MA50: "MA50",
    IndicatorType.MA200: "MA200",
    IndicatorType.COMBO: "COMBO",
    IndicatorType.BBB: "BBB",
    IndicatorType.BBH: "BBH",
    IndicatorType.POL: "POL (Polarity)",
    IndicatorType.ZONE: "ZONE",
    IndicatorType.INCLINED: "Inclined (ROB/SOH)",
}


@dataclass
class Point:
    x: datetime.datetime
    y: float


class WorkflowElement(EnumWithGetValue):
    CLOSE = "close"
    HIGH = "high"
    LOW = "low"


@dataclass
class LineFormula:

    m: float
    b: float
    first_x: int


class Indicator:
    def __init__(
        self,
        name: Union[str | IndicatorType],
        ut: Union[str | UnitTime],
        value: Optional[float] = None,
        zone_value: Optional[float] = None,
    ):
        self.name = (
            IndicatorType.get_value(name) if isinstance(name, str) else name
        )
        self.ut = UnitTime.get_value(ut) if isinstance(ut, str) else ut
        self.value = float(value) if value is not None else None
        self.zone_value = float(zone_value) if zone_value is not None else None

    def __repr__(self) -> str:
        repr = f"{self.name} {self.ut}"
        if self.value is not None:
            repr += f" {self.value}"
        if self.zone_value is not None:
            repr += f" {self.zone_value}"
        return repr


class IndicatorInclined(Indicator):
    def __init__(
        self,
        name: Union[str | IndicatorType],
        ut: Union[str | UnitTime],
        value: Optional[float] = None,
        zone_value: Optional[float] = None,
        x1: Optional[Point] = None,
        x2: Optional[Point] = None,
    ):
        super().__init__(name, ut, value, zone_value)
        if x1 is not None and x2 is not None and x1.x == x2.x:
            raise ValueError(
                "x1 and x2 must have different dates to define a line"
            )
        self.x1 = x1
        self.x2 = x2


class Close:
    def __init__(
        self,
        direction: Union[str | WorkflowDirection],
        ut: Union[str | UnitTime],
        spread: float,
    ):
        self.direction = (
            WorkflowDirection.get_value(direction)
            if isinstance(direction, str)
            else direction
        )
        self.ut = UnitTime.get_value(ut) if isinstance(ut, str) else ut
        self.spread = float(spread)


@dataclass
class Condition:

    indicator: Indicator
    close: Close
    element: Optional[WorkflowElement] = None


class Trigger:
    def __init__(
        self,
        ut: Union[str | UnitTime],
        signal: Union[str | WorkflowSignal],
        location: Union[str | WorkflowLocation],
        order_direction: Union[str | Direction],
        quantity: float,
    ):
        self.ut = UnitTime.get_value(ut) if isinstance(ut, str) else ut
        self.signal = (
            WorkflowSignal.get_value(signal)
            if isinstance(signal, str)
            else signal
        )
        self.location = (
            WorkflowLocation.get_value(location)
            if isinstance(location, str)
            else location
        )
        self.order_direction = (
            Direction.get_value(order_direction)
            if isinstance(order_direction, str)
            else order_direction
        )
        self.quantity = quantity


@dataclass
class Workflow:
    name: str
    index: str
    cfd: str
    conditions: List[Condition]
    trigger: Trigger
    end_date: Optional[datetime.date] = None
    enable: bool = False
    dry_run: bool = True
    is_us: bool = False
    id: Optional[str] = None


@dataclass
class Candle:
    lower: float
    higher: float
    open: float
    close: float
    ut: UnitTime = UnitTime.D
    date: Optional[datetime.datetime] = None

    def to_dict(self) -> Dict:
        return {
            "lower": self.lower,
            "higher": self.higher,
            "open": self.open,
            "close": self.close,
            "ut": self.ut.value,
            "date": self.date.isoformat() if self.date else None,
        }

    @staticmethod
    def from_dict(data: Dict) -> "Candle":
        # float() coerces DynamoDB's Decimal (or any numeric type) back
        # to a plain float; a no-op for values already stored as float.
        return Candle(
            lower=float(data["lower"]),
            higher=float(data["higher"]),
            open=float(data["open"]),
            close=float(data["close"]),
            ut=UnitTime(data["ut"]),
            date=(
                datetime.datetime.fromisoformat(data["date"])
                if data["date"]
                else None
            ),
        )


@dataclass
class BollingerBands:

    bottom: float
    up: float
    middle: float
    ut: Optional[UnitTime] = None
    date: Optional[datetime.datetime] = None


@dataclass
class ComboSignal:
    price: float
    has_been_triggered: bool
    direction: Direction
    strength: SignalStrength
    details: Dict


@dataclass
class WorkflowOrder:
    """Domain model for a workflow order placement event."""

    id: str
    workflow_id: str
    workflow_name: str
    placed_at: int
    order_code: str
    order_price: Decimal
    order_quantity: Decimal
    order_direction: Direction
    order_type: OrderType
    asset_type: Optional[AssetType] = None
    trigger_close: Optional[Decimal] = None
    execution_context: Optional[str] = None
    ttl: int = 0

    def __post_init__(self):
        """Validate order data after initialization."""
        if self.order_price <= 0:
            raise ValueError("order_price must be positive")
        if self.order_quantity <= 0:
            raise ValueError("order_quantity must be positive")
        if self.ttl > 0 and self.ttl <= self.placed_at:
            raise ValueError("ttl must be greater than placed_at")
