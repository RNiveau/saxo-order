import asyncio
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from typing import Dict, List, Optional, Tuple

import httpx

from client import client_helper
from client.saxo_client import SaxoClient
from model import (
    Account,
    BreakEvenResult,
    BreakEvenStatus,
    DerivativePosition,
    Direction,
    OpenOrder,
    OpenOrderType,
    OrderStatus,
    PositionRow,
    ProtectiveStop,
    Quote,
    StopChange,
)
from utils.configuration import Configuration
from utils.exception import (
    BreakEvenInProgress,
    BreakEvenNotAllowed,
    BreakEvenRejected,
    DerivativesAccountNotConfigured,
    PositionNotFound,
    SaxoException,
)
from utils.logger import Logger

logger = Logger.get_logger("break_even_service")

BROKER_ERRORS = (SaxoException, httpx.HTTPError)
ALREADY_AT_BREAK_EVEN = "already at break-even"
_locks: Dict[str, asyncio.Lock] = {}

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
            direction=order.direction,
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


def closing_price(position: DerivativePosition, quote: Quote) -> float:
    return quote.bid if position.direction == Direction.BUY else quote.ask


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

    async def _break_even_price(self, position: DerivativePosition) -> float:
        detail = await self.client.get_asset_detail(
            position.uic, position.asset_type
        )
        return compute_break_even_price(
            position,
            self.break_even_offset_points,
            tick_size_for(
                detail,
                unrounded_break_even_price(
                    position, self.break_even_offset_points
                ),
            ),
        )

    async def _account_orders(self, account: Account) -> List[OpenOrder]:
        return [
            order
            for order in await self.client.get_open_orders()
            if order.account_key == account.key
        ]

    async def list_positions(
        self,
    ) -> Tuple[str, Account, str, List[PositionRow]]:
        account_id, account, currency = await self.get_derivatives_account()
        positions = await self.client.get_net_positions(account)
        if not positions:
            return account_id, account, currency, []
        open_orders = await self._account_orders(account)
        rows = []
        for position in positions:
            position.stops = select_protective_stops(position, open_orders)
            break_even_price = await self._break_even_price(position)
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

    async def apply_break_even(self, net_position_id: str) -> BreakEvenResult:
        lock = _locks.setdefault(net_position_id, asyncio.Lock())
        if lock.locked():
            raise BreakEvenInProgress("break-even already in progress")
        async with lock:
            try:
                result = await self._apply_break_even(net_position_id)
            except Exception as e:
                logger.warning(
                    f"break-even {net_position_id}: refused or failed, "
                    f"{type(e).__name__}: {e}"
                )
                raise
        logger.info(
            f"break-even {net_position_id}: stop {result.stop.order_id} "
            f"{result.stop.previous_price} -> {result.stop.new_price}, "
            f"standalone={result.standalone_stop_created}"
        )
        return result

    async def _apply_break_even(self, net_position_id: str) -> BreakEvenResult:
        account_id, account, _ = await self.get_derivatives_account()
        positions = await self.client.get_net_positions(account)
        matching = [
            p for p in positions if p.net_position_id == net_position_id
        ]
        if not matching:
            raise PositionNotFound("position no longer open")
        position = matching[0]
        open_orders = await self._account_orders(account)
        position.stops = select_protective_stops(position, open_orders)
        break_even_price = await self._break_even_price(position)
        quote = await self.client.get_quote(position.uic, position.asset_type)
        status, reason = compute_status(
            position, break_even_price, closing_price(position, quote)
        )
        if status == BreakEvenStatus.PROTECTED:
            raise BreakEvenNotAllowed(ALREADY_AT_BREAK_EVEN)
        if status == BreakEvenStatus.NOT_ELIGIBLE:
            raise BreakEvenNotAllowed(reason)
        logger.info(
            f"break-even {position.symbol} ({net_position_id}) on account "
            f"{account_id}: entry {position.average_open_price}, "
            f"stop {[s.price for s in position.stops]} -> {break_even_price}"
        )
        if position.stops:
            stop = await self._move_stop(
                account, position, position.stops[0], break_even_price
            )
            return BreakEvenResult(net_position_id, break_even_price, stop)
        take_profit = select_take_profit(position, open_orders)
        if take_profit is not None:
            stop_id = await self._replace_take_profit(
                account, position, take_profit, break_even_price
            )
            return BreakEvenResult(
                net_position_id,
                break_even_price,
                StopChange(stop_id, None, break_even_price),
            )
        try:
            stop_id = await self.client.set_stop_order(
                account,
                position.uic,
                position.asset_type,
                closing_direction(position),
                position.amount,
                break_even_price,
            )
        except BROKER_ERRORS as e:
            raise BreakEvenRejected(str(e))
        return BreakEvenResult(
            net_position_id,
            break_even_price,
            StopChange(stop_id, None, break_even_price),
            standalone_stop_created=True,
        )

    async def _move_stop(
        self,
        account: Account,
        position: DerivativePosition,
        stop: ProtectiveStop,
        break_even_price: float,
    ) -> StopChange:
        new_limit_price = (
            None
            if stop.limit_price is None
            else float(
                Decimal(str(stop.limit_price))
                + Decimal(str(break_even_price))
                - Decimal(str(stop.price))
            )
        )
        try:
            await self.client.modify_order_price(
                account, position, stop, break_even_price, new_limit_price
            )
        except BROKER_ERRORS as e:
            raise BreakEvenRejected(str(e))
        return StopChange(stop.order_id, stop.price, break_even_price)

    async def _replace_take_profit(
        self,
        account: Account,
        position: DerivativePosition,
        take_profit: OpenOrder,
        break_even_price: float,
    ) -> str:
        try:
            errors = await self.client.cancel_orders(
                account, [take_profit.order_id]
            )
        except BROKER_ERRORS as e:
            raise BreakEvenRejected(f"take-profit cancel failed: {e}")
        if errors.get(take_profit.order_id):
            raise BreakEvenRejected(
                "take-profit cancel failed: " f"{errors[take_profit.order_id]}"
            )
        try:
            limit_id, stop_id = await self.client.set_oco_stop_and_limit(
                account,
                position.uic,
                position.asset_type,
                closing_direction(position),
                position.amount,
                break_even_price,
                take_profit.price,
                take_profit.duration_type,
                take_profit.expiration,
            )
        except BROKER_ERRORS as oco_error:
            await self._recover_take_profit(
                account, position, take_profit, oco_error
            )
            raise BreakEvenRejected(str(oco_error))
        except (KeyError, IndexError) as e:
            logger.error(
                f"break-even {position.net_position_id}: OCO for take-profit "
                f"{take_profit.order_id} at {take_profit.price} accepted but "
                f"its response is unreadable ({e!r}), check orders"
            )
            raise BreakEvenRejected(
                "OCO placed but its response is unreadable, check orders"
            )
        logger.info(
            f"break-even {position.net_position_id}: take-profit "
            f"{take_profit.order_id} replaced by {limit_id} "
            f"(OCO with stop {stop_id})"
        )
        return stop_id

    async def _recover_take_profit(
        self,
        account: Account,
        position: DerivativePosition,
        take_profit: OpenOrder,
        oco_error: Exception,
    ) -> None:
        try:
            orders = await self._account_orders(account)
        except BROKER_ERRORS as e:
            logger.error(
                f"break-even {position.net_position_id}: OCO failed "
                f"({oco_error}) and orders could not be re-read ({e}): "
                f"take-profit {take_profit.order_id} at {take_profit.price} "
                "state unknown"
            )
            raise BreakEvenRejected(
                f"take-profit state unknown ({take_profit.price:g}), "
                f"check orders: {oco_error}"
            )
        if any(
            _is_closing_order(position, order)
            and order.open_order_type == OpenOrderType.LIMIT
            and order.price == take_profit.price
            and order.amount == take_profit.amount
            for order in orders
        ):
            logger.error(
                f"break-even {position.net_position_id}: OCO reported an "
                f"error ({oco_error}) but a take-profit at "
                f"{take_profit.price} is working: not re-placed"
            )
            raise BreakEvenRejected(
                f"OCO may have been placed, check orders: {oco_error}"
            )
        await self._replace_original_take_profit(
            account, position, take_profit, oco_error
        )

    async def _replace_original_take_profit(
        self,
        account: Account,
        position: DerivativePosition,
        take_profit: OpenOrder,
        oco_error: Exception,
    ) -> None:
        try:
            await self.client.set_limit_order(
                account,
                position.uic,
                position.asset_type,
                take_profit.direction,
                take_profit.amount,
                take_profit.price,
                take_profit.duration_type,
                take_profit.expiration,
            )
        except BROKER_ERRORS as e:
            logger.error(
                f"break-even {position.net_position_id}: take-profit "
                f"{take_profit.order_id} at {take_profit.price} lost, OCO "
                f"failed ({oco_error}) and re-place failed ({e})"
            )
            raise BreakEvenRejected(
                f"take-profit lost ({take_profit.price:g}): {oco_error}"
            )
