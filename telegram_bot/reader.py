from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import boto3
from boto3.dynamodb.conditions import Key
from botocore.config import Config

AWS_REGION = "eu-west-1"
PARIS = ZoneInfo("Europe/Paris")
DIGEST_LOOKBACK_DAYS = 7

Item = dict[str, Any]


def create_dynamodb_resource() -> Any:
    return boto3.resource(
        "dynamodb",
        region_name=AWS_REGION,
        config=Config(
            connect_timeout=1,
            read_timeout=2,
            retries={"total_max_attempts": 2},
        ),
    )


class DynamoDBReader:
    """Read-only access to the two tables the bot needs.

    The exposed image must not carry client.aws_client, which can write to
    every table (spec 032, deviation from Principle I).
    """

    def __init__(self, dynamodb_resource: Any) -> None:
        self._orders = dynamodb_resource.Table("workflow_orders")
        self._digests = dynamodb_resource.Table("alert_digests")

    def get_orders(self, day: date) -> list[Item]:
        """Every order placed during a Paris calendar day."""
        start = datetime.combine(day, time(), PARIS).timestamp()
        end = datetime.combine(
            day + timedelta(days=1), time(), PARIS
        ).timestamp()

        orders: list[Item] = []
        response = self._orders.scan()
        orders.extend(response["Items"])
        while "LastEvaluatedKey" in response:
            response = self._orders.scan(
                ExclusiveStartKey=response["LastEvaluatedKey"]
            )
            orders.extend(response["Items"])

        return [o for o in orders if start <= o["placed_at"] < end]

    def get_latest_digest(self, today: date) -> Item | None:
        for days_ago in range(DIGEST_LOOKBACK_DAYS + 1):
            digest = self._get_day_digest(today - timedelta(days=days_ago))
            if digest is not None:
                return digest
        return None

    def _get_day_digest(self, day: date) -> Item | None:
        query: dict[str, Any] = {
            "KeyConditionExpression": Key("run_date").eq(day.isoformat()),
            "ScanIndexForward": False,
        }
        while True:
            response = self._digests.query(**query)
            for digest in response["Items"]:
                if digest.get("full_scan", True):
                    return digest
            if "LastEvaluatedKey" not in response:
                return None
            query["ExclusiveStartKey"] = response["LastEvaluatedKey"]
