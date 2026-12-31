import asyncio
import logging
from datetime import date, datetime, time
from typing import Any, Dict, List, Optional, Set, Tuple, Union

import httpx
from cachetools import LRUCache, TTLCache

from client.client_helper import get_price_from_saxo_data
from client.saxo_auth_client import SaxoAuthClient
from model import (
    Account,
    AssetType,
    ConditionalOrder,
    Currency,
    DerivativePosition,
    Direction,
    OpenOrder,
    OpenOrderType,
    Order,
    OrderDurationType,
    OrderStatus,
    OrderType,
    ProtectiveStop,
    Quote,
    ReportOrder,
    TradeLevel,
    TriggerOrder,
    Underlying,
)
from model.asset import Asset
from model.enum import Exchange
from utils.configuration import Configuration
from utils.exception import (
    AssetNotFound,
    EmptyResponseException,
    OrderOutcomeUnknown,
    SaxoException,
)
from utils.logger import Logger

logger = Logger.get_logger("saxo_client")

RATE_LIMITING_KEYS = [
    (
        "X-RateLimit-RefDataInstrumentsMinute-Remaining",
        "X-RateLimit-RefDataInstrumentsMinute-Reset",
    ),
    ("X-RateLimit-ChartMinute-Remaining", "X-RateLimit-ChartMinute-Reset"),
]
RETRY_STATUSES = {500, 502, 503, 504}
IDEMPOTENT_METHODS = frozenset(
    {"DELETE", "GET", "HEAD", "OPTIONS", "PUT", "TRACE"}
)
RETRY_ERRORS = (httpx.ReadError, httpx.ReadTimeout, httpx.RemoteProtocolError)
MAX_RETRIES = 3
RETRY_BACKOFF_SECONDS = 0.5
REQUEST_TIMEOUT_SECONDS = 30.0
MAX_LOGGED_BODY_LENGTH = 2000
PNL_IN_BASE_CURRENCY = "ProfitLossOnTradeInBaseCurrency"
OUTCOME_UNKNOWN = "order outcome unknown, check open orders before retrying"


class SaxoClient:
    def __init__(
        self,
        configuration: Configuration,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        self.logger = Logger.get_logger("saxo_client", logging.INFO)
        self.configuration = configuration
        # Cache for historical data with 30 min TTL
        # (only for horizon=30, horizon=60, horizon=1440, and horizon=10080)
        self.historical_data_cache: TTLCache = TTLCache(maxsize=256, ttl=1800)
        # Cache for 5min intraday data with 5 min TTL (only for horizon=5)
        self.intraday_data_cache: TTLCache = TTLCache(maxsize=256, ttl=300)
        self.asset_cache: LRUCache = LRUCache(maxsize=256)
        self.asset_detail_cache: LRUCache = LRUCache(maxsize=256)
        self._refresh_lock = asyncio.Lock()
        self.http = httpx.AsyncClient(
            headers={
                "Authorization": f"Bearer {configuration.access_token}",
                "Content-Type": "application/json",
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
            transport=transport or httpx.AsyncHTTPTransport(retries=3),
        )

    async def __aenter__(self) -> "SaxoClient":
        return self

    async def __aexit__(self, *exc_info: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self.http.aclose()

    async def _request(
        self, method: str, url: str, **kwargs: Any
    ) -> httpx.Response:
        """Send a request, retrying transient failures on idempotent
        methods only: replaying an order POST could place it twice."""
        retryable = method.upper() in IDEMPOTENT_METHODS
        for attempt in range(MAX_RETRIES + 1):
            last_attempt = not retryable or attempt == MAX_RETRIES
            try:
                response = await self._send(method, url, **kwargs)
            except RETRY_ERRORS:
                if last_attempt:
                    raise
            else:
                if response.status_code not in RETRY_STATUSES or last_attempt:
                    break
            await asyncio.sleep(RETRY_BACKOFF_SECONDS * 2**attempt)
        await self._wait_for_rate_limit(response)
        return response

    async def _send(
        self, method: str, url: str, **kwargs: Any
    ) -> httpx.Response:
        response = await self.http.request(method, url, **kwargs)
        if response.status_code == 401:
            response = await self._retry_after_refresh(
                response, method, url, **kwargs
            )
        return response

    async def _retry_after_refresh(
        self, rejected: httpx.Response, method: str, url: str, **kwargs: Any
    ) -> httpx.Response:
        rejected_auth = rejected.request.headers.get("Authorization")
        async with self._refresh_lock:
            if self.http.headers.get("Authorization") == rejected_auth:
                response = await self._reload_tokens_from_s3(
                    method, url, **kwargs
                )
                if response is not None and response.status_code != 401:
                    return response
                self.logger.info("Calling refresh token API")
                access_token, refresh_token = await SaxoAuthClient(
                    self.configuration
                ).refresh_token()
                await asyncio.to_thread(
                    self.configuration.save_tokens,
                    access_token,
                    refresh_token,
                )
                self.set_access_token(access_token)
        return await self.http.request(method, url, **kwargs)

    async def _reload_tokens_from_s3(
        self, method: str, url: str, **kwargs: Any
    ) -> Optional[httpx.Response]:
        """In API mode another container may have already refreshed the
        tokens, so try those before calling the refresh token API."""
        if not self.configuration.api_mode:
            return None
        self.logger.info("API mode: attempting to reload tokens from S3 first")
        if not await asyncio.to_thread(
            self.configuration.reload_tokens_from_s3
        ):
            return None
        self.logger.info("Tokens reloaded from S3, retrying request")
        self.set_access_token(self.configuration.access_token)
        return await self.http.request(method, url, **kwargs)

    def set_access_token(self, access_token: str) -> None:
        self.http.headers["Authorization"] = f"Bearer {access_token}"

    async def get_asset(self, code: str, market: Optional[str] = None) -> Dict:
        cache_key = (code, market)
        if cache_key in self.asset_cache:
            return self.asset_cache[cache_key]
        symbol = (
            f"{code}:{market}" if market is not None and market != "" else code
        )
        self.logger.debug(f"get_asset {symbol}")
        data = await self._find_asset(symbol)
        data = list(
            filter(lambda x: x["Symbol"].lower() == symbol.lower(), data)
        )
        if len(data) > 1:
            codes = map(lambda x: x["Symbol"], data)
            raise AssetNotFound(
                f"Stock {symbol} has more than one entry,"
                f" check it: {list(codes)}"
            )
        if len(data) == 0:
            raise AssetNotFound(f"Stock {symbol} doesn't exist")
        self.asset_cache[cache_key] = data[0]
        return data[0]

    async def search(
        self, keyword: str, asset_type: Optional[str] = None
    ) -> List[Asset]:
        data = await self._find_asset(keyword, asset_type)
        if len(data) == 0:
            raise SaxoException(f"Nothing found for {keyword}")

        results = []
        for item in data:
            asset_type_str = item.get("AssetType", "")
            try:
                asset_type_enum = AssetType(asset_type_str)
            except ValueError:
                self.logger.warning(f"Unknown asset type: {asset_type_str}")
                continue

            asset = Asset(
                symbol=item.get("Symbol", ""),
                description=item.get("Description", ""),
                asset_type=asset_type_enum,
                exchange=Exchange.SAXO,
                identifier=item.get("Identifier"),
            )
            results.append(asset)

        return results

    async def _find_asset(
        self, keyword: str, asset_type: Optional[str] = None
    ) -> List:
        if asset_type is None:
            asset_type = AssetType.all_saxo_values()
        response = await self._request(
            "GET",
            f"{self.configuration.saxo_url}ref/v1/instruments/?Keywords="
            f"{keyword}&AssetTypes={asset_type}&IncludeNonTradable=true",
        )
        self._check_response(response)
        return response.json()["Data"]

    async def list_instruments(
        self,
        asset_type: str = "Stock",
        exchange_id: Optional[str] = None,
        top: int = 100,
        skip: int = 0,
        include_non_tradable: bool = False,
    ) -> Dict:
        """
        List instruments of a specific asset type without keyword filter.

        Args:
            asset_type: Asset type to filter (default: "Stock")
            exchange_id: Optional exchange ID filter (e.g., "XPAR", "NYSE")
            top: Number of results to return (pagination)
            skip: Number of results to skip (pagination)
            include_non_tradable: Include non-tradable instruments

        Returns:
            Dict with 'Data' key containing list of instruments
        """
        params = {
            "AssetTypes": asset_type,
            "$top": top,
            "$skip": skip,
            "IncludeNonTradable": str(include_non_tradable).lower(),
        }

        if exchange_id:
            params["ExchangeId"] = exchange_id

        # Build query string
        query_string = "&".join(f"{k}={v}" for k, v in params.items())

        response = await self._request(
            "GET",
            f"{self.configuration.saxo_url}ref/v1/instruments/?{query_string}",
        )
        self._check_response(response)
        return response.json()

    async def get_total_amount(self) -> float:
        response = await self._request(
            "GET", f"{self.configuration.saxo_url}port/v1/balances/me"
        )
        self._check_response(response)
        return response.json()["TotalValue"]

    async def get_open_orders(self) -> List[OpenOrder]:
        orders = await self._get_all_pages(
            f"{self.configuration.saxo_url}port/v1/orders/me/",
            {"$top": 100},
        )
        open_orders = []
        for order in orders:
            if "Price" not in order:
                self.logger.debug(
                    f"Skip open order {order.get('OrderId')} without price"
                )
                continue
            try:
                open_orders.append(self._to_open_order(order))
            except (KeyError, ValueError) as e:
                self.logger.warning(
                    f"Skip open order {order.get('OrderId')} "
                    f"({order.get('BuySell')}, {order.get('AccountKey')}): "
                    f"unexpected shape, {e!r}"
                )
        return open_orders

    def _to_open_order(self, order: Dict) -> OpenOrder:
        duration = order.get("Duration", {})
        return OpenOrder(
            order_id=str(order["OrderId"]),
            account_key=order["AccountKey"],
            uic=order["Uic"],
            asset_type=order["AssetType"],
            direction=Direction.get_value(order["BuySell"]),
            open_order_type=self._to_open_order_type(order["OpenOrderType"]),
            price=order["Price"],
            amount=order["Amount"],
            status=self._to_order_status(order.get("Status", "")),
            duration_type=self._to_duration_type(
                duration.get("DurationType", "")
            ),
            expiration=duration.get("ExpirationDateTime"),
            limit_price=order.get("StopLimitPrice"),
        )

    async def get_positions(self) -> List[Dict]:
        response = await self._request(
            "GET", f"{self.configuration.saxo_url}port/v1/positions/me/?top=50"
        )
        self._check_response(response)
        return response.json()

    async def _get_all_pages(
        self, url: str, params: Dict[str, Any]
    ) -> List[Dict]:
        response = await self._request("GET", url, params=params)
        self._check_response(response)
        body = response.json()
        items: List[Dict] = body["Data"]
        seen_pages = set()
        while body.get("__next") and body["__next"] not in seen_pages:
            seen_pages.add(body["__next"])
            response = await self._request("GET", body["__next"])
            self._check_response(response)
            body = response.json()
            items.extend(body["Data"])
        return items

    async def get_net_positions(
        self, account: Account
    ) -> List[DerivativePosition]:
        account_params = {
            "ClientKey": account.client_key,
            "AccountKey": account.key,
            "$top": 100,
        }
        net_positions = [
            net_position
            for net_position in await self._get_all_pages(
                f"{self.configuration.saxo_url}port/v1/netpositions/",
                {
                    **account_params,
                    "FieldGroups": "NetPositionBase,NetPositionView,"
                    "DisplayAndFormat",
                },
            )
            if net_position["NetPositionBase"]["Amount"] != 0
        ]
        if not net_positions:
            return []

        pnl_by_net_position: Dict[str, float] = {}
        if any(
            PNL_IN_BASE_CURRENCY not in net_position["NetPositionView"]
            for net_position in net_positions
        ):
            for position in await self._get_all_pages(
                f"{self.configuration.saxo_url}port/v1/positions/",
                {**account_params, "FieldGroups": "PositionBase,PositionView"},
            ):
                pnl = position["PositionView"].get(PNL_IN_BASE_CURRENCY)
                if pnl is None:
                    continue
                net_position_id = position["NetPositionId"]
                pnl_by_net_position[net_position_id] = (
                    pnl_by_net_position.get(net_position_id, 0.0) + pnl
                )

        return [
            self._to_derivative_position(net_position, pnl_by_net_position)
            for net_position in net_positions
        ]

    def _to_derivative_position(
        self, net_position: Dict, pnl_by_net_position: Dict[str, float]
    ) -> DerivativePosition:
        net_position_id = net_position["NetPositionId"]
        base = net_position["NetPositionBase"]
        view = net_position["NetPositionView"]
        display = net_position.get("DisplayAndFormat", {})
        if "AverageOpenPrice" not in view or "CurrentPrice" not in view:
            raise SaxoException(
                f"Net position {net_position_id} has no open or current price"
            )
        pnl = view.get(
            PNL_IN_BASE_CURRENCY, pnl_by_net_position.get(net_position_id)
        )
        if pnl is None:
            self.logger.warning(
                f"No P&L in account currency for {net_position_id}"
            )
            pnl = 0.0
        return DerivativePosition(
            net_position_id=net_position_id,
            uic=base["Uic"],
            asset_type=base["AssetType"],
            symbol=display.get("Symbol", net_position_id),
            description=display.get("Description", net_position_id),
            direction=Direction.BUY if base["Amount"] > 0 else Direction.SELL,
            amount=abs(base["Amount"]),
            average_open_price=view["AverageOpenPrice"],
            current_price=view["CurrentPrice"],
            pnl_account_currency=pnl,
            decimals=display.get("Decimals", 2),
        )

    @staticmethod
    def _to_order_status(value: str) -> Union[OrderStatus, str]:
        try:
            return OrderStatus.get_value(value)
        except ValueError:
            return value

    @staticmethod
    def _to_duration_type(value: str) -> Union[OrderDurationType, str]:
        try:
            return OrderDurationType.get_value(value)
        except ValueError:
            return value

    @staticmethod
    def _to_open_order_type(value: str) -> Union[OpenOrderType, str]:
        try:
            return OpenOrderType.get_value(value)
        except ValueError:
            return value

    async def get_quote(self, saxo_uic: int, asset_type: str) -> Quote:
        response = await self._request(
            "GET",
            f"{self.configuration.saxo_url}trade/v1/infoprices/",
            params={
                "Uic": saxo_uic,
                "AssetType": asset_type,
                "FieldGroups": "Quote",
            },
        )
        self._check_response(response)
        quote = response.json().get("Quote", {})
        if "Bid" not in quote or "Ask" not in quote:
            raise SaxoException(
                f"No bid/ask available for {saxo_uic} ({asset_type})"
            )
        return Quote(
            bid=quote["Bid"],
            ask=quote["Ask"],
            market_state=quote.get("MarketState", ""),
        )

    async def get_session_capabilities(self) -> Dict:
        response = await self._request(
            "GET",
            f"{self.configuration.saxo_url}root/v1/sessions/capabilities",
        )
        self._check_response(response)
        return response.json()

    async def set_trade_level(self, trade_level: TradeLevel) -> None:
        response = await self._request(
            "PATCH",
            f"{self.configuration.saxo_url}root/v1/sessions/capabilities",
            json={"TradeLevel": trade_level},
        )
        if response.status_code >= 400:
            self._check_response(response)

    async def get_accounts(self):
        response = await self._request(
            "GET", f"{self.configuration.saxo_url}port/v1/accounts/me"
        )
        self._check_response(response)
        return response.json()

    async def get_account(self, account_key: str) -> Account:
        response = await self._request(
            "GET",
            f"{self.configuration.saxo_url}port/v1/accounts/{account_key}",
        )
        self._check_response(response)
        account = response.json()
        name = (
            "NoName"
            if "DisplayName" not in account
            else account["DisplayName"]
        )
        client_key = account["ClientKey"]

        response = await self._request(
            "GET",
            f"{self.configuration.saxo_url}port/v1/balances/"
            f"?AccountKey={account_key}&ClientKey={client_key}",
        )
        self._check_response(response)
        account_balance = response.json()

        return Account(
            key=account_key,
            name=name,
            fund=account_balance["TotalValue"],
            available_fund=account_balance["CashAvailableForTrading"],
            client_key=client_key,
        )

    async def get_price(self, saxo_uic: int, asset_type: str) -> float:
        response = await self._request(
            "GET",
            f"{self.configuration.saxo_url}trade/v1/infoprices/"
            f"?Uic={saxo_uic}&AssetType={asset_type}",
        )
        self._check_response(response)
        price = response.json()
        if price["Quote"]["MarketState"] == "Closed":
            self.logger.warning("Market is closed, price is set to 1")
            return 1.0
        return price["Quote"]["Ask"]

    async def set_order(
        self,
        account: Account,
        order: Order,
        saxo_uic: int,
        conditional_order: Optional[ConditionalOrder] = None,
        stop_price: Optional[float] = None,
    ) -> Any:
        if order.type == OrderType.LIMIT:
            order_type = "Limit"
        elif order.type == OrderType.OPEN_STOP:
            order_type = "StopIfTraded"
        elif order.type == OrderType.STOP:
            order_type = "Stop"
        elif order.type == OrderType.MARKET:
            order_type = "Market"
        else:
            order_type = "StopLimit"
        data: Dict[str, Any] = {
            "AccountKey": account.key,
            "Amount": order.quantity,
            "AssetType": order.asset_type,
            "BuySell": order.direction,
            "OrderDuration": {"DurationType": "GoodTillCancel"},
            "ManualOrder": True,
            "OrderType": order_type,
            "Uic": saxo_uic,
        }
        if order.type != OrderType.MARKET:
            data["OrderPrice"] = order.price
        if order.type == OrderType.STOP_LIMIT:
            data["OrderPrice"] = stop_price
            data["StopLimitPrice"] = order.price
        if order.type == OrderType.MARKET:
            data["OrderDuration"]["DurationType"] = "DayOrder"

        if conditional_order is not None:
            data["Orders"] = [
                {
                    "AccountKey": account.key,
                    "OrderType": "TriggerLimit",
                    "AssetType": conditional_order.asset_type,
                    "Uic": conditional_order.saxo_uic,
                    "OrderDuration": {"DurationType": "GoodTillCancel"},
                    "TriggerOrderData": {
                        "LowerPrice": conditional_order.price,
                        "PriceType": "LastTraded",
                    },
                    "ManualOrder": True,
                    "BuySell": (
                        Direction.SELL
                        if conditional_order.trigger == TriggerOrder.ABOVE
                        else Direction.BUY
                    ),
                }
            ]

        response = await self._request(
            "POST", f"{self.configuration.saxo_url}trade/v2/orders", json=data
        )
        self._check_order_response(response, data)
        return response.json()

    async def set_oco_order(
        self,
        account: Account,
        limit_order: Order,
        stop_order: Order,
        saxo_uic: str | int,
    ) -> Any:
        if limit_order.direction is None or stop_order.direction is None:
            raise SaxoException("OCO orders need a direction")
        data = {
            "Orders": [
                self._single_order(
                    account,
                    saxo_uic,
                    limit_order.asset_type,
                    limit_order.direction,
                    limit_order.quantity,
                    OpenOrderType.LIMIT,
                    limit_order.price,
                ),
                self._single_order(
                    account,
                    saxo_uic,
                    stop_order.asset_type,
                    stop_order.direction,
                    stop_order.quantity,
                    OpenOrderType.STOP_IF_TRADED,
                    stop_order.price,
                ),
            ]
        }
        return await self._place(data)

    @staticmethod
    def _order_duration(
        duration_type: Union[OrderDurationType, str],
        expiration: Optional[str] = None,
    ) -> Dict[str, Any]:
        duration: Dict[str, Any] = {"DurationType": duration_type}
        if expiration is not None:
            duration["ExpirationDateTime"] = expiration
        return duration

    async def modify_order_price(
        self,
        account: Account,
        position: DerivativePosition,
        stop: ProtectiveStop,
        new_price: float,
        new_limit_price: Optional[float] = None,
    ) -> Dict:
        data: Dict[str, Any] = {
            "AccountKey": account.key,
            "OrderId": stop.order_id,
            "Uic": position.uic,
            "AssetType": position.asset_type,
            "BuySell": stop.direction,
            "Amount": stop.amount,
            "OrderType": stop.order_type,
            "OrderPrice": new_price,
            "OrderDuration": self._order_duration(
                stop.duration_type, stop.expiration
            ),
            "ManualOrder": True,
        }
        if new_limit_price is not None:
            data["StopLimitPrice"] = new_limit_price
        response = await self._request(
            "PATCH", f"{self.configuration.saxo_url}trade/v2/orders", json=data
        )
        self._check_order_response(response, data)
        return response.json()

    def _single_order(
        self,
        account: Account,
        uic: str | int,
        asset_type: str,
        direction: Direction,
        amount: float,
        order_type: OpenOrderType,
        price: float,
        duration_type: Union[
            OrderDurationType, str
        ] = OrderDurationType.GOOD_TILL_CANCEL,
        expiration: Optional[str] = None,
    ) -> Dict[str, Any]:
        return {
            "AccountKey": account.key,
            "Amount": amount,
            "AssetType": asset_type,
            "BuySell": direction,
            "OrderDuration": self._order_duration(duration_type, expiration),
            "ManualOrder": True,
            "OrderPrice": price,
            "OrderType": order_type,
            "Uic": uic,
        }

    async def _place(self, data: Dict[str, Any]) -> Dict:
        response = await self._request(
            "POST", f"{self.configuration.saxo_url}trade/v2/orders", json=data
        )
        self._check_order_response(response, data)
        return response.json()

    async def set_stop_order(
        self,
        account: Account,
        uic: int,
        asset_type: str,
        direction: Direction,
        amount: float,
        price: float,
    ) -> str:
        response = await self._place(
            self._single_order(
                account,
                uic,
                asset_type,
                direction,
                amount,
                OpenOrderType.STOP_IF_TRADED,
                price,
            )
        )
        return str(response["OrderId"])

    async def set_limit_order(
        self,
        account: Account,
        uic: int,
        asset_type: str,
        direction: Direction,
        amount: float,
        price: float,
        duration_type: Union[OrderDurationType, str],
        expiration: Optional[str] = None,
    ) -> str:
        response = await self._place(
            self._single_order(
                account,
                uic,
                asset_type,
                direction,
                amount,
                OpenOrderType.LIMIT,
                price,
                duration_type,
                expiration,
            )
        )
        return str(response["OrderId"])

    async def set_oco_stop_and_limit(
        self,
        account: Account,
        uic: int,
        asset_type: str,
        direction: Direction,
        amount: float,
        stop_price: float,
        limit_price: float,
        limit_duration_type: Union[OrderDurationType, str],
        limit_expiration: Optional[str] = None,
    ) -> Tuple[str, str]:
        data = {
            "Orders": [
                self._single_order(
                    account,
                    uic,
                    asset_type,
                    direction,
                    amount,
                    OpenOrderType.LIMIT,
                    limit_price,
                    limit_duration_type,
                    limit_expiration,
                ),
                self._single_order(
                    account,
                    uic,
                    asset_type,
                    direction,
                    amount,
                    OpenOrderType.STOP_IF_TRADED,
                    stop_price,
                ),
            ]
        }
        orders = (await self._place(data))["Orders"]
        return str(orders[0]["OrderId"]), str(orders[1]["OrderId"])

    async def cancel_orders(
        self, account: Account, order_ids: List[str]
    ) -> Dict[str, Optional[str]]:
        response = await self._request(
            "DELETE",
            f"{self.configuration.saxo_url}trade/v2/orders/"
            f"{','.join(order_ids)}",
            params={"AccountKey": account.key},
        )
        self._check_order_response(response, {"OrderIds": order_ids})
        results: Dict[str, Optional[str]] = {
            order_id: None for order_id in order_ids
        }
        for order in response.json().get("Orders", []):
            error = order.get("ErrorInfo")
            if error:
                results[str(order["OrderId"])] = error.get(
                    "Message", error.get("ErrorCode", "cancel failed")
                )
        return results

    async def get_asset_detail(
        self, saxo_uic: str | int, asset_type: str
    ) -> Dict:
        key = (str(saxo_uic), asset_type)
        if key not in self.asset_detail_cache:
            self.asset_detail_cache[key] = await self._fetch_asset_detail(
                saxo_uic, asset_type
            )
        return self.asset_detail_cache[key]

    async def _fetch_asset_detail(
        self, saxo_uic: str | int, asset_type: str
    ) -> Dict:
        asset_http = await self._request(
            "GET",
            f"{self.configuration.saxo_url}ref/v1/instruments/details?"
            f"Uics={saxo_uic}&AssetTypes={asset_type}",
        )
        self._check_response(asset_http)
        asset = asset_http.json()
        if len(asset["Data"]) != 1:
            raise SaxoException(f"Nothing found for {saxo_uic}")
        return asset["Data"][0]

    async def get_report(
        self, account: Account, date_s: str
    ) -> List[ReportOrder]:
        response = await self._request(
            "GET",
            f"{self.configuration.saxo_url}cs/v1/audit/orderactivities/"
            f"?ClientKey={account.client_key}&AccountKey={account.key}"
            f"&status=FinalFill&FromDateTime={date_s}",
        )
        self._check_response(response)
        orders = []
        for data in response.json()["Data"]:
            date = datetime.fromisoformat(data["ActivityTime"])
            try:
                asset = await self.get_asset_detail(
                    data["Uic"], data["AssetType"]
                )
            except EmptyResponseException:
                self.logger.error(
                    f"No asset for {data['Uic']} {data['AssetType']} at {date}"
                )
                continue
            report_order = ReportOrder(
                code=asset["Symbol"].split(":")[0],
                price=data["AveragePrice"],
                name=asset["Description"],
                quantity=data["Amount"],
                direction=Direction.get_value(data["BuySell"]),
                asset_type=AssetType.get_value(asset["AssetType"]),
                currency=Currency.get_value(asset["CurrencyCode"]),
                date=date,
            )
            if report_order.asset_type not in [
                AssetType.STOCK,
                AssetType.CFDINDEX,
                AssetType.CFDFUTURE,
            ]:
                if "UnderlyingUic" in asset:
                    underlying_asset_type = (
                        asset["UnderlyingAssetType"]
                        if "UnderlyingAssetType" in asset
                        else ""
                    )
                    underlying_close = await self.get_historical_price(
                        asset["UnderlyingUic"],
                        asset_type=underlying_asset_type,
                        date=date,
                    )
                    underlying = Underlying(price=underlying_close)
                    report_order.underlying = underlying
            orders.append(report_order)
        return orders

    async def get_historical_price(
        self, saxo_uic: int, date: datetime, asset_type: str
    ) -> float:
        response = await self._request(
            "GET",
            f"{self.configuration.saxo_url}chart/v3/charts/?Uic={saxo_uic}"
            f"&AssetType={asset_type}&Horizon=1&Mode=From&"
            f"Count=2&Time={date.strftime('%Y-%m-%dT%H:%M:%SZ')}",
        )
        if response.status_code == 403 or response.status_code == 404:
            self.logger.warning(
                f"Can't rertrieve information for {saxo_uic} {asset_type}"
            )
            return 0.0
        self._check_response(response)
        data = response.json()["Data"]
        if len(data) == 0:
            return 0.0
        return get_price_from_saxo_data(data[0])

    def _get_historical_data_cache(self, horizon: int) -> Optional[TTLCache]:
        """
        Select the cache store for a given horizon.

        Returns None when the horizon is not cached.
        """
        if horizon in [30, 60, 1440, 10080]:
            return self.historical_data_cache
        if horizon == 5:
            return self.intraday_data_cache
        return None

    def _get_historical_data_cache_key(
        self,
        saxo_uic: str,
        asset_type: str,
        horizon: int,
        count: int,
        date: Optional[datetime],
    ) -> tuple:
        """
        Generate cache key for historical data.

        Args:
            saxo_uic: Asset identifier
            asset_type: Type of asset
            horizon: Time horizon in minutes
            count: Number of data points
            date: Optional date (if None, uses current time rounded to minute)

        Returns:
            Cache key tuple
        """
        if date:
            date_key = date.isoformat()
        else:
            now = datetime.now()
            # Round to nearest minute for cache sharing
            rounded = now.replace(second=0, microsecond=0)
            date_key = rounded.isoformat()
        return (saxo_uic, asset_type, horizon, count, date_key)

    async def get_historical_data(
        self,
        saxo_uic: str | int,
        asset_type: str,
        horizon: int,
        count: int,
        date: Optional[datetime] = None,
    ) -> List:
        """
        Get historical data for a specific asset
        First date is the newest and the list is sorted in a decremental way

        Caches data for horizon=30 (30min), horizon=60 (hourly),
        horizon=1440 (daily), and horizon=10080 (weekly) with 30min TTL,
        and horizon=5 (5min) with 5min TTL
        """
        # Convert to string if int provided (for compatibility)
        saxo_uic = str(saxo_uic)

        # Store original date for cache key
        original_date = date

        cache = self._get_historical_data_cache(horizon)
        if cache is not None:
            cache_key = self._get_historical_data_cache_key(
                saxo_uic, asset_type, horizon, count, original_date
            )

            if cache_key in cache:
                self.logger.debug(
                    f"Cache HIT for {saxo_uic} horizon={horizon} count={count}"
                )
                return cache[cache_key]

        max_items = 1200
        if date is None:
            date = datetime.now()
        real_count = count if count <= max_items else max_items
        offset = 0
        data = []
        while offset + real_count <= count:
            self.logger.debug(
                f"get_historical_data {saxo_uic}, horizon={horizon},"
                f" count={count}, realcount={real_count}, offset={offset}"
                f", {date}"
            )
            response = await self._request(
                "GET",
                f"{self.configuration.saxo_url}chart/v3/charts/?&Uic="
                f"{saxo_uic}&AssetType={asset_type}&Horizon={horizon}"
                f"&Mode=UpTo&Count={real_count}&"
                f"Time={date.strftime('%Y-%m-%dT%H:%M:00Z')}",
            )
            if response.status_code == 403 or response.status_code == 404:
                self.logger.warning(
                    f"Can't rertrieve information for {saxo_uic} {asset_type}"
                )
                return []
            self._check_response(response)
            tmp_data = response.json()["Data"]
            for d in tmp_data:
                try:
                    d["Time"] = datetime.strptime(
                        d["Time"], "%Y-%m-%dT%H:%M:%S.%fZ"
                    )
                except ValueError:
                    d["Time"] = datetime.strptime(
                        d["Time"], "%Y-%m-%dT%H:%M:%SZ"
                    )
            data += sorted(tmp_data, key=lambda x: x["Time"], reverse=True)
            offset += real_count
            real_count = (
                count - offset if count - offset < max_items else max_items
            )
            date = (
                data[-1]["Time"]
                if data[-1]["Time"] is not None
                else datetime.now()
            )
            if real_count == 0:
                break

        # Store in cache if applicable
        if cache is not None:
            cache_key = self._get_historical_data_cache_key(
                saxo_uic, asset_type, horizon, count, original_date
            )
            cache[cache_key] = data
            self.logger.debug(
                f"Cache STORED for {saxo_uic} horizon={horizon} count={count}"
            )

        return data

    async def get_trading_days(
        self, saxo_uic: str, asset_type: str, start: date, end: date
    ) -> Set[date]:
        """Days on which the asset was quoted, from start to end included.

        Raises ValueError when the history does not go back to start: a day
        without quote could then not be told from a closed one.
        """
        if start > end:
            return set()
        # At most one daily candle a day, and a week of margin: each page of
        # get_historical_data repeats the last candle of the previous one
        count = (end - start).days + 7
        data = await self.get_historical_data(
            saxo_uic,
            asset_type,
            1440,
            count,
            datetime.combine(end, time(23, 59)),
        )
        days = {candle["Time"].date() for candle in data}
        if not days or min(days) > start:
            raise ValueError(
                f"No daily candles back to {start} for {saxo_uic} {asset_type}"
            )
        return {day for day in days if start <= day <= end}

    def _check_order_response(
        self, response: httpx.Response, payload: Dict[str, Any]
    ) -> None:
        status = response.status_code
        if status < 400:
            try:
                response.json()
            except ValueError:
                raise OrderOutcomeUnknown(
                    f"{OUTCOME_UNKNOWN}: HTTP {status} with an unreadable "
                    "body: "
                    f"{response.text[:MAX_LOGGED_BODY_LENGTH]!r}"
                )
        if status < 400 or status == 401:
            self._check_response(response)
            return
        body = response.text[:MAX_LOGGED_BODY_LENGTH]
        correlation = response.headers.get("X-Correlation", "n/a")
        self.logger.error(
            f"Saxo order request failed: HTTP {status}, "
            f"X-Correlation={correlation}, body={body!r}, payload={payload}"
        )
        message = f"HTTP {status} (X-Correlation={correlation})"
        if status >= 500:
            raise OrderOutcomeUnknown(f"{OUTCOME_UNKNOWN}: {message}: {body}")
        if body == "":
            raise EmptyResponseException(f"{message} with an empty body")
        try:
            json = response.json()
        except ValueError:
            raise httpx.HTTPStatusError(
                f"{message}: {body}",
                request=response.request,
                response=response,
            )
        if isinstance(json, dict) and "PreTradeDisclaimers" in json:
            raise SaxoException(
                f"{message}: pre-trade disclaimers required: "
                f"{json['PreTradeDisclaimers']}"
            )
        if isinstance(json, dict) and "ErrorInfo" in json:
            error_info = json["ErrorInfo"]
            raise SaxoException(
                f"{message}: {error_info.get('ErrorCode')}: "
                f"{error_info.get('Message')}"
            )
        raise httpx.HTTPStatusError(
            f"{message}: {body}", request=response.request, response=response
        )

    @staticmethod
    def _check_response(response: httpx.Response) -> None:
        if response.status_code == 401:
            raise SaxoException("The access_token is expired")
        if response.status_code == 429:
            logger.warning(f"Rate limiting: {response.headers}")
        if response.text == "":
            raise EmptyResponseException()
        try:
            json = response.json()
        except ValueError:
            response.raise_for_status()
            raise SaxoException(
                f"Saxo returned a non-JSON body ({response.status_code})"
            )
        if "ErrorInfo" in json:
            raise SaxoException(json["ErrorInfo"]["Message"])
        if response.status_code == 400:
            raise SaxoException(json)
        response.raise_for_status()

    @staticmethod
    async def _wait_for_rate_limit(response: httpx.Response) -> None:
        for remaining_key, reset_key in RATE_LIMITING_KEYS:
            if (
                remaining_key in response.headers
                and int(response.headers[remaining_key]) <= 1
            ):
                wait_time = int(response.headers[reset_key]) + 1
                logger.warning(f"Rate limiting: wait {wait_time}")
                await asyncio.sleep(wait_time)
