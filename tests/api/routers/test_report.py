from datetime import datetime
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from api.dependencies import (
    get_binance_report_service,
    get_ouinex_report_service,
    get_report_service,
)
from api.main import app
from api.services.binance_report_service import BinanceReportService
from api.services.ouinex_report_service import OuinexReportService
from api.services.report_service import LongTermSheetError, ReportService
from model import Direction, ReportOrder

client = TestClient(app, base_url="http://localhost")


@pytest.fixture(autouse=True)
def mock_report_services():
    """Override the three report services with mocks returning no orders."""
    saxo = MagicMock(spec=ReportService)
    saxo.get_orders_report.return_value = []
    binance = MagicMock(spec=BinanceReportService)
    binance.get_orders_report.return_value = []
    ouinex = MagicMock(spec=OuinexReportService)
    ouinex.get_orders_report.return_value = []

    app.dependency_overrides[get_report_service] = lambda: saxo
    app.dependency_overrides[get_binance_report_service] = lambda: binance
    app.dependency_overrides[get_ouinex_report_service] = lambda: ouinex
    yield saxo, binance, ouinex
    app.dependency_overrides.clear()


class TestReportRouting:
    def test_ouinex_account_selects_ouinex_service(self, mock_report_services):
        saxo, binance, ouinex = mock_report_services

        response = client.get(
            "/api/report/orders",
            params={"account_id": "ouinex_main", "from_date": "2024-01-01"},
        )

        assert response.status_code == 200
        ouinex.get_orders_report.assert_called_once_with(
            "ouinex_main", "2024-01-01"
        )
        binance.get_orders_report.assert_not_called()
        saxo.get_orders_report.assert_not_called()

    def test_binance_account_selects_binance_service(
        self, mock_report_services
    ):
        saxo, binance, ouinex = mock_report_services

        response = client.get(
            "/api/report/orders",
            params={"account_id": "binance_main", "from_date": "2024-01-01"},
        )

        assert response.status_code == 200
        binance.get_orders_report.assert_called_once_with(
            "binance_main", "2024-01-01"
        )
        ouinex.get_orders_report.assert_not_called()
        saxo.get_orders_report.assert_not_called()

    def test_saxo_account_selects_saxo_service(self, mock_report_services):
        saxo, binance, ouinex = mock_report_services

        response = client.get(
            "/api/report/orders",
            params={"account_id": "12345", "from_date": "2024-01-01"},
        )

        assert response.status_code == 200
        saxo.get_orders_report.assert_called_once_with("12345", "2024-01-01")
        binance.get_orders_report.assert_not_called()
        ouinex.get_orders_report.assert_not_called()


def _create_payload(account_id: str) -> dict:
    return {
        "account_id": account_id,
        "from_date": "2024-01-01",
        "order_index": 0,
        "strategy": "YOLO",
        "signal": "NONE",
        "long_term": True,
        "long_term_comment": "Première zone mensuel",
    }


class TestCreateLongTerm:
    def test_long_term_rejected_for_non_saxo_account(
        self, mock_report_services
    ):
        _, binance, _ = mock_report_services

        response = client.post(
            "/api/report/gsheet/create", json=_create_payload("binance_main")
        )

        assert response.status_code == 400
        binance.create_gsheet_order.assert_not_called()

    def test_long_term_forwarded_to_saxo_service(self, mock_report_services):
        saxo, _, _ = mock_report_services
        saxo.get_orders_report.return_value = [
            ReportOrder(
                code="ai:xpar",
                price=180,
                date=datetime(2024, 1, 2),
                direction=Direction.BUY,
            )
        ]

        response = client.post(
            "/api/report/gsheet/create", json=_create_payload("12345")
        )

        assert response.status_code == 200
        assert response.json()["status"] == "success"
        kwargs = saxo.create_gsheet_order.call_args.kwargs
        assert kwargs["long_term"] is True
        assert kwargs["long_term_comment"] == "Première zone mensuel"

    def test_long_term_failure_returns_warning(self, mock_report_services):
        saxo, _, _ = mock_report_services
        saxo.get_orders_report.return_value = [
            ReportOrder(code="ai:xpar", price=180, date=datetime(2024, 1, 2))
        ]
        saxo.create_gsheet_order.side_effect = LongTermSheetError(
            "Order created at line 57"
        )

        response = client.post(
            "/api/report/gsheet/create", json=_create_payload("12345")
        )

        assert response.status_code == 200
        assert response.json() == {
            "status": "warning",
            "message": "Order created at line 57",
        }
