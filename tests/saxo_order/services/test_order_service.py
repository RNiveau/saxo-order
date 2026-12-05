from unittest.mock import MagicMock

import pytest

from client.saxo_client import SaxoClient
from model import (
    Account,
    Direction,
    OpenOrder,
    OpenOrderType,
    Order,
    OrderStatus,
    OrderType,
)
from saxo_order.services.order_service import OrderService
from utils.exception import SaxoException


def _buy_order(account_key: str, amount: float, price: float) -> OpenOrder:
    return OpenOrder(
        order_id="order",
        account_key=account_key,
        uic=1,
        asset_type="Stock",
        direction=Direction.BUY,
        open_order_type=OpenOrderType.LIMIT,
        price=price,
        amount=amount,
        status=OrderStatus.WORKING,
        duration_type="GoodTillCancel",
    )


@pytest.fixture
def mock_client():
    """Mock SaxoClient for testing."""
    return MagicMock(spec=SaxoClient)


@pytest.fixture
def mock_configuration():
    """Mock Configuration for testing."""
    return MagicMock()


@pytest.fixture
def order_service(mock_client, mock_configuration):
    """Create OrderService instance with mocked dependencies."""
    return OrderService(mock_client, mock_configuration)


@pytest.fixture
def mock_account():
    """Mock Account for testing."""
    return Account(
        key="test-account-123",
        name="Test Account",
        fund=10000.0,
        available_fund=8000.0,
    )


@pytest.fixture
def mock_asset():
    """Mock asset data from Saxo API."""
    return {
        "Identifier": 12345,
        "Description": "Test Stock Inc.",
        "AssetType": "Stock",
        "CurrencyCode": "EUR",
    }


class TestOrderService:
    async def test_create_order_success(
        self, order_service, mock_client, mock_account, mock_asset
    ):
        """Test successful order creation."""
        mock_client.get_asset.return_value = mock_asset
        mock_client.get_accounts.return_value = {
            "Data": [{"AccountKey": mock_account.key}]
        }
        mock_client.get_account.return_value = mock_account
        mock_client.get_open_orders.return_value = []
        mock_client.get_total_amount.return_value = 100000.0
        mock_client.set_order.return_value = {"OrderId": "ORD-123"}

        result = await order_service.create_order(
            code="TEST",
            price=100.0,
            quantity=5,
            order_type=OrderType.LIMIT,
            direction=Direction.BUY,
            stop=95.0,
            objective=115.0,
            account_key=mock_account.key,
        )

        assert result["success"] is True
        assert result["order"].code == "TEST"
        assert result["order"].price == 100.0
        assert result["order"].quantity == 5
        assert result["account"].key == mock_account.key
        mock_client.set_order.assert_called_once()

    async def test_create_order_market_type(
        self, order_service, mock_client, mock_account, mock_asset
    ):
        """Test order creation with market order type."""
        mock_client.get_asset.return_value = mock_asset
        mock_client.get_price.return_value = 105.5
        mock_client.get_accounts.return_value = {
            "Data": [{"AccountKey": mock_account.key}]
        }
        mock_client.get_account.return_value = mock_account
        mock_client.get_open_orders.return_value = []
        mock_client.get_total_amount.return_value = 100000.0
        mock_client.set_order.return_value = {"OrderId": "ORD-124"}

        result = await order_service.create_order(
            code="TEST",
            price=100.0,
            quantity=5,
            order_type=OrderType.MARKET,
            direction=Direction.BUY,
            stop=95.0,
            objective=120.0,
            account_key=mock_account.key,
        )

        assert result["order"].price == 105.5
        mock_client.get_price.assert_called_once_with(
            mock_asset["Identifier"], mock_asset["AssetType"]
        )

    async def test_create_order_validation_failure(
        self, order_service, mock_client, mock_account, mock_asset
    ):
        """A buy order larger than the account fund is rejected before it
        ever reaches Saxo."""
        mock_client.get_asset.return_value = mock_asset
        mock_client.get_accounts.return_value = {
            "Data": [{"AccountKey": mock_account.key}]
        }
        mock_client.get_account.return_value = mock_account
        mock_client.get_open_orders.return_value = []
        mock_client.get_total_amount.return_value = 10_000_000.0

        # 100 * 5000 = 500_000, far beyond the account's 10_000 fund.
        with pytest.raises(SaxoException, match="Not enough money"):
            await order_service.create_order(
                code="TEST",
                price=5000.0,
                quantity=100,
                order_type=OrderType.LIMIT,
                direction=Direction.BUY,
                stop=4900.0,
                objective=5500.0,
                account_key=mock_account.key,
            )

        mock_client.set_order.assert_not_called()

    async def test_create_oco_order_success(
        self, order_service, mock_client, mock_account, mock_asset
    ):
        """Test successful OCO order creation."""
        mock_client.get_asset.return_value = mock_asset
        mock_client.get_accounts.return_value = {
            "Data": [{"AccountKey": mock_account.key}]
        }
        mock_client.get_account.return_value = mock_account
        mock_client.get_open_orders.return_value = []
        mock_client.get_total_amount.return_value = 10000.0
        mock_client.set_oco_order.return_value = {"OrderId": "OCO-123"}

        result = await order_service.create_oco_order(
            code="TEST",
            quantity=10,
            limit_price=105.0,
            limit_direction=Direction.SELL,
            stop_price=95.0,
            stop_direction=Direction.SELL,
            stop=90.0,
            objective=110.0,
            account_key=mock_account.key,
        )

        assert result["success"] is True
        assert result["limit_order"].price == 105.0
        assert result["stop_order"].price == 95.0
        mock_client.set_oco_order.assert_called_once()

    async def test_create_stop_limit_order_success(
        self, order_service, mock_client, mock_account, mock_asset
    ):
        """Test successful stop-limit order creation."""
        mock_client.get_asset.return_value = mock_asset
        mock_client.get_accounts.return_value = {
            "Data": [{"AccountKey": mock_account.key}]
        }
        mock_client.get_account.return_value = mock_account
        mock_client.get_open_orders.return_value = []
        mock_client.get_total_amount.return_value = 100000.0
        mock_client.set_order.return_value = {"OrderId": "SL-123"}

        result = await order_service.create_stop_limit_order(
            code="TEST",
            quantity=5,
            limit_price=100.0,
            stop_price=95.0,
            stop=90.0,
            objective=115.0,
            account_key=mock_account.key,
        )

        assert result["success"] is True
        assert result["order"].type == OrderType.STOP_LIMIT
        assert result["order"].direction == Direction.BUY
        mock_client.set_order.assert_called_once()

    async def test_get_account_by_key(
        self, order_service, mock_client, mock_account
    ):
        """Test getting account by key."""
        mock_client.get_accounts.return_value = {
            "Data": [
                {"AccountKey": mock_account.key, "AccountId": "ACC-1"},
                {"AccountKey": "other-key", "AccountId": "ACC-2"},
            ]
        }
        mock_client.get_account.return_value = mock_account

        account = await order_service._get_account(mock_account.key)

        assert account.key == mock_account.key
        mock_client.get_account.assert_called_once_with(mock_account.key)

    async def test_get_account_default(
        self, order_service, mock_client, mock_account
    ):
        """Test getting default account when no key provided."""
        mock_client.get_accounts.return_value = {
            "Data": [{"AccountKey": mock_account.key}]
        }
        mock_client.get_account.return_value = mock_account

        account = await order_service._get_account(None)

        assert account.key == mock_account.key

    async def test_get_account_not_found(self, order_service, mock_client):
        """Test exception when account not found."""
        mock_client.get_accounts.return_value = {
            "Data": [{"AccountKey": "different-key"}]
        }

        with pytest.raises(SaxoException) as exc_info:
            await order_service._get_account("non-existent-key")

        assert "not found" in str(exc_info.value)

    async def test_get_account_no_accounts(self, order_service, mock_client):
        """Test exception when no accounts available."""
        mock_client.get_accounts.return_value = {"Data": []}

        with pytest.raises(SaxoException) as exc_info:
            await order_service._get_account(None)

        assert "No accounts available" in str(exc_info.value)

    async def test_validate_buy_order_success(
        self, order_service, mock_client, mock_account
    ):
        """An order passing all three rules validates without raising:
        ratio 2.0 (>= 1.1), 1000 within the 10_000 fund, and 1000 under
        10% of the 100_000 total amount."""
        mock_client.get_open_orders.return_value = []
        mock_client.get_total_amount.return_value = 100_000.0

        order = Order(
            code="TEST",
            price=100.0,
            quantity=10,
            stop=95.0,
            objective=110.0,
        )

        await order_service._validate_buy_order(mock_account, order)

    @pytest.mark.parametrize(
        "objective, open_orders, total_amount, expected_error",
        [
            # (105 - 100) / (100 - 95) = 1.0, below the 1.1 minimum.
            (105.0, [], 100_000.0, "Ratio earn / lost"),
            # 1000 needed, but 9500 of the 10_000 fund is already
            # committed to other open buy orders on this account.
            (
                110.0,
                [_buy_order("test-account-123", 95, 100.0)],
                100_000.0,
                "Not enough money",
            ),
            # 1000 is more than 10% of a 5000 total amount.
            (110.0, [], 5_000.0, "can't be greater than 10%"),
        ],
        ids=["ratio_too_low", "fund_exhausted", "position_too_large"],
    )
    async def test_validate_buy_order_rejects_rule_breach(
        self,
        order_service,
        mock_client,
        mock_account,
        objective,
        open_orders,
        total_amount,
        expected_error,
    ):
        """Each of the three rules in apply_rules blocks the order."""
        mock_client.get_open_orders.return_value = open_orders
        mock_client.get_total_amount.return_value = total_amount

        order = Order(
            code="TEST",
            price=100.0,
            quantity=10,
            stop=95.0,
            objective=objective,
        )

        with pytest.raises(SaxoException, match=expected_error):
            await order_service._validate_buy_order(mock_account, order)
