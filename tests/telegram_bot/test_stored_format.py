"""The bot has its own DynamoDB reader (spec 032): these tests keep it in step
with what DynamoDBClient really writes."""

from datetime import datetime
from typing import Any, Dict
from unittest.mock import AsyncMock

import pytest
from boto3.dynamodb.types import TypeDeserializer, TypeSerializer

from client.aws_client import DynamoDBClient
from model import (
    AlertDigest,
    AlertType,
    Conviction,
    Direction,
    OrderType,
    TriagedAsset,
    WorkflowTrigger,
)
from telegram_bot.commands import answer
from telegram_bot.reader import PARIS, DynamoDBReader


class WritableTable:
    """Stores items as DynamoDB would, through boto3's own type mapping."""

    def __init__(self, target: Any) -> None:
        self._target = target

    async def put_item(self, Item: Dict[str, Any]) -> Dict[str, Any]:
        stored = TypeSerializer().serialize(Item)
        self._target.items.append(TypeDeserializer().deserialize(stored))
        return {"ResponseMetadata": {"HTTPStatusCode": 200}}


@pytest.fixture
def writer(dynamodb) -> DynamoDBClient:
    resource = AsyncMock()
    resource.Table.side_effect = lambda name: WritableTable(
        dynamodb.Table(name)
    )
    return DynamoDBClient(dynamodb_resource=resource)


async def test_recorded_order_is_readable(writer, dynamodb):
    for dry_run in (False, True):
        await writer.record_workflow_order(
            workflow_id="w1",
            workflow_name="DAX breakout",
            order_code="DAX.I",
            order_price=19850.5,
            order_quantity=2.0,
            order_direction=Direction.SELL.name,
            order_type=OrderType.LIMIT.name,
            dry_run=dry_run,
        )

    placed_at = int(dynamodb.Table("workflow_orders").items[0]["placed_at"])
    now = datetime.fromtimestamp(placed_at, PARIS)
    text = answer("/workflows", DynamoDBReader(dynamodb), now)

    assert "DAX breakout : Vente 2 x DAX.I à 19850.5, 2 fois" in text
    assert now.strftime("%H:%M") in text
    assert "[dry run : 1 sur 2]" in text


def _digest(created_at: int, **overrides: Any) -> AlertDigest:
    def _asset(name: str, conviction: Conviction, rank: int | None):
        return TriagedAsset(
            asset_code=name[:3],
            asset_description=name,
            exchange="saxo",
            conviction=conviction,
            rationale="rejet de la MM50",
            patterns=[AlertType.DOUBLE_TOP, AlertType.MM50_TOUCH],
            ma50_slope=-2.3,
            rank=rank,
            country_code="xpar",
            workflow_triggers=[
                WorkflowTrigger("w", Direction.BUY, 1.5, 1, dry_run=False)
            ],
        )

    arguments: Dict[str, Any] = {
        "run_date": "2026-12-30",
        "created_at": created_at,
        "summary": "",
        "counts": {},
        "triaged_assets": [
            _asset("Sanofi", Conviction.HIGH, 1),
            _asset("Kering", Conviction.WATCH, 2),
            _asset("Vinci", Conviction.NOISE, None),
        ],
        "model": "claude-sonnet-5",
    }
    return AlertDigest(**(arguments | overrides))


async def test_stored_digest_is_readable(writer, dynamodb):
    await writer.store_alert_digest(_digest(1, fallback_used=True))
    await writer.store_alert_digest(
        _digest(2, full_scan=False, triaged_assets=[])
    )

    text = answer(
        "/alertes",
        DynamoDBReader(dynamodb),
        datetime(2026, 12, 30, 20, tzinfo=PARIS),
    )

    assert text.split("\n") == [
        "📊 Brief du 30/12/2026 : 1 prioritaire, 1 à surveiller, 1 filtré",
        "⚠️ Classement de secours : le triage IA a échoué",
        "🔥 Sanofi (double_top, mm50_touch) : rejet de la MM50",
        "👀 À surveiller : Kering",
    ]
