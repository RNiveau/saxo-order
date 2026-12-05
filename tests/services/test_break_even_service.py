from typing import List, Optional
from unittest.mock import AsyncMock, MagicMock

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
)
from services.break_even_service import (
    BreakEvenService,
    compute_break_even_price,
    compute_status,
    select_protective_stops,
    select_take_profit,
    tick_size_for,
)
from utils.exception import DerivativesAccountNotConfigured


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
