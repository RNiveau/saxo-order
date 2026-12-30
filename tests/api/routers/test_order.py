from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from api.dependencies import (
    get_configuration,
    get_gsheet_client,
    get_saxo_client,
)
from api.main import app
from client.saxo_client import SaxoClient

client = TestClient(app, base_url="http://localhost")


@pytest.fixture(autouse=True)
def mock_dependencies():
    """Mock order endpoint dependencies."""
    mock_saxo = MagicMock(spec=SaxoClient)
    mock_config = MagicMock()
    mock_gsheet = MagicMock()

    app.dependency_overrides[get_saxo_client] = lambda: mock_saxo
    app.dependency_overrides[get_configuration] = lambda: mock_config
    app.dependency_overrides[get_gsheet_client] = lambda: mock_gsheet
    yield
    app.dependency_overrides.clear()


class TestOrderEndpoint:
    def test_create_order_invalid_price(self):
        """Test order creation with negative price."""
        response = client.post(
            "/api/orders",
            json={
                "code": "TEST",
                "price": -100.0,
                "quantity": 10,
                "order_type": "limit",
                "direction": "Buy",
            },
        )
        assert response.status_code == 422
        assert "price" in response.text.lower()

    def test_create_order_missing_quantity(self):
        """Test order creation with missing quantity field."""
        response = client.post(
            "/api/orders",
            json={
                "code": "TEST",
                "price": 100.0,
                "order_type": "limit",
                "direction": "Buy",
            },
        )
        assert response.status_code == 422
        assert "quantity" in response.text.lower()

    def test_create_order_invalid_order_type(self):
        """Test order creation with invalid order type."""
        response = client.post(
            "/api/orders",
            json={
                "code": "TEST",
                "price": 100.0,
                "quantity": 10,
                "order_type": "invalid_type",
                "direction": "Buy",
            },
        )
        assert response.status_code == 422
        assert "order_type" in response.text.lower()

    def test_create_order_invalid_direction(self):
        """Test order creation with invalid direction."""
        response = client.post(
            "/api/orders",
            json={
                "code": "TEST",
                "price": 100.0,
                "quantity": 10,
                "order_type": "limit",
                "direction": "sideways",
            },
        )
        assert response.status_code == 422
        assert "direction" in response.text.lower()

    def test_create_order_zero_quantity(self):
        """Test order creation with zero quantity."""
        response = client.post(
            "/api/orders",
            json={
                "code": "TEST",
                "price": 100.0,
                "quantity": 0,
                "order_type": "limit",
                "direction": "Buy",
            },
        )
        assert response.status_code == 422
        assert "quantity" in response.text.lower()


class TestOcoOrderEndpoint:
    def test_create_oco_order_missing_fields(self):
        """Test OCO order creation with missing required fields."""
        response = client.post(
            "/api/orders/oco",
            json={
                "code": "TEST",
                "quantity": 10,
                "limit_price": 105.0,
            },
        )
        assert response.status_code == 422


class TestStopLimitOrderEndpoint:
    def test_create_stop_limit_order_missing_fields(self):
        """Test stop-limit order creation with missing stop_price."""
        response = client.post(
            "/api/orders/stop-limit",
            json={
                "code": "TEST",
                "quantity": 10,
                "limit_price": 100.0,
            },
        )
        assert response.status_code == 422
        assert "stop_price" in response.text.lower()
