from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from typing import Dict, List, Optional, Tuple

from client import client_helper
from client.saxo_client import SaxoClient
from model import (
    Account,
    BreakEvenStatus,
    DerivativePosition,
    Direction,
    OpenOrder,
    OpenOrderType,
    OrderStatus,
    PositionRow,
    ProtectiveStop,
)
from utils.configuration import Configuration
from utils.exception import DerivativesAccountNotConfigured

PROTECTIVE_STOP_TYPES = frozenset(
    {
        OpenOrderType.STOP,
        OpenOrderType.STOP_IF_TRADED,
        OpenOrderType.STOP_LIMIT,
    }
)


def closing_direction(position: DerivativePosition) -> Direction:
    return (
        Direction.SELL
        if position.direction == Direction.BUY
        else Direction.BUY
    )


def tick_size_for(instrument_detail: Dict, price: float) -> float:
    if instrument_detail.get("TickSizeStopOrder"):
        return float(instrument_detail["TickSizeStopOrder"])
    if instrument_detail.get("TickSizeScheme"):
        return float(
            client_helper.get_tick_size(
                instrument_detail["TickSizeScheme"], price
            )
        )
    return float(instrument_detail["TickSize"])


def unrounded_break_even_price(
    position: DerivativePosition, offset: float
) -> float:
    if position.direction == Direction.BUY:
        return position.average_open_price + offset
    return position.average_open_price - offset


def compute_break_even_price(
    position: DerivativePosition, offset: float, tick_size: float
) -> float:
    entry = Decimal(str(position.average_open_price))
    tick = Decimal(str(tick_size))
    if position.direction == Direction.BUY:
        target = entry + Decimal(str(offset))
        rounding = ROUND_CEILING
    else:
        target = entry - Decimal(str(offset))
        rounding = ROUND_FLOOR
    ticks = (target / tick).to_integral_value(rounding=rounding)
    return float(ticks * tick)


def _is_closing_order(position: DerivativePosition, order: OpenOrder) -> bool:
    return (
        order.status == OrderStatus.WORKING
        and order.uic == position.uic
        and order.asset_type == position.asset_type
        and order.direction == closing_direction(position)
    )


def select_protective_stops(
    position: DerivativePosition, open_orders: List[OpenOrder]
) -> List[ProtectiveStop]:
    return [
        ProtectiveStop(
            order_id=order.order_id,
            order_type=OpenOrderType.get_value(order.open_order_type),
            price=order.price,
            amount=order.amount,
            duration_type=order.duration_type,
            expiration=order.expiration,
            limit_price=order.limit_price,
        )
        for order in open_orders
        if _is_closing_order(position, order)
        and order.open_order_type in PROTECTIVE_STOP_TYPES
    ]


def select_take_profit(
    position: DerivativePosition, open_orders: List[OpenOrder]
) -> Optional[OpenOrder]:
    take_profits = [
        order
        for order in open_orders
        if _is_closing_order(position, order)
        and order.open_order_type == OpenOrderType.LIMIT
        and order.amount == position.amount
    ]
    return take_profits[0] if len(take_profits) == 1 else None


def _is_beyond(
    position: DerivativePosition, price: float, break_even_price: float
) -> bool:
    if position.direction == Direction.BUY:
        return price > break_even_price
    return price < break_even_price


def _is_at_or_beyond(
    position: DerivativePosition, price: float, break_even_price: float
) -> bool:
    if position.direction == Direction.BUY:
        return price >= break_even_price
    return price <= break_even_price


def compute_status(
    position: DerivativePosition,
    break_even_price: float,
    closing_price: float,
) -> Tuple[BreakEvenStatus, Optional[str]]:
    if len(position.stops) > 1:
        return BreakEvenStatus.NOT_ELIGIBLE, "several stops: manage manually"
    if position.stops and position.stops[0].amount != position.amount:
        return (
            BreakEvenStatus.NOT_ELIGIBLE,
            f"stop size ({position.stops[0].amount:g}) differs from "
            f"position size ({position.amount:g})",
        )
    if position.stops and _is_at_or_beyond(
        position, position.stops[0].price, break_even_price
    ):
        return BreakEvenStatus.PROTECTED, None
    if _is_beyond(position, closing_price, break_even_price):
        return BreakEvenStatus.ELIGIBLE, None
    return (
        BreakEvenStatus.NOT_ELIGIBLE,
        f"price not beyond break-even ({break_even_price:g})",
    )


class BreakEvenService:
    def __init__(self, client: SaxoClient, configuration: Configuration):
        self.client = client
        self.configuration = configuration

    @property
    def break_even_offset_points(self) -> float:
        return self.configuration.break_even_offset_points

    async def get_derivatives_account(self) -> Tuple[str, Account, str]:
        account_id = self.configuration.derivatives_account_id
        if account_id is None:
            raise DerivativesAccountNotConfigured(
                "Derivatives account not configured"
            )
        accounts = (await self.client.get_accounts()).get("Data", [])
        matching = [a for a in accounts if a["AccountId"] == account_id]
        if not matching:
            raise DerivativesAccountNotConfigured(
                f"Derivatives account {account_id} not found"
            )
        account = await self.client.get_account(matching[0]["AccountKey"])
        return account_id, account, matching[0].get("Currency", "")

    async def list_positions(
        self,
    ) -> Tuple[str, Account, str, List[PositionRow]]:
        account_id, account, currency = await self.get_derivatives_account()
        positions = await self.client.get_net_positions(account)
        if not positions:
            return account_id, account, currency, []
        open_orders = [
            order
            for order in await self.client.get_open_orders()
            if order.account_key == account.key
        ]
        rows = []
        for position in positions:
            position.stops = select_protective_stops(position, open_orders)
            detail = await self.client.get_asset_detail(
                position.uic, position.asset_type
            )
            break_even_price = compute_break_even_price(
                position,
                self.break_even_offset_points,
                tick_size_for(
                    detail,
                    unrounded_break_even_price(
                        position, self.break_even_offset_points
                    ),
                ),
            )
            status, reason = compute_status(
                position, break_even_price, position.current_price
            )
            rows.append(
                PositionRow(
                    position=position,
                    break_even_price=break_even_price,
                    status=status,
                    status_reason=reason,
                    creates_standalone_stop=not position.stops
                    and select_take_profit(position, open_orders) is None,
                )
            )
        return account_id, account, currency, rows
