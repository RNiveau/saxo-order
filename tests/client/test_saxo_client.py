import asyncio
import datetime
import json
from typing import Callable, List
from unittest.mock import AsyncMock

import httpx
import pytest

from client import saxo_client as saxo_client_module
from client.saxo_auth_client import SaxoAuthClient
from client.saxo_client import SaxoClient
from model import (
    Account,
    ConditionalOrder,
    DerivativePosition,
    Direction,
    OpenOrderType,
    Order,
    OrderStatus,
    OrderType,
    ProtectiveStop,
    TriggerOrder,
)
from tests.utils.configuration import MockConfiguration
from utils.configuration import Configuration
from utils.exception import (
    AssetNotFound,
    EmptyResponseException,
    OrderOutcomeUnknown,
    SaxoException,
)

SAXO_URL = "https://saxo.test/"


class HttpConfiguration(MockConfiguration):
    def __init__(self):
        super().__init__()
        self.refresh_token = "refresh_token"

    @property
    def saxo_url(self) -> str:
        return SAXO_URL

    @property
    def auth_url(self) -> str:
        return "https://auth.test/"


def build_client(
    handler: Callable[[httpx.Request], httpx.Response],
) -> SaxoClient:
    return SaxoClient(
        configuration=HttpConfiguration(),
        transport=httpx.MockTransport(handler),
    )


@pytest.fixture(autouse=True)
def no_api_mode(monkeypatch):
    monkeypatch.delenv("API_MODE", raising=False)


@pytest.fixture
def no_backoff(mocker) -> AsyncMock:
    return mocker.patch.object(
        saxo_client_module.asyncio, "sleep", new_callable=AsyncMock
    )


class TestSaxoClient:
    @pytest.mark.parametrize(
        "stock_code, price, quantity, type, direction, stop_price,"
        "conditional_order, expected",
        [
            (
                12345,
                10,
                9,
                OrderType.LIMIT,
                Direction.BUY,
                None,
                None,
                {
                    "Amount": 9,
                    "OrderPrice": 10,
                    "Uic": 12345,
                    "OrderType": "Limit",
                    "OrderDuration": {"DurationType": "GoodTillCancel"},
                    "BuySell": "Buy",
                },
            ),
            (
                12345,
                10,
                9,
                OrderType.STOP,
                Direction.BUY,
                100,
                None,
                {
                    "Amount": 9,
                    "OrderPrice": 10,
                    "Uic": 12345,
                    "OrderType": "Stop",
                    "OrderDuration": {"DurationType": "GoodTillCancel"},
                    "BuySell": "Buy",
                },
            ),
            (
                12345,
                10,
                9,
                OrderType.OPEN_STOP,
                Direction.SELL,
                None,
                None,
                {
                    "Amount": 9,
                    "OrderPrice": 10,
                    "Uic": 12345,
                    "OrderType": "StopIfTraded",
                    "OrderDuration": {"DurationType": "GoodTillCancel"},
                    "BuySell": "Sell",
                },
            ),
            (
                12345,
                10,
                9,
                OrderType.STOP_LIMIT,
                Direction.BUY,
                8,
                None,
                {
                    "Amount": 9,
                    "OrderPrice": 8,
                    "Uic": 12345,
                    "OrderType": "StopLimit",
                    "BuySell": "Buy",
                    "OrderDuration": {"DurationType": "GoodTillCancel"},
                    "StopLimitPrice": 10,
                },
            ),
            (
                12345,
                10,
                9,
                OrderType.MARKET,
                Direction.BUY,
                8,
                None,
                {
                    "Amount": 9,
                    "Uic": 12345,
                    "OrderType": "Market",
                    "OrderDuration": {"DurationType": "DayOrder"},
                    "BuySell": "Buy",
                },
            ),
            (
                12345,
                10,
                9.5,
                OrderType.MARKET,
                Direction.BUY,
                8,
                ConditionalOrder(
                    1,
                    trigger=TriggerOrder.BELLOW,
                    price=40.7,
                    asset_type="ETF",
                ),
                {
                    "Amount": 9.5,
                    "Uic": 12345,
                    "OrderType": "Market",
                    "OrderDuration": {"DurationType": "DayOrder"},
                    "BuySell": "Buy",
                    "Orders": [
                        {
                            "AccountKey": "account",
                            "AssetType": "ETF",
                            "ManualOrder": True,
                            "BuySell": "Buy",
                            "OrderType": "TriggerLimit",
                            "Uic": 1,
                            "OrderDuration": {
                                "DurationType": "GoodTillCancel"
                            },
                            "TriggerOrderData": {
                                "LowerPrice": 40.7,
                                "PriceType": "LastTraded",
                            },
                        }
                    ],
                },
            ),
            (
                12345,
                10,
                9,
                OrderType.LIMIT,
                Direction.BUY,
                8,
                ConditionalOrder(
                    1, trigger=TriggerOrder.ABOVE, price=40, asset_type="ETF"
                ),
                {
                    "Amount": 9,
                    "Uic": 12345,
                    "OrderPrice": 10,
                    "OrderType": "Limit",
                    "OrderDuration": {"DurationType": "GoodTillCancel"},
                    "BuySell": "Buy",
                    "Orders": [
                        {
                            "AccountKey": "account",
                            "AssetType": "ETF",
                            "ManualOrder": True,
                            "BuySell": "Sell",
                            "OrderType": "TriggerLimit",
                            "Uic": 1,
                            "OrderDuration": {
                                "DurationType": "GoodTillCancel"
                            },
                            "TriggerOrderData": {
                                "LowerPrice": 40,
                                "PriceType": "LastTraded",
                            },
                        }
                    ],
                },
            ),
        ],
    )
    async def test_set_order(
        self,
        stock_code: int,
        price: float,
        quantity: float,
        type: OrderType,
        direction: Direction,
        stop_price: float,
        conditional_order: ConditionalOrder,
        expected: dict,
    ):
        requests: List[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(200, json={})

        expected.update(
            {
                "AccountKey": "account",
                "AssetType": "Stock",
                "ManualOrder": True,
            }
        )
        order = Order(
            asset_type="Stock",
            code=str(stock_code),
            direction=direction,
            type=type,
            price=price,
            quantity=quantity,
        )
        async with build_client(handler) as client:
            await client.set_order(
                account=Account(key="account", name="account"),
                order=order,
                saxo_uic=stock_code,
                stop_price=stop_price,
                conditional_order=conditional_order,
            )

        assert len(requests) == 1
        assert requests[0].method == "POST"
        assert str(requests[0].url) == f"{SAXO_URL}trade/v2/orders"
        assert json.loads(requests[0].content) == expected


class TestTradingDays:
    @staticmethod
    def _saxo(
        first_day: datetime.date,
        closed: List[datetime.date],
        weekdays: int = 5,
    ):
        """Answers like Saxo: the last candles up to the requested time."""
        requests: List[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            day = datetime.date.fromisoformat(request.url.params["Time"][:10])
            candles: List[dict] = []
            while day >= first_day and len(candles) < int(
                request.url.params["Count"]
            ):
                if day.weekday() < weekdays and day not in closed:
                    candles.append({"Time": f"{day}T00:00:00.000000Z"})
                day -= datetime.timedelta(days=1)
            return httpx.Response(200, json={"Data": candles})

        return handler, requests

    async def test_one_request_for_three_years(self):
        holiday = datetime.date(2026, 12, 25)
        handler, requests = self._saxo(datetime.date(2010, 1, 1), [holiday])

        async with build_client(handler) as client:
            days = await client.get_trading_days(
                "1",
                "Stock",
                datetime.date(2023, 12, 29),
                datetime.date(2026, 12, 28),
            )

        assert len(requests) == 1
        assert min(days) == datetime.date(2023, 12, 29)
        assert max(days) == datetime.date(2026, 12, 28)
        assert holiday not in days
        assert len(days) == 781

    @pytest.mark.parametrize("weekdays, expected", [(5, 1201), (7, 1681)])
    async def test_longer_period_misses_no_day(self, weekdays, expected):
        handler, requests = self._saxo(datetime.date(2010, 1, 1), [], weekdays)

        async with build_client(handler) as client:
            days = await client.get_trading_days(
                "1",
                "Stock",
                datetime.date(2022, 5, 26),
                datetime.date(2026, 12, 31),
            )

        assert len(requests) == 2
        assert len(days) == expected

    @pytest.mark.parametrize("start", [1, 2, 3, 4, 5])
    async def test_period_starting_on_a_closed_day(self, start):
        closed = [datetime.date(2026, 1, 1), datetime.date(2026, 1, 2)]
        handler, _ = self._saxo(datetime.date(2025, 1, 1), closed)

        async with build_client(handler) as client:
            days = await client.get_trading_days(
                "1",
                "Stock",
                datetime.date(2026, 1, start),
                datetime.date(2026, 1, 6),
            )

        assert days == {datetime.date(2026, 1, 5), datetime.date(2026, 1, 6)}

    async def test_period_that_has_not_started(self):
        handler, requests = self._saxo(datetime.date(2025, 1, 1), [])

        async with build_client(handler) as client:
            days = await client.get_trading_days(
                "1",
                "Stock",
                datetime.date(2026, 1, 6),
                datetime.date(2026, 1, 5),
            )

        assert days == set()
        assert not requests

    async def test_history_too_short(self):
        handler, _ = self._saxo(datetime.date(2026, 6, 1), [])

        async with build_client(handler) as client:
            with pytest.raises(ValueError, match="back to 2026-01-05"):
                await client.get_trading_days(
                    "1",
                    "Stock",
                    datetime.date(2026, 1, 5),
                    datetime.date(2026, 12, 31),
                )


class TestTokenRefresh:
    async def test_concurrent_401s_refresh_the_token_once(self, mocker):
        def handler(request: httpx.Request) -> httpx.Response:
            if request.headers["Authorization"] == "Bearer new_token":
                return httpx.Response(200, json={"Data": [{"id": 1}]})
            return httpx.Response(401, json={})

        async def slow_refresh(self):
            await asyncio.sleep(0.05)
            return "new_token", "new_refresh_token"

        refresh = mocker.patch.object(
            SaxoAuthClient,
            "refresh_token",
            autospec=True,
            side_effect=slow_refresh,
        )
        save_tokens = mocker.patch.object(Configuration, "save_tokens")

        async with build_client(handler) as client:
            results = await asyncio.gather(
                *(client.get_accounts() for _ in range(5))
            )

        assert results == [{"Data": [{"id": 1}]}] * 5
        assert refresh.call_count == 1
        save_tokens.assert_called_once_with("new_token", "new_refresh_token")

    async def test_a_401_after_refresh_is_reported_as_expired(self, mocker):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(401, json={})

        mocker.patch.object(
            SaxoAuthClient,
            "refresh_token",
            new_callable=AsyncMock,
            return_value=("new_token", "new_refresh_token"),
        )
        mocker.patch.object(Configuration, "save_tokens")

        async with build_client(handler) as client:
            with pytest.raises(SaxoException, match="access_token is expired"):
                await client.get_accounts()


class TestResilience:
    async def test_a_5xx_is_retried_then_succeeds(self, no_backoff):
        statuses = iter([503, 200])
        calls = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            status = next(statuses)
            return httpx.Response(status, json={"TotalValue": 1000.0})

        async with build_client(handler) as client:
            assert await client.get_total_amount() == 1000.0

        assert len(calls) == 2
        no_backoff.assert_awaited_once()

    async def test_rate_limit_waits_without_blocking_the_loop(
        self, mocker, no_backoff
    ):
        blocking_sleep = mocker.patch("time.sleep")

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={"TotalValue": 1000.0},
                headers={
                    "X-RateLimit-ChartMinute-Remaining": "1",
                    "X-RateLimit-ChartMinute-Reset": "3",
                },
            )

        async with build_client(handler) as client:
            await client.get_total_amount()

        no_backoff.assert_awaited_once_with(4)
        blocking_sleep.assert_not_called()

    @pytest.mark.parametrize("symbols", [[], ["ITPA:xpar"], ["ITP:xpar"] * 2])
    async def test_get_asset_without_a_single_match(self, symbols):
        def handler(request: httpx.Request) -> httpx.Response:
            data = [{"Symbol": symbol} for symbol in symbols]
            return httpx.Response(200, json={"Data": data})

        async with build_client(handler) as client:
            with pytest.raises(AssetNotFound):
                await client.get_asset("ITP:xpar")

    async def test_get_asset_is_cached(self):
        calls = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            return httpx.Response(
                200,
                json={
                    "Data": [
                        {"Symbol": "ITP:xpar", "Identifier": 42},
                        {"Symbol": "ITPX:xpar", "Identifier": 43},
                    ]
                },
            )

        async with build_client(handler) as client:
            first = await client.get_asset("itp", "xpar")
            second = await client.get_asset("itp", "xpar")

        assert first == second == {"Symbol": "ITP:xpar", "Identifier": 42}
        assert len(calls) == 1


class TestSaxoAuthClient:
    async def test_login_returns_the_redirect_location(self, monkeypatch):
        location = "http://localhost?code=abc-123"

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(302, headers={"Location": location})

        auth_client = SaxoAuthClient(HttpConfiguration())
        monkeypatch.setattr(
            auth_client,
            "_http",
            lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        )

        assert await auth_client.login() == location


def _order() -> Order:
    return Order(
        asset_type="Stock",
        code="12345",
        direction=Direction.BUY,
        type=OrderType.LIMIT,
        price=10,
        quantity=1,
    )


class TestTokenReloadFromS3:
    @pytest.fixture(autouse=True)
    def api_mode(self, monkeypatch):
        monkeypatch.setenv("API_MODE", "true")

    @pytest.fixture
    def s3_reload(self, mocker):
        def reload(self):
            self.access_token = "s3_token"
            return True

        return mocker.patch.object(
            Configuration,
            "reload_tokens_from_s3",
            autospec=True,
            side_effect=reload,
        )

    @pytest.fixture
    def refresh(self, mocker):
        mocker.patch.object(Configuration, "save_tokens")
        return mocker.patch.object(
            SaxoAuthClient,
            "refresh_token",
            new_callable=AsyncMock,
            return_value=("new_token", "new_refresh_token"),
        )

    async def test_tokens_reloaded_from_s3_skip_the_refresh(
        self, s3_reload, refresh
    ):
        def handler(request: httpx.Request) -> httpx.Response:
            if request.headers["Authorization"] == "Bearer s3_token":
                return httpx.Response(200, json={"TotalValue": 1000.0})
            return httpx.Response(401, json={})

        async with build_client(handler) as client:
            assert await client.get_total_amount() == 1000.0

        s3_reload.assert_called_once()
        refresh.assert_not_awaited()

    async def test_a_stale_s3_token_falls_back_to_the_refresh(
        self, s3_reload, refresh
    ):
        def handler(request: httpx.Request) -> httpx.Response:
            if request.headers["Authorization"] == "Bearer new_token":
                return httpx.Response(200, json={"TotalValue": 1000.0})
            return httpx.Response(401, json={})

        async with build_client(handler) as client:
            assert await client.get_total_amount() == 1000.0

        s3_reload.assert_called_once()
        refresh.assert_awaited_once()


class TestOrdersAreNeverReplayed:
    async def test_a_post_answered_502_is_sent_once(self, no_backoff):
        calls = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            return httpx.Response(502 if len(calls) == 1 else 200, json={})

        async with build_client(handler) as client:
            with pytest.raises(OrderOutcomeUnknown):
                await client.set_order(
                    account=Account(key="account", name="account"),
                    order=_order(),
                    saxo_uic=12345,
                )

        assert len(calls) == 1
        no_backoff.assert_not_awaited()

    async def test_a_post_read_error_is_not_retried(self, no_backoff):
        calls = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            raise httpx.ReadError("connection reset", request=request)

        async with build_client(handler) as client:
            with pytest.raises(httpx.ReadError):
                await client.set_order(
                    account=Account(key="account", name="account"),
                    order=_order(),
                    saxo_uic=12345,
                )

        assert len(calls) == 1
        no_backoff.assert_not_awaited()

    async def test_a_get_read_error_is_retried(self, no_backoff):
        calls = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            if len(calls) == 1:
                raise httpx.ReadTimeout("slow", request=request)
            return httpx.Response(200, json={"TotalValue": 1000.0})

        async with build_client(handler) as client:
            assert await client.get_total_amount() == 1000.0

        assert len(calls) == 2
        no_backoff.assert_awaited_once()


class TestNonJsonBodies:
    async def test_an_html_error_page_raises_an_http_error(self, no_backoff):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(503, text="<html>Unavailable</html>")

        async with build_client(handler) as client:
            with pytest.raises(httpx.HTTPStatusError):
                await client.get_total_amount()

    async def test_a_non_json_success_raises_a_saxo_exception(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="not json")

        async with build_client(handler) as client:
            with pytest.raises(SaxoException, match="non-JSON"):
                await client.get_total_amount()

    async def test_an_empty_body_is_still_an_empty_response(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="")

        async with build_client(handler) as client:
            with pytest.raises(EmptyResponseException):
                await client.get_total_amount()


FILES = "tests/services/files"
CFD_ACCOUNT = Account(key="cfd-key", name="CFD", client_key="client-key")


def _load(name: str) -> dict:
    with open(f"{FILES}/{name}") as f:
        return json.load(f)


class TestDerivativePositions:
    async def test_net_positions_are_parsed_and_flat_ones_skipped(self):
        requests: List[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            if request.url.path.endswith("netpositions/"):
                return httpx.Response(
                    200, json=_load("saxo_netpositions_cfd.json")
                )
            return httpx.Response(200, json=_load("saxo_positions_cfd.json"))

        async with build_client(handler) as client:
            positions = await client.get_net_positions(CFD_ACCOUNT)

        assert [p.net_position_id for p in positions] == [
            "211_CfdOnIndex",
            "4912_CfdOnIndex",
            "3301_CfdOnFutures",
        ]
        long, short, no_display = positions
        assert long.direction == Direction.BUY
        assert long.amount == 2.0
        assert long.average_open_price == 24150.0
        assert long.symbol == "GER40.I"
        assert long.description == "Germany 40"
        assert long.decimals == 1
        assert long.pnl_account_currency == 176.0
        assert long.pnl_points == 88.0
        assert long.stops == []
        assert short.direction == Direction.SELL
        assert short.amount == 1.0
        assert short.pnl_account_currency == 98.9
        assert short.pnl_points == 115.0
        assert no_display.symbol == "3301_CfdOnFutures"
        assert no_display.description == "3301_CfdOnFutures"
        assert no_display.decimals == 2
        assert no_display.pnl_account_currency == 2.07

        for request in requests:
            assert request.url.params["AccountKey"] == "cfd-key"
            assert request.url.params["ClientKey"] == "client-key"
        assert requests[0].url.params["FieldGroups"] == (
            "NetPositionBase,NetPositionView,DisplayAndFormat"
        )

    async def test_net_position_pnl_in_base_currency_skips_positions(self):
        net_positions = _load("saxo_netpositions_cfd.json")
        for item in net_positions["Data"]:
            item["NetPositionView"]["ProfitLossOnTradeInBaseCurrency"] = 5.0
        requests: List[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(200, json=net_positions)

        async with build_client(handler) as client:
            positions = await client.get_net_positions(CFD_ACCOUNT)

        assert len(requests) == 1
        assert {p.pnl_account_currency for p in positions} == {5.0}

    async def test_no_net_position_skips_the_positions_call(self):
        requests: List[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(200, json={"Data": []})

        async with build_client(handler) as client:
            assert await client.get_net_positions(CFD_ACCOUNT) == []

        assert len(requests) == 1

    async def test_net_position_without_price_raises(self):
        net_positions = _load("saxo_netpositions_cfd.json")
        del net_positions["Data"][0]["NetPositionView"]["CurrentPrice"]

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("netpositions/"):
                return httpx.Response(200, json=net_positions)
            return httpx.Response(200, json=_load("saxo_positions_cfd.json"))

        async with build_client(handler) as client:
            with pytest.raises(SaxoException, match="211_CfdOnIndex"):
                await client.get_net_positions(CFD_ACCOUNT)

    async def test_open_orders_are_parsed(self):
        requests: List[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(200, json=_load("saxo_open_orders_cfd.json"))

        async with build_client(handler) as client:
            orders = await client.get_open_orders()

        assert requests[0].url.path.endswith("port/v1/orders/me/")
        assert [o.order_id for o in orders] == ["5001", "5002", "5003", "5004"]
        stop, stop_limit, limit, pending_child = orders
        assert stop.account_key == "cfd-account-key"
        assert stop.direction == Direction.SELL
        assert stop.open_order_type == OpenOrderType.STOP_IF_TRADED
        assert stop.price == 24090.0
        assert stop.limit_price is None
        assert stop.status == OrderStatus.WORKING
        assert stop.duration_type == "GoodTillCancel"
        assert stop_limit.open_order_type == OpenOrderType.STOP_LIMIT
        assert stop_limit.limit_price == 21025.0
        assert limit.open_order_type == OpenOrderType.LIMIT
        assert pending_child.status == "NotWorking"

    async def test_malformed_open_order_is_skipped_not_fatal(self):
        orders = _load("saxo_open_orders_cfd.json")
        del orders["Data"][1]["Uic"]
        orders["Data"][2]["BuySell"] = "Unknown"

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=orders)

        async with build_client(handler) as client:
            open_orders = await client.get_open_orders()

        assert [o.order_id for o in open_orders] == ["5001", "5004"]

    async def test_open_orders_follow_pagination(self):
        first_page = {
            "Data": _load("saxo_open_orders_cfd.json")["Data"][:2],
            "__next": f"{SAXO_URL}port/v1/orders/?$skip=2&$top=2",
        }
        second_page = {"Data": _load("saxo_open_orders_cfd.json")["Data"][2:3]}
        requests: List[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            if "$skip" in request.url.params:
                return httpx.Response(200, json=second_page)
            return httpx.Response(200, json=first_page)

        async with build_client(handler) as client:
            orders = await client.get_open_orders()

        assert len(requests) == 2
        assert [o.order_id for o in orders] == ["5001", "5002", "5003"]

    async def test_quote_keeps_bid_and_ask_when_market_is_closed(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "Quote": {
                        "Bid": 24236.0,
                        "Ask": 24238.0,
                        "MarketState": "Closed",
                    }
                },
            )

        async with build_client(handler) as client:
            quote = await client.get_quote(211, "CfdOnIndex")

        assert quote.bid == 24236.0
        assert quote.ask == 24238.0
        assert quote.market_state == "Closed"

    async def test_quote_without_prices_raises(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"Quote": {"ErrorCode": "None"}})

        async with build_client(handler) as client:
            with pytest.raises(SaxoException):
                await client.get_quote(211, "CfdOnIndex")


class TestAssetDetailCache:
    async def test_same_instrument_is_fetched_once(self):
        requests: List[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(200, json={"Data": [{"TickSize": 1.0}]})

        async with build_client(handler) as client:
            first = await client.get_asset_detail(211, "CfdOnIndex")
            second = await client.get_asset_detail("211", "CfdOnIndex")
            await client.get_asset_detail(211, "CfdOnFutures")

        assert first == second
        assert len(requests) == 2


def _recording_handler(requests: List[httpx.Request], body: dict):
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=body)

    return handler


class TestBreakEvenOrders:
    async def test_modify_order_price_keeps_the_stop_duration(self):
        requests: List[httpx.Request] = []
        position = DerivativePosition(
            net_position_id="211_CfdOnIndex",
            uic=211,
            asset_type="CfdOnIndex",
            symbol="GER40.I",
            description="Germany 40",
            direction=Direction.BUY,
            amount=2,
            average_open_price=24150.0,
            current_price=24238.0,
            pnl_account_currency=0.0,
            decimals=1,
        )
        stop = ProtectiveStop(
            order_id="5001",
            order_type=OpenOrderType.STOP_LIMIT,
            price=24090.0,
            amount=2,
            direction=Direction.SELL,
            duration_type="GoodTillDate",
            expiration="2026-12-31T00:00:00Z",
            limit_price=24080.0,
        )

        async with build_client(
            _recording_handler(requests, {"OrderId": "5001"})
        ) as client:
            await client.modify_order_price(
                CFD_ACCOUNT, position, stop, 24152.0, 24142.0
            )

        request = requests[0]
        assert request.method == "PATCH"
        assert request.url.path == "/trade/v2/orders"
        assert json.loads(request.content) == {
            "AccountKey": "cfd-key",
            "OrderId": "5001",
            "Uic": 211,
            "AssetType": "CfdOnIndex",
            "BuySell": "Sell",
            "Amount": 2,
            "OrderType": "StopLimit",
            "OrderPrice": 24152.0,
            "StopLimitPrice": 24142.0,
            "OrderDuration": {
                "DurationType": "GoodTillDate",
                "ExpirationDateTime": "2026-12-31T00:00:00Z",
            },
            "ManualOrder": True,
        }

    async def test_set_stop_order(self):
        requests: List[httpx.Request] = []

        async with build_client(
            _recording_handler(requests, {"OrderId": "9001"})
        ) as client:
            order_id = await client.set_stop_order(
                CFD_ACCOUNT, 211, "CfdOnIndex", Direction.SELL, 2, 24152.0
            )

        assert order_id == "9001"
        assert requests[0].method == "POST"
        assert json.loads(requests[0].content) == {
            "AccountKey": "cfd-key",
            "Amount": 2,
            "AssetType": "CfdOnIndex",
            "BuySell": "Sell",
            "OrderDuration": {"DurationType": "GoodTillCancel"},
            "ManualOrder": True,
            "OrderPrice": 24152.0,
            "OrderType": "StopIfTraded",
            "Uic": 211,
        }

    async def test_set_oco_stop_and_limit(self):
        requests: List[httpx.Request] = []
        body = {"Orders": [{"OrderId": "9003"}, {"OrderId": "9004"}]}

        async with build_client(_recording_handler(requests, body)) as client:
            ids = await client.set_oco_stop_and_limit(
                CFD_ACCOUNT,
                211,
                "CfdOnIndex",
                Direction.SELL,
                2,
                24152.0,
                24400.0,
                "DayOrder",
            )

        assert ids == ("9003", "9004")
        limit, stop = json.loads(requests[0].content)["Orders"]
        assert (limit["OrderType"], limit["OrderPrice"]) == ("Limit", 24400.0)
        assert limit["OrderDuration"] == {"DurationType": "DayOrder"}
        assert (stop["OrderType"], stop["OrderPrice"]) == (
            "StopIfTraded",
            24152.0,
        )
        assert stop["OrderDuration"] == {"DurationType": "GoodTillCancel"}
        assert {limit["BuySell"], stop["BuySell"]} == {"Sell"}

    async def test_cancel_orders_reports_errors_per_order(self):
        requests: List[httpx.Request] = []
        body = {
            "Orders": [
                {"OrderId": "1"},
                {
                    "OrderId": "2",
                    "ErrorInfo": {
                        "ErrorCode": "OrderNotFound",
                        "Message": "Order not found",
                    },
                },
            ]
        }

        async with build_client(_recording_handler(requests, body)) as client:
            errors = await client.cancel_orders(CFD_ACCOUNT, ["1", "2"])

        assert errors == {"1": None, "2": "Order not found"}
        assert requests[0].method == "DELETE"
        assert requests[0].url.path == "/trade/v2/orders/1,2"
        assert requests[0].url.params["AccountKey"] == "cfd-key"


class TestSetOcoOrder:
    async def test_limit_and_stop_legs(self):
        requests: List[httpx.Request] = []
        limit = Order(
            code="AI:xpar",
            price=180.0,
            quantity=10,
            direction=Direction.SELL,
            type=OrderType.OCO,
        )
        stop = Order(
            code="AI:xpar",
            price=150.0,
            quantity=10,
            direction=Direction.SELL,
            type=OrderType.OCO,
        )

        async with build_client(
            _recording_handler(
                requests, {"Orders": [{"OrderId": "1"}, {"OrderId": "2"}]}
            )
        ) as client:
            await client.set_oco_order(CFD_ACCOUNT, limit, stop, 123)

        def leg(order_type: str, price: float) -> dict:
            return {
                "AccountKey": "cfd-key",
                "Amount": 10,
                "AssetType": "Stock",
                "BuySell": "Sell",
                "OrderDuration": {"DurationType": "GoodTillCancel"},
                "ManualOrder": True,
                "OrderPrice": price,
                "OrderType": order_type,
                "Uic": 123,
            }

        assert json.loads(requests[0].content) == {
            "Orders": [leg("Limit", 180.0), leg("StopIfTraded", 150.0)]
        }


class TestOrderOutcome:
    async def _place_oco(self, response: httpx.Response):
        async with build_client(lambda request: response) as client:
            await client.set_oco_stop_and_limit(
                CFD_ACCOUNT,
                211,
                "CfdOnIndex",
                Direction.SELL,
                2,
                24152.0,
                24400.0,
                "GoodTillCancel",
            )

    @pytest.mark.parametrize(
        "response",
        [
            httpx.Response(
                503,
                json={"ErrorInfo": {"ErrorCode": "X", "Message": "busy"}},
            ),
            httpx.Response(502, text="<html>Bad gateway</html>"),
            httpx.Response(200, text="<html>ok</html>"),
        ],
        ids=["5xx-error-info", "5xx-html", "2xx-unreadable"],
    )
    async def test_unknown_outcome(self, response):
        with pytest.raises(
            OrderOutcomeUnknown, match="check open orders before retrying"
        ):
            await self._place_oco(response)

    async def test_4xx_error_info_is_a_definite_rejection(self):
        response = httpx.Response(
            400,
            json={"ErrorInfo": {"ErrorCode": "X", "Message": "too close"}},
        )

        with pytest.raises(SaxoException, match="too close") as error:
            await self._place_oco(response)

        assert not isinstance(error.value, OrderOutcomeUnknown)
