from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from api.services.report_service import LongTermSheetError, ReportService
from client.gsheet_client import GSheetClient
from model import (
    Account,
    AssetType,
    Currency,
    Direction,
    ReportOrder,
    Signal,
    Strategy,
)


def _make_service() -> ReportService:
    configuration = MagicMock()
    configuration.currencies_rate = {"usdeur": 0.5}

    with patch("api.services.report_service.GSheetClient"):
        service = ReportService(MagicMock(), configuration)
    service.gsheet_client = MagicMock()
    service.gsheet_client.create_order.return_value = {
        "updates": {"updatedRange": "'Liste d’ordre'!A57:AP57"}
    }
    service.gsheet_client.get_appended_row = GSheetClient.get_appended_row
    service._find_account = AsyncMock(  # type: ignore[method-assign]
        return_value=Account("key", "Compte Titre")
    )
    return service


def _make_order() -> ReportOrder:
    return ReportOrder(
        code="ai:xpar",
        name="Air Liquide",
        price=180,
        quantity=5,
        direction=Direction.BUY,
        asset_type=AssetType.STOCK,
        date=datetime(2026, 12, 1),
        currency=Currency.EURO,
    )


class TestCreateGsheetOrderLongTerm:
    @pytest.mark.asyncio
    async def test_long_term_appends_row_referencing_created_line(self):
        service = _make_service()

        await service.create_gsheet_order(
            account_id="acc",
            order=_make_order(),
            strategy=Strategy.YOLO,
            signal=Signal.NONE,
            long_term=True,
            long_term_comment="Première zone mensuel",
        )

        service.gsheet_client.append_long_term_row.assert_called_once_with(
            57, "Première zone mensuel"
        )

    @pytest.mark.asyncio
    async def test_no_long_term_row_by_default(self):
        service = _make_service()

        await service.create_gsheet_order(
            account_id="acc",
            order=_make_order(),
            strategy=Strategy.YOLO,
            signal=Signal.NONE,
        )

        service.gsheet_client.create_order.assert_called_once()
        service.gsheet_client.append_long_term_row.assert_not_called()

    @pytest.mark.asyncio
    async def test_long_term_failure_reports_created_line(self):
        service = _make_service()
        service.gsheet_client.sheet_name = "Liste d’ordre"
        service.gsheet_client.long_term_sheet_name = (
            "Portefeuille investissement"
        )
        service.gsheet_client.append_long_term_row.side_effect = Exception(
            "Unable to parse range"
        )

        with pytest.raises(LongTermSheetError, match="line 57"):
            await service.create_gsheet_order(
                account_id="acc",
                order=_make_order(),
                strategy=Strategy.YOLO,
                signal=Signal.NONE,
                long_term=True,
            )

        service.gsheet_client.create_order.assert_called_once()
