from typing import Any, Dict
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from api.dependencies import (
    get_break_even_service,
    get_configuration,
    get_saxo_client,
)
from api.main import app
from client.saxo_client import SaxoClient
from model import (
    Account,
    BreakEvenResult,
    DerivativePosition,
    Direction,
    OpenOrder,
    OpenOrderType,
    OrderStatus,
    Quote,
    StopChange,
)
from utils.exception import (
    BreakEvenInProgress,
    BreakEvenNotAllowed,
    BreakEvenRejected,
    DerivativesAccountNotConfigured,
    PositionNotFound,
    SaxoException,
)

client = TestClient(app, base_url="http://localhost")


def _position(
    net_position_id: str, uic: int, pnl: float, **kwargs: Any
) -> DerivativePosition:
    values: Dict[str, Any] = dict(
        net_position_id=net_position_id,
        uic=uic,
        asset_type="CfdOnIndex",
        symbol="GER40.I",
        description="Germany 40",
        direction=Direction.BUY,
        amount=2,
        average_open_price=24150.0,
        current_price=24238.0,
        pnl_account_currency=pnl,
        decimals=1,
    )
    values.update(kwargs)
    return DerivativePosition(**values)


@pytest.fixture
def saxo() -> MagicMock:
    saxo = MagicMock(spec=SaxoClient)
    saxo.get_accounts = AsyncMock(
        return_value={
            "Data": [
                {
                    "AccountId": "CFD-001",
                    "AccountKey": "cfd-key",
                    "Currency": "EUR",
                }
            ]
        }
    )
    saxo.get_account = AsyncMock(
        return_value=Account(key="cfd-key", name="CFD", client_key="ck")
    )
    saxo.get_asset_detail = AsyncMock(return_value={"TickSize": 1.0})
    saxo.get_net_positions = AsyncMock(
        return_value=[
            _position("211_CfdOnIndex", 211, 176.0),
            _position(
                "4912_CfdOnIndex",
                4912,
                98.9,
                symbol="US100.I",
                description="US Tech 100",
                direction=Direction.SELL,
                amount=1,
                average_open_price=21020.0,
                current_price=20905.0,
            ),
        ]
    )
    saxo.get_open_orders = AsyncMock(
        return_value=[
            OpenOrder(
                order_id="5001",
                account_key="cfd-key",
                uic=211,
                asset_type="CfdOnIndex",
                direction=Direction.SELL,
                open_order_type=OpenOrderType.STOP_IF_TRADED,
                price=24090.0,
                amount=2,
                status=OrderStatus.WORKING,
                duration_type="GoodTillCancel",
            )
        ]
    )
    return saxo


@pytest.fixture
def configuration() -> MagicMock:
    configuration = MagicMock()
    configuration.derivatives_account_id = "CFD-001"
    configuration.break_even_offset_points = 2.0
    return configuration


@pytest.fixture(autouse=True)
def overrides(saxo, configuration):
    app.dependency_overrides[get_saxo_client] = lambda: saxo
    app.dependency_overrides[get_configuration] = lambda: configuration
    yield
    app.dependency_overrides.clear()


class TestGetDerivativePositions:
    def test_positions_with_total_pnl(self):
        response = client.get("/api/positions/derivatives")

        assert response.status_code == 200
        body = response.json()
        assert body["account_id"] == "CFD-001"
        assert body["account_name"] == "CFD"
        assert body["currency"] == "EUR"
        assert body["break_even_offset_points"] == 2.0
        assert body["total_pnl"] == pytest.approx(274.9)
        long, short = body["positions"]
        assert long == {
            "net_position_id": "211_CfdOnIndex",
            "symbol": "GER40.I",
            "description": "Germany 40",
            "exchange": "saxo",
            "asset_type": "CfdOnIndex",
            "direction": "Buy",
            "amount": 2.0,
            "average_open_price": 24150.0,
            "current_price": 24238.0,
            "pnl_points": 88.0,
            "pnl_account_currency": 176.0,
            "decimals": 1,
            "stop_prices": [24090.0],
            "break_even_price": 24152.0,
            "status": "eligible",
            "status_reason": None,
            "creates_standalone_stop": False,
        }
        assert short["direction"] == "Sell"
        assert short["pnl_points"] == 115.0
        assert short["stop_prices"] == []
        assert short["break_even_price"] == 21018.0
        assert short["creates_standalone_stop"] is True
        assert "updated_at" in body

    def test_empty_list(self, saxo):
        saxo.get_net_positions.return_value = []

        response = client.get("/api/positions/derivatives")

        assert response.status_code == 200
        assert response.json()["positions"] == []
        assert response.json()["total_pnl"] == 0

    def test_only_the_configured_account_is_queried(self, saxo):
        client.get("/api/positions/derivatives")

        account = saxo.get_net_positions.await_args.args[0]
        assert account.key == "cfd-key"

    @pytest.mark.parametrize(
        "account_id, detail",
        [
            (None, "Derivatives account not configured"),
            ("UNKNOWN", "Derivatives account UNKNOWN not found"),
        ],
    )
    def test_account_not_configured(self, configuration, account_id, detail):
        configuration.derivatives_account_id = account_id

        response = client.get("/api/positions/derivatives")

        assert response.status_code == 503
        assert response.json()["detail"] == detail

    def test_saxo_error(self, saxo):
        saxo.get_net_positions.side_effect = SaxoException(
            "The access_token is expired"
        )

        response = client.get("/api/positions/derivatives")

        assert response.status_code == 400
        assert response.json()["detail"] == "The access_token is expired"


BE_URL = "/api/positions/derivatives/211_CfdOnIndex/break-even"


class TestMoveToBreakEven:
    def test_moves_the_stop(self, saxo):
        saxo.get_quote = AsyncMock(
            return_value=Quote(bid=24237.0, ask=24238.0, market_state="Open")
        )
        saxo.modify_order_price = AsyncMock(return_value={})

        response = client.post(BE_URL)

        assert response.status_code == 200
        assert response.json() == {
            "net_position_id": "211_CfdOnIndex",
            "break_even_price": 24152.0,
            "stop": {
                "order_id": "5001",
                "previous_price": 24090.0,
                "new_price": 24152.0,
            },
            "standalone_stop_created": False,
        }

    def test_created_standalone_stop(self):
        service = MagicMock()
        service.apply_break_even = AsyncMock(
            return_value=BreakEvenResult(
                net_position_id="211_CfdOnIndex",
                break_even_price=24152.0,
                stop=StopChange("9001", None, 24152.0),
                standalone_stop_created=True,
            )
        )
        app.dependency_overrides[get_break_even_service] = lambda: service

        response = client.post(BE_URL)

        assert response.status_code == 200
        assert response.json()["stop"]["previous_price"] is None
        assert response.json()["standalone_stop_created"] is True

    @pytest.mark.parametrize(
        "error, status",
        [
            (PositionNotFound("position no longer open"), 404),
            (BreakEvenNotAllowed("already at break-even"), 409),
            (BreakEvenNotAllowed("price not beyond break-even (24152)"), 409),
            (BreakEvenNotAllowed("several stops: manage manually"), 409),
            (
                BreakEvenNotAllowed(
                    "stop size (1) differs from position size (2)"
                ),
                409,
            ),
            (BreakEvenInProgress("break-even already in progress"), 409),
            (BreakEvenRejected("Price too close to market"), 400),
            (
                BreakEvenRejected(
                    "take-profit lost (24400): too close to market"
                ),
                400,
            ),
            (
                DerivativesAccountNotConfigured(
                    "Derivatives account not configured"
                ),
                503,
            ),
        ],
    )
    def test_error_mapping(self, error, status):
        service = MagicMock()
        service.apply_break_even = AsyncMock(side_effect=error)
        app.dependency_overrides[get_break_even_service] = lambda: service

        response = client.post(BE_URL)

        assert response.status_code == status
        assert response.json()["detail"] == str(error)
