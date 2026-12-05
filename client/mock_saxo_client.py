"""
Mock Saxo client for local development without authentication.
"""

import datetime
from typing import Any, Dict, List, Optional, Tuple, Union

from model import (
    Account,
    DerivativePosition,
    Direction,
    OpenOrder,
    OpenOrderType,
    OrderDurationType,
    OrderStatus,
    ProtectiveStop,
    Quote,
)


class MockSaxoClient:
    """Mock Saxo client that returns demo data."""

    def __init__(self, *args, **kwargs):
        """Initialize mock client (accepts any args for compatibility)."""
        pass

    async def __aenter__(self) -> "MockSaxoClient":
        return self

    async def __aexit__(self, *exc_info: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        pass

    async def get_accounts(self) -> Dict[str, Any]:
        """Return mock accounts list in Saxo API format."""
        return {
            "Data": [
                {
                    "AccountKey": "MOCK-ACC-001",
                    "AccountId": "LIVE-001",
                    "AccountType": "Normal",
                    "Active": True,
                    "Currency": "USD",
                },
                {
                    "AccountKey": "MOCK-ACC-002",
                    "AccountId": "LIVE-002",
                    "AccountType": "Trading",
                    "Active": True,
                    "Currency": "USD",
                },
                {
                    "AccountKey": "MOCK-CFD",
                    "AccountId": "CFD-001",
                    "AccountType": "Normal",
                    "Active": True,
                    "Currency": "EUR",
                },
            ]
        }

    async def get_account(self, account_key: str) -> Account:
        """Return mock account with balance."""
        if account_key == "MOCK-CFD":
            return Account(
                key=account_key,
                name="CFD Account",
                fund=20000.00,
                available_fund=15000.00,
                client_key="MOCK-CLIENT",
            )
        if account_key == "MOCK-ACC-002":
            return Account(
                key=account_key,
                name="Trading Account",
                fund=250000.00,
                available_fund=185000.00,
            )
        else:
            return Account(
                key=account_key,
                name="Main Account",
                fund=150000.00,
                available_fund=95000.00,
            )

    async def get_orders(self, account_key: str) -> List[Dict[str, Any]]:
        """Return mock open orders."""
        if account_key == "MOCK-CFD":
            return []
        if account_key == "MOCK-ACC-002":
            return [
                {
                    "OrderId": "ORDER-002-1",
                    "Symbol": "AAPL:xnas",
                    "BuySell": "Buy",
                    "Amount": 100,
                    "Price": 150.00,
                    "OrderType": "Limit",
                    "Status": "Working",
                },
                {
                    "OrderId": "ORDER-002-2",
                    "Symbol": "GOOGL:xnas",
                    "BuySell": "Buy",
                    "Amount": 50,
                    "Price": 100.00,
                    "OrderType": "Limit",
                    "Status": "Working",
                },
            ]
        else:
            return [
                {
                    "OrderId": "ORDER-001-1",
                    "Symbol": "MSFT:xnas",
                    "BuySell": "Buy",
                    "Amount": 75,
                    "Price": 200.00,
                    "OrderType": "Limit",
                    "Status": "Working",
                },
                {
                    "OrderId": "ORDER-001-2",
                    "Symbol": "TSLA:xnas",
                    "BuySell": "Buy",
                    "Amount": 25,
                    "Price": 180.00,
                    "OrderType": "Limit",
                    "Status": "Working",
                },
            ]

    async def get_net_positions(
        self, account: Account
    ) -> List[DerivativePosition]:
        if account.key != "MOCK-CFD":
            return []
        return [
            DerivativePosition(
                net_position_id="211_CfdOnIndex",
                uic=211,
                asset_type="CfdOnIndex",
                symbol="GER40.I",
                description="Germany 40",
                direction=Direction.BUY,
                amount=2,
                average_open_price=24150.0,
                current_price=24238.0,
                pnl_account_currency=176.0,
                decimals=1,
            ),
            DerivativePosition(
                net_position_id="4912_CfdOnIndex",
                uic=4912,
                asset_type="CfdOnIndex",
                symbol="US100.I",
                description="US Tech 100",
                direction=Direction.SELL,
                amount=1,
                average_open_price=21020.0,
                current_price=20905.0,
                pnl_account_currency=98.9,
                decimals=1,
            ),
        ]

    async def get_open_orders(self) -> List[OpenOrder]:
        """Return all open orders of every mock account."""
        return [
            self._limit_buy("ORDER-001-1", "MOCK-ACC-001", 75, 200.00),
            self._limit_buy("ORDER-001-2", "MOCK-ACC-001", 25, 180.00),
            self._limit_buy("ORDER-002-1", "MOCK-ACC-002", 100, 150.00),
            self._limit_buy("ORDER-002-2", "MOCK-ACC-002", 50, 100.00),
            OpenOrder(
                order_id="5001",
                account_key="MOCK-CFD",
                uic=211,
                asset_type="CfdOnIndex",
                direction=Direction.SELL,
                open_order_type=OpenOrderType.STOP_IF_TRADED,
                price=24090.0,
                amount=2,
                status=OrderStatus.WORKING,
                duration_type=OrderDurationType.GOOD_TILL_CANCEL,
            ),
            OpenOrder(
                order_id="5002",
                account_key="MOCK-CFD",
                uic=4912,
                asset_type="CfdOnIndex",
                direction=Direction.BUY,
                open_order_type=OpenOrderType.STOP_IF_TRADED,
                price=21018.0,
                amount=1,
                status=OrderStatus.WORKING,
                duration_type=OrderDurationType.GOOD_TILL_CANCEL,
            ),
        ]

    @staticmethod
    def _limit_buy(
        order_id: str, account_key: str, amount: float, price: float
    ) -> OpenOrder:
        return OpenOrder(
            order_id=order_id,
            account_key=account_key,
            uic=0,
            asset_type="Stock",
            direction=Direction.BUY,
            open_order_type=OpenOrderType.LIMIT,
            price=price,
            amount=amount,
            status=OrderStatus.WORKING,
            duration_type=OrderDurationType.GOOD_TILL_CANCEL,
        )

    async def get_asset_detail(
        self, saxo_uic: str | int, asset_type: str
    ) -> Dict:
        return {"Uic": saxo_uic, "AssetType": asset_type, "TickSize": 1.0}

    async def get_quote(self, saxo_uic: int, asset_type: str) -> Quote:
        prices = {211: (24237.0, 24238.0), 4912: (20904.0, 20905.0)}
        bid, ask = prices.get(saxo_uic, (100.0, 100.5))
        return Quote(bid=bid, ask=ask, market_state="Open")

    async def modify_order_price(
        self,
        account: Account,
        position: DerivativePosition,
        stop: ProtectiveStop,
        new_price: float,
        new_limit_price: Optional[float] = None,
    ) -> Dict:
        return {"OrderId": stop.order_id}

    async def set_stop_order(
        self,
        account: Account,
        uic: int,
        asset_type: str,
        direction: Direction,
        amount: float,
        price: float,
    ) -> str:
        return "MOCK-STOP"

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
        return "MOCK-LIMIT"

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
        return "MOCK-LIMIT", "MOCK-STOP"

    async def cancel_orders(
        self, account: Account, order_ids: List[str]
    ) -> Dict[str, Optional[str]]:
        return {order_id: None for order_id in order_ids}

    async def get_asset(self, code: str, market: Optional[str] = None) -> Dict:
        """Return mock asset data."""
        return {
            "Identifier": 12345,
            "Symbol": f"{code}:{market}" if market else code,
            "AssetType": "Stock",
        }

    async def get_historical_data(
        self,
        saxo_uic: str | int,
        asset_type: str,
        horizon: int,
        count: int,
        date: Optional[datetime.datetime] = None,
    ) -> List:
        """Return mock historical data."""
        return []
