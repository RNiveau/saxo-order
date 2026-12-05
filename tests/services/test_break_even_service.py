import asyncio
import logging
from typing import List, Optional
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from client.saxo_client import SaxoClient
from model import (
    Account,
    BreakEvenStatus,
    DerivativePosition,
    Direction,
    OpenOrder,
    OpenOrderType,
    OrderStatus,
    ProtectiveStop,
    Quote,
)
from services.break_even_service import (
    BreakEvenService,
    compute_break_even_price,
    compute_status,
    select_protective_stops,
    select_take_profit,
    tick_size_for,
)
from utils.exception import (
    BreakEvenInProgress,
    BreakEvenNotAllowed,
    BreakEvenRejected,
    DerivativesAccountNotConfigured,
    PositionNotFound,
    SaxoException,
)


def _position(
    direction: Direction = Direction.BUY,
    entry: float = 24150.0,
    current: float = 24238.0,
    amount: float = 2,
    stops: Optional[List[ProtectiveStop]] = None,
) -> DerivativePosition:
    return DerivativePosition(
        net_position_id="211_CfdOnIndex",
        uic=211,
        asset_type="CfdOnIndex",
        symbol="GER40.I",
        description="Germany 40",
        direction=direction,
        amount=amount,
        average_open_price=entry,
        current_price=current,
        pnl_account_currency=0.0,
        decimals=1,
        stops=stops or [],
    )


def _stop(price: float, amount: float = 2) -> ProtectiveStop:
    return ProtectiveStop(
        order_id="5001",
        order_type=OpenOrderType.STOP_IF_TRADED,
        price=price,
        amount=amount,
        direction=Direction.SELL,
        duration_type="GoodTillCancel",
    )


def _order(
    order_id: str,
    open_order_type,
    direction: Direction = Direction.SELL,
    price: float = 24090.0,
    amount: float = 2,
    status=OrderStatus.WORKING,
    uic: int = 211,
    account_key: str = "cfd-key",
) -> OpenOrder:
    return OpenOrder(
        order_id=order_id,
        account_key=account_key,
        uic=uic,
        asset_type="CfdOnIndex",
        direction=direction,
        open_order_type=open_order_type,
        price=price,
        amount=amount,
        status=status,
        duration_type="GoodTillCancel",
    )


class TestBreakEvenPrice:
    @pytest.mark.parametrize(
        "direction, entry, offset, tick, expected",
        [
            (Direction.BUY, 24150.0, 2, 1.0, 24152.0),
            (Direction.SELL, 21020.0, 2, 1.0, 21018.0),
            (Direction.BUY, 24150.3, 2, 0.5, 24152.5),
            (Direction.SELL, 21020.3, 2, 0.5, 21018.0),
            (Direction.BUY, 24150.0, 0, 1.0, 24150.0),
            (Direction.BUY, 1.1, 0.2, 0.1, 1.3),
        ],
    )
    def test_entry_plus_offset_rounded_away_from_entry(
        self, direction, entry, offset, tick, expected
    ):
        position = _position(direction=direction, entry=entry)
        assert compute_break_even_price(position, offset, tick) == expected


class TestTickSize:
    def test_stop_order_tick_size_wins(self):
        detail = {"TickSize": 0.1, "TickSizeStopOrder": 0.5}
        assert tick_size_for(detail, 24150.0) == 0.5

    def test_scheme_element_matching_the_price(self):
        detail = {
            "TickSize": 0.01,
            "TickSizeScheme": {
                "DefaultTickSize": 5.0,
                "Elements": [
                    {"HighPrice": 1000, "TickSize": 0.5},
                    {"HighPrice": 10, "TickSize": 0.01},
                ],
            },
        }
        assert tick_size_for(detail, 8.0) == 0.01
        assert tick_size_for(detail, 500.0) == 0.5
        assert tick_size_for(detail, 5000.0) == 5.0

    def test_plain_tick_size(self):
        assert tick_size_for({"TickSize": 1.0}, 24150.0) == 1.0


class TestSelection:
    def test_protective_stops_are_working_closing_stops_only(self):
        orders = [
            _order("stop", OpenOrderType.STOP_IF_TRADED),
            _order("stop-limit", OpenOrderType.STOP_LIMIT),
            _order(
                "pending-child",
                OpenOrderType.STOP,
                status="NotWorking",
            ),
            _order("same-side", OpenOrderType.STOP, direction=Direction.BUY),
            _order("other-instrument", OpenOrderType.STOP, uic=999),
            _order("trailing", "TrailingStopIfTraded"),
            _order("take-profit", OpenOrderType.LIMIT, price=24400.0),
        ]

        stops = select_protective_stops(_position(), orders)

        assert [s.order_id for s in stops] == ["stop", "stop-limit"]
        assert stops[0].order_type == OpenOrderType.STOP_IF_TRADED

    def test_single_take_profit_of_the_position_size(self):
        take_profit = _order("tp", OpenOrderType.LIMIT, price=24400.0)
        assert select_take_profit(_position(), [take_profit]) is take_profit

    @pytest.mark.parametrize(
        "orders",
        [
            [],
            [
                _order("tp1", OpenOrderType.LIMIT, price=24400.0),
                _order("tp2", OpenOrderType.LIMIT, price=24500.0),
            ],
            [_order("tp", OpenOrderType.LIMIT, price=24400.0, amount=1)],
            [
                _order(
                    "entry",
                    OpenOrderType.LIMIT,
                    direction=Direction.BUY,
                    price=24000.0,
                )
            ],
        ],
        ids=["none", "several", "other-size", "same-side"],
    )
    def test_no_take_profit(self, orders):
        assert select_take_profit(_position(), orders) is None


class TestStatus:
    def test_long_beyond_break_even_is_eligible(self):
        position = _position(stops=[_stop(24090.0)])
        assert compute_status(position, 24152.0, 24238.0) == (
            BreakEvenStatus.ELIGIBLE,
            None,
        )

    def test_short_beyond_break_even_is_eligible(self):
        position = _position(
            direction=Direction.SELL, entry=21020.0, current=20905.0
        )
        assert compute_status(position, 21018.0, 20905.0) == (
            BreakEvenStatus.ELIGIBLE,
            None,
        )

    def test_price_above_entry_but_not_beyond_offset(self):
        position = _position(current=24151.0, stops=[_stop(24090.0)])
        assert compute_status(position, 24152.0, 24151.0) == (
            BreakEvenStatus.NOT_ELIGIBLE,
            "price not beyond break-even (24152)",
        )

    def test_short_below_break_even_is_not_eligible(self):
        position = _position(
            direction=Direction.SELL, entry=21020.0, current=21019.0
        )
        status, _ = compute_status(position, 21018.0, 21019.0)
        assert status == BreakEvenStatus.NOT_ELIGIBLE

    @pytest.mark.parametrize("stop_price", [24152.0, 24160.0])
    def test_stop_at_or_beyond_break_even_is_protected(self, stop_price):
        position = _position(stops=[_stop(stop_price)])
        assert compute_status(position, 24152.0, 24238.0) == (
            BreakEvenStatus.PROTECTED,
            None,
        )

    def test_short_stop_at_break_even_is_protected(self):
        position = _position(
            direction=Direction.SELL,
            entry=21020.0,
            amount=1,
            stops=[_stop(21018.0, amount=1)],
        )
        status, _ = compute_status(position, 21018.0, 20905.0)
        assert status == BreakEvenStatus.PROTECTED

    def test_several_stops_are_not_eligible(self):
        position = _position(stops=[_stop(24090.0, 1), _stop(24050.0, 1)])
        assert compute_status(position, 24152.0, 24238.0) == (
            BreakEvenStatus.NOT_ELIGIBLE,
            "several stops: manage manually",
        )

    @pytest.mark.parametrize(
        "position_size, stop_size, reason",
        [
            (3, 2, "stop size (2) differs from position size (3)"),
            (1, 2, "stop size (2) differs from position size (1)"),
        ],
    )
    def test_stop_size_mismatch_is_not_eligible_even_at_break_even(
        self, position_size, stop_size, reason
    ):
        position = _position(
            amount=position_size, stops=[_stop(24152.0, stop_size)]
        )
        assert compute_status(position, 24152.0, 24238.0) == (
            BreakEvenStatus.NOT_ELIGIBLE,
            reason,
        )


@pytest.fixture
def configuration() -> MagicMock:
    configuration = MagicMock()
    configuration.derivatives_account_id = "CFD-001"
    configuration.break_even_offset_points = 2.0
    return configuration


@pytest.fixture
def client() -> MagicMock:
    client = MagicMock(spec=SaxoClient)
    client.get_accounts = AsyncMock(
        return_value={
            "Data": [
                {"AccountId": "STOCK-001", "AccountKey": "stock-key"},
                {
                    "AccountId": "CFD-001",
                    "AccountKey": "cfd-key",
                    "Currency": "EUR",
                },
            ]
        }
    )
    client.get_account = AsyncMock(
        return_value=Account(key="cfd-key", name="CFD", client_key="ck")
    )
    client.get_asset_detail = AsyncMock(return_value={"TickSize": 1.0})
    return client


class TestBreakEvenService:
    async def test_lists_positions_of_the_derivatives_account(
        self, client, configuration
    ):
        long = _position()
        short = _position(
            direction=Direction.SELL, entry=21020.0, current=20905.0
        )
        short.uic = 4912
        short.amount = 1
        client.get_net_positions = AsyncMock(return_value=[long, short])
        client.get_open_orders = AsyncMock(
            return_value=[
                _order("5001", OpenOrderType.STOP_IF_TRADED),
                _order(
                    "other-account",
                    OpenOrderType.STOP_IF_TRADED,
                    direction=Direction.BUY,
                    uic=4912,
                    amount=1,
                    account_key="stock-key",
                ),
            ]
        )
        service = BreakEvenService(client, configuration)

        account_id, account, currency, rows = await service.list_positions()

        assert account_id == "CFD-001"
        assert account.key == "cfd-key"
        assert currency == "EUR"
        client.get_account.assert_awaited_once_with("cfd-key")
        client.get_net_positions.assert_awaited_once_with(account)
        long_row, short_row = rows
        assert [s.order_id for s in long_row.position.stops] == ["5001"]
        assert long_row.break_even_price == 24152.0
        assert long_row.status == BreakEvenStatus.ELIGIBLE
        assert long_row.creates_standalone_stop is False
        assert short_row.position.stops == []
        assert short_row.break_even_price == 21018.0
        assert short_row.status == BreakEvenStatus.ELIGIBLE
        assert short_row.creates_standalone_stop is True

    async def test_take_profit_avoids_a_standalone_stop(
        self, client, configuration
    ):
        client.get_net_positions = AsyncMock(return_value=[_position()])
        client.get_open_orders = AsyncMock(
            return_value=[_order("tp", OpenOrderType.LIMIT, price=24400.0)]
        )

        *_, rows = await BreakEvenService(
            client, configuration
        ).list_positions()

        assert rows[0].creates_standalone_stop is False

    async def test_no_position_skips_orders_and_details(
        self, client, configuration
    ):
        client.get_net_positions = AsyncMock(return_value=[])
        client.get_open_orders = AsyncMock()

        *_, rows = await BreakEvenService(
            client, configuration
        ).list_positions()

        assert rows == []
        client.get_open_orders.assert_not_awaited()
        client.get_asset_detail.assert_not_awaited()

    async def test_tick_size_is_looked_up_at_the_break_even_price(
        self, client, configuration
    ):
        client.get_net_positions = AsyncMock(
            return_value=[_position(entry=999.5, current=1010.0)]
        )
        client.get_open_orders = AsyncMock(return_value=[])
        client.get_asset_detail = AsyncMock(
            return_value={
                "TickSizeScheme": {
                    "DefaultTickSize": 5.0,
                    "Elements": [{"HighPrice": 1000, "TickSize": 0.5}],
                }
            }
        )

        *_, rows = await BreakEvenService(
            client, configuration
        ).list_positions()

        assert rows[0].break_even_price == 1005.0

    @pytest.mark.parametrize("account_id", [None, "UNKNOWN"])
    async def test_account_not_configured_or_not_found(
        self, client, configuration, account_id
    ):
        configuration.derivatives_account_id = account_id

        with pytest.raises(DerivativesAccountNotConfigured):
            await BreakEvenService(client, configuration).list_positions()


LONG_ID = "211_CfdOnIndex"


@pytest.fixture
def be_client(client) -> MagicMock:
    client.get_net_positions = AsyncMock(return_value=[_position()])
    client.get_open_orders = AsyncMock(
        return_value=[_order("5001", OpenOrderType.STOP_IF_TRADED)]
    )
    client.get_quote = AsyncMock(
        return_value=Quote(bid=24237.0, ask=24238.0, market_state="Open")
    )
    client.modify_order_price = AsyncMock(return_value={})
    client.set_stop_order = AsyncMock(return_value="9001")
    client.set_limit_order = AsyncMock(return_value="9002")
    client.set_oco_stop_and_limit = AsyncMock(return_value=("9003", "9004"))
    client.cancel_orders = AsyncMock(return_value={"tp": None})
    return client


def _take_profit() -> OpenOrder:
    order = _order("tp", OpenOrderType.LIMIT, price=24400.0)
    order.expiration = None
    return order


class TestApplyBreakEven:
    async def test_moves_the_single_stop(self, be_client, configuration):
        result = await BreakEvenService(
            be_client, configuration
        ).apply_break_even(LONG_ID)

        assert result.break_even_price == 24152.0
        assert result.stop.order_id == "5001"
        assert result.stop.previous_price == 24090.0
        assert result.stop.new_price == 24152.0
        assert result.standalone_stop_created is False
        account, position, stop, price, limit = (
            be_client.modify_order_price.await_args.args
        )
        assert account.key == "cfd-key"
        assert position.net_position_id == LONG_ID
        assert stop.order_id == "5001"
        assert stop.duration_type == "GoodTillCancel"
        assert (price, limit) == (24152.0, None)

    async def test_stop_limit_shifts_the_limit_by_the_same_delta(
        self, be_client, configuration
    ):
        stop_limit = _order("5001", OpenOrderType.STOP_LIMIT)
        stop_limit.limit_price = 24080.0
        be_client.get_open_orders = AsyncMock(return_value=[stop_limit])

        await BreakEvenService(be_client, configuration).apply_break_even(
            LONG_ID
        )

        *_, price, limit = be_client.modify_order_price.await_args.args
        assert (price, limit) == (24152.0, 24142.0)

    async def test_take_profit_is_replaced_by_an_oco(
        self, be_client, configuration
    ):
        be_client.get_open_orders = AsyncMock(return_value=[_take_profit()])

        result = await BreakEvenService(
            be_client, configuration
        ).apply_break_even(LONG_ID)

        be_client.cancel_orders.assert_awaited_once()
        assert be_client.cancel_orders.await_args.args[1] == ["tp"]
        assert be_client.set_oco_stop_and_limit.await_args.args[1:] == (
            211,
            "CfdOnIndex",
            Direction.SELL,
            2,
            24152.0,
            24400.0,
            "GoodTillCancel",
            None,
        )
        assert result.stop.order_id == "9004"
        assert result.stop.previous_price is None
        assert result.standalone_stop_created is False
        be_client.set_stop_order.assert_not_awaited()

    async def test_take_profit_cancel_failure_places_nothing(
        self, be_client, configuration
    ):
        be_client.get_open_orders = AsyncMock(return_value=[_take_profit()])
        be_client.cancel_orders = AsyncMock(
            return_value={"tp": "Order already filled"}
        )

        with pytest.raises(BreakEvenRejected, match="already filled"):
            await BreakEvenService(be_client, configuration).apply_break_even(
                LONG_ID
            )

        be_client.set_oco_stop_and_limit.assert_not_awaited()
        be_client.set_stop_order.assert_not_awaited()

    async def test_oco_failure_re_places_the_take_profit(
        self, be_client, configuration
    ):
        be_client.get_open_orders = AsyncMock(
            side_effect=[[_take_profit()], []]
        )
        be_client.set_oco_stop_and_limit = AsyncMock(
            side_effect=SaxoException("too close to market")
        )

        with pytest.raises(BreakEvenRejected, match="too close to market"):
            await BreakEvenService(be_client, configuration).apply_break_even(
                LONG_ID
            )

        assert be_client.set_limit_order.await_args.args[1:] == (
            211,
            "CfdOnIndex",
            Direction.SELL,
            2,
            24400.0,
            "GoodTillCancel",
            None,
        )

    async def test_take_profit_lost_is_reported(
        self, be_client, configuration, caplog
    ):
        be_client.get_open_orders = AsyncMock(
            side_effect=[[_take_profit()], []]
        )
        be_client.set_oco_stop_and_limit = AsyncMock(
            side_effect=SaxoException("too close to market")
        )
        be_client.set_limit_order = AsyncMock(
            side_effect=SaxoException("market closed")
        )

        with caplog.at_level(logging.ERROR):
            with pytest.raises(
                BreakEvenRejected,
                match=r"take-profit lost \(24400\): too close to market",
            ):
                await BreakEvenService(
                    be_client, configuration
                ).apply_break_even(LONG_ID)

        assert any(
            r.levelno == logging.ERROR and "24400" in r.getMessage()
            for r in caplog.records
        )

    async def test_ambiguous_oco_failure_does_not_duplicate_the_tp(
        self, be_client, configuration, caplog
    ):
        oco_limit = _order("9003", OpenOrderType.LIMIT, price=24400.0)
        be_client.get_open_orders = AsyncMock(
            side_effect=[[_take_profit()], [oco_limit]]
        )
        be_client.set_oco_stop_and_limit = AsyncMock(
            side_effect=httpx.ReadTimeout("timeout")
        )

        with caplog.at_level(logging.ERROR):
            with pytest.raises(
                BreakEvenRejected, match="OCO may have been placed"
            ):
                await BreakEvenService(
                    be_client, configuration
                ).apply_break_even(LONG_ID)

        be_client.set_limit_order.assert_not_awaited()
        assert any(r.levelno == logging.ERROR for r in caplog.records)

    async def test_orders_unreadable_after_oco_failure(
        self, be_client, configuration
    ):
        be_client.get_open_orders = AsyncMock(
            side_effect=[[_take_profit()], SaxoException("rate limited")]
        )
        be_client.set_oco_stop_and_limit = AsyncMock(
            side_effect=httpx.ReadTimeout("timeout")
        )

        with pytest.raises(
            BreakEvenRejected, match=r"take-profit state unknown \(24400\)"
        ):
            await BreakEvenService(be_client, configuration).apply_break_even(
                LONG_ID
            )

        be_client.set_limit_order.assert_not_awaited()

    async def test_without_take_profit_places_a_standalone_stop(
        self, be_client, configuration
    ):
        be_client.get_open_orders = AsyncMock(return_value=[])

        result = await BreakEvenService(
            be_client, configuration
        ).apply_break_even(LONG_ID)

        assert be_client.set_stop_order.await_args.args[1:] == (
            211,
            "CfdOnIndex",
            Direction.SELL,
            2,
            24152.0,
        )
        assert result.stop.order_id == "9001"
        assert result.standalone_stop_created is True

    async def test_short_checks_the_ask(self, be_client, configuration):
        short = _position(
            direction=Direction.SELL, entry=21020.0, current=20905.0, amount=1
        )
        be_client.get_net_positions = AsyncMock(return_value=[short])
        be_client.get_open_orders = AsyncMock(return_value=[])
        be_client.get_quote = AsyncMock(
            return_value=Quote(bid=21017.0, ask=21019.0, market_state="Open")
        )

        with pytest.raises(BreakEvenNotAllowed, match="21018"):
            await BreakEvenService(be_client, configuration).apply_break_even(
                LONG_ID
            )

    @pytest.mark.parametrize(
        "orders, quote_bid, reason",
        [
            (
                [_order("5001", OpenOrderType.STOP, price=24152.0)],
                24237.0,
                "already at break-even",
            ),
            (
                [
                    _order("a", OpenOrderType.STOP, amount=1),
                    _order("b", OpenOrderType.STOP, amount=1),
                ],
                24237.0,
                "several stops: manage manually",
            ),
            (
                [_order("5001", OpenOrderType.STOP, amount=1)],
                24237.0,
                "stop size (1) differs from position size (2)",
            ),
            (
                [_order("5001", OpenOrderType.STOP)],
                24152.0,
                "price not beyond break-even (24152)",
            ),
        ],
        ids=["protected", "several", "size", "price"],
    )
    async def test_refusals_are_checked_on_fresh_data(
        self, be_client, configuration, orders, quote_bid, reason
    ):
        be_client.get_open_orders = AsyncMock(return_value=orders)
        be_client.get_quote = AsyncMock(
            return_value=Quote(bid=quote_bid, ask=24300.0, market_state="")
        )

        with pytest.raises(BreakEvenNotAllowed) as error:
            await BreakEvenService(be_client, configuration).apply_break_even(
                LONG_ID
            )

        assert str(error.value) == reason
        be_client.modify_order_price.assert_not_awaited()
        be_client.set_stop_order.assert_not_awaited()

    async def test_closed_position(self, be_client, configuration):
        be_client.get_net_positions = AsyncMock(return_value=[])

        with pytest.raises(PositionNotFound):
            await BreakEvenService(be_client, configuration).apply_break_even(
                LONG_ID
            )

    async def test_broker_rejection(self, be_client, configuration):
        be_client.modify_order_price = AsyncMock(
            side_effect=SaxoException("Price too close")
        )

        with pytest.raises(BreakEvenRejected, match="Price too close"):
            await BreakEvenService(be_client, configuration).apply_break_even(
                LONG_ID
            )

    async def test_concurrent_call_for_the_same_position(
        self, be_client, configuration
    ):
        release = asyncio.Event()

        async def slow_patch(*_):
            await release.wait()
            return {}

        be_client.modify_order_price = AsyncMock(side_effect=slow_patch)
        service = BreakEvenService(be_client, configuration)
        first = asyncio.create_task(service.apply_break_even(LONG_ID))
        await asyncio.sleep(0)
        while not be_client.modify_order_price.await_count:
            await asyncio.sleep(0)

        with pytest.raises(BreakEvenInProgress):
            await BreakEvenService(be_client, configuration).apply_break_even(
                LONG_ID
            )

        release.set()
        assert (await first).stop.new_price == 24152.0
        await service.apply_break_even(LONG_ID)

    async def test_logs_the_change(self, be_client, configuration, caplog):
        with caplog.at_level(logging.INFO):
            await BreakEvenService(be_client, configuration).apply_break_even(
                LONG_ID
            )

        messages = " ".join(r.getMessage() for r in caplog.records)
        assert "GER40.I" in messages
        assert "CFD-001" in messages
        assert "24090.0 -> 24152.0" in messages
