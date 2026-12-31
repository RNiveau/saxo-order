from typing import Any, Dict
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from botocore.exceptions import ClientError

from client.aws_client import DynamoDBClient
from client.saxo_client import SaxoClient
from client.telegram_client import TelegramClient
from services import asset_check_service, notification_service
from services.asset_check_service import AssetCheckService
from services.notification_service import NotificationService
from utils.exception import AssetNotFound, SaxoException


class FakeWorkflowsTable:
    def __init__(self) -> None:
        self.items: Dict[str, Dict[str, Any]] = {}

    async def scan(self) -> Dict[str, Any]:
        return {
            "Items": [dict(item) for item in self.items.values()],
            "ResponseMetadata": {"HTTPStatusCode": 200},
        }

    async def update_item(
        self,
        Key: Dict[str, str],
        UpdateExpression: str,
        ConditionExpression: str,
        ExpressionAttributeNames: Any = None,
        ExpressionAttributeValues: Any = None,
    ) -> None:
        item = self.items[Key["id"]]
        assert ConditionExpression == "attribute_exists(asset_check_pending)"
        if "asset_check_pending" not in item:
            raise ClientError(
                {"Error": {"Code": "ConditionalCheckFailedException"}},
                "UpdateItem",
            )
        del item["asset_check_pending"]
        if UpdateExpression.startswith("SET #enable = :disabled"):
            assert ExpressionAttributeNames == {"#enable": "enable"}
            item["enable"] = ExpressionAttributeValues[":disabled"]


ASSETS = {"DAX.I": "DAX index", "GER40.I": "Germany 40"}


async def _get_asset(code: str) -> Dict[str, str]:
    if code not in ASSETS:
        raise AssetNotFound(f"Stock {code} doesn't exist")
    return {"Description": ASSETS[code]}


@pytest.fixture
def table() -> FakeWorkflowsTable:
    return FakeWorkflowsTable()


@pytest.fixture
def saxo() -> AsyncMock:
    client = AsyncMock(spec=SaxoClient)
    client.get_asset.side_effect = _get_asset
    return client


@pytest.fixture
def telegram() -> MagicMock:
    return MagicMock(spec=TelegramClient)


@pytest.fixture
def service(table, saxo, telegram, monkeypatch) -> AssetCheckService:
    monkeypatch.setattr(
        notification_service.NotificationService,
        "_is_night",
        lambda *_: False,
    )
    resource = AsyncMock()
    resource.Table.return_value = table
    return AssetCheckService(
        saxo,
        DynamoDBClient(dynamodb_resource=resource),
        NotificationService(MagicMock(), telegram, "42"),
    )


def _add(table, id: str, index: str, cfd: str, pending: bool = True) -> None:
    table.items[id] = {
        "id": id,
        "name": f"BUY {id}",
        "index": index,
        "cfd": cfd,
        "enable": True,
    }
    if pending:
        table.items[id]["asset_check_pending"] = True


async def test_known_asset_is_confirmed_silently(service, table, telegram):
    _add(table, "w1", "DAX.I", "GER40.I")

    await service.check_pending_workflows()
    await service.check_pending_workflows()

    assert table.items["w1"]["enable"] is True
    assert "asset_check_pending" not in table.items["w1"]
    telegram.send_message.assert_called_once()
    text = telegram.send_message.call_args.args[1]
    assert "DAX index" in text and "Germany 40" in text
    assert telegram.send_message.call_args.kwargs["silent"] is True


async def test_unknown_asset_disables_the_workflow(service, table, telegram):
    _add(table, "w1", "DAX.I", "GER4.I")

    await service.check_pending_workflows()

    assert table.items["w1"]["enable"] is False
    assert "asset_check_pending" not in table.items["w1"]
    text = telegram.send_message.call_args.args[1]
    assert "GER4.I doesn't exist" in text
    assert telegram.send_message.call_args.kwargs["silent"] is False


@pytest.mark.parametrize(
    "error",
    [
        SaxoException("The access_token is expired"),
        httpx.ConnectError("unreachable"),
    ],
)
async def test_other_errors_wait_for_the_next_run(
    service, table, telegram, saxo, error
):
    _add(table, "w1", "DAX.I", "GER40.I")
    saxo.get_asset.side_effect = error

    await service.check_pending_workflows()

    assert table.items["w1"]["enable"] is True
    assert table.items["w1"]["asset_check_pending"] is True
    telegram.send_message.assert_not_called()


async def test_one_failure_does_not_stop_the_others(service, table):
    _add(table, "w1", "DAX.I", "GER40.I")
    del table.items["w1"]["index"]
    _add(table, "w2", "DAX.I", "GER40.I")

    await service.check_pending_workflows()

    assert "asset_check_pending" not in table.items["w2"]


async def test_stops_when_there_is_no_time_left(
    service, table, saxo, monkeypatch
):
    monkeypatch.setattr(asset_check_service, "MAX_CHECK_SECONDS", 0)
    _add(table, "w1", "DAX.I", "GER40.I")

    await service.check_pending_workflows()

    saxo.get_asset.assert_not_called()
    assert table.items["w1"]["asset_check_pending"] is True


async def test_unreachable_saxo_is_only_called_once(service, table, saxo):
    _add(table, "w1", "DAX.I", "GER40.I")
    _add(table, "w2", "DAX.I", "GER40.I")
    saxo.get_asset.side_effect = httpx.ConnectError("unreachable")

    await service.check_pending_workflows()

    assert saxo.get_asset.call_count == 1


async def test_workflow_edited_meanwhile_is_kept(
    service, table, telegram, saxo
):
    _add(table, "w1", "DAX.I", "WRONG")

    async def _edit_then_answer(code: str) -> Dict[str, str]:
        table.items["w1"].pop("asset_check_pending", None)
        return await _get_asset(code)

    saxo.get_asset.side_effect = _edit_then_answer

    await service.check_pending_workflows()

    assert table.items["w1"]["enable"] is True
    telegram.send_message.assert_not_called()


async def test_other_workflows_are_not_checked(service, table, saxo):
    _add(table, "w1", "DAX.I", "WRONG", pending=False)

    await service.check_pending_workflows()

    saxo.get_asset.assert_not_called()
