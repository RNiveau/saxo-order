from datetime import datetime
from decimal import Decimal
from typing import Any, Callable, Dict, List, Optional

import pytest
from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.exceptions import ClientError

from telegram_bot.reader import PARIS


class FakeTable:
    """An in-memory table serving a single item per page."""

    def __init__(self, items: List[Dict[str, Any]]) -> None:
        self.items = items

    def scan(self, ExclusiveStartKey: int = 0) -> Dict[str, Any]:
        return self._page(self.items, ExclusiveStartKey)

    def query(
        self,
        KeyConditionExpression: Any,
        ScanIndexForward: bool,
        ExclusiveStartKey: int = 0,
    ) -> Dict[str, Any]:
        key, value = KeyConditionExpression.get_expression()["values"]
        items = sorted(
            (item for item in self.items if item[key.name] == value),
            key=lambda item: item["created_at"],
            reverse=not ScanIndexForward,
        )
        return self._page(items, ExclusiveStartKey)

    def put_item(self, Item: Dict[str, Any], ConditionExpression: str) -> None:
        assert ConditionExpression == "attribute_not_exists(id)"
        if any(item["id"] == Item["id"] for item in self.items):
            raise ClientError(
                {"Error": {"Code": "ConditionalCheckFailedException"}},
                "PutItem",
            )
        stored = TypeSerializer().serialize(Item)
        self.items.append(TypeDeserializer().deserialize(stored))

    def _page(self, items: List[Dict[str, Any]], start: int) -> Dict[str, Any]:
        page: Dict[str, Any] = {"Items": items[start : start + 1]}
        if start + 1 < len(items):
            page["LastEvaluatedKey"] = start + 1
        return page


class FakeDynamoDB:
    def __init__(self) -> None:
        self.tables: Dict[str, FakeTable] = {
            "workflow_orders": FakeTable([]),
            "alert_digests": FakeTable([]),
            "workflows": FakeTable([]),
        }

    def Table(self, name: str) -> FakeTable:
        return self.tables[name]


@pytest.fixture
def dynamodb() -> FakeDynamoDB:
    return FakeDynamoDB()


@pytest.fixture
def make_order() -> Callable[..., Dict[str, Any]]:
    def _make(
        placed_at: datetime = datetime(2026, 12, 30, 9, 1, tzinfo=PARIS),
        **overrides: Any,
    ) -> Dict[str, Any]:
        return {
            "workflow_id": "w1",
            "workflow_name": "DAX breakout",
            "order_code": "DAX.I",
            "order_price": Decimal("19850.5"),
            "order_quantity": Decimal("2"),
            "order_direction": "BUY",
            "placed_at": Decimal(int(placed_at.timestamp())),
            "dry_run": False,
        } | overrides

    return _make


@pytest.fixture
def make_asset() -> Callable[..., Dict[str, Any]]:
    def _make(
        name: str,
        conviction: str,
        rank: Optional[int] = None,
        rationale: str = "",
    ) -> Dict[str, Any]:
        return {
            "asset_code": name[:3].upper(),
            "asset_description": name,
            "conviction": conviction,
            "rationale": rationale,
            "patterns": ["combo", "mm50_touch"],
            "rank": None if rank is None else Decimal(rank),
        }

    return _make


@pytest.fixture
def make_digest() -> Callable[..., Dict[str, Any]]:
    def _make(
        run_date: str = "2026-12-30",
        assets: Optional[List[Dict[str, Any]]] = None,
        created_at: int = 1,
        **overrides: Any,
    ) -> Dict[str, Any]:
        return {
            "run_date": run_date,
            "created_at": Decimal(created_at),
            "triaged_assets": assets or [],
            "fallback_used": False,
        } | overrides

    return _make
