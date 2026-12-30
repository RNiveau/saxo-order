from datetime import date, datetime

import pytest

from telegram_bot.reader import PARIS, DynamoDBReader

TODAY = date(2026, 12, 30)


class TestGetOrders:
    def test_keeps_the_paris_calendar_day_across_pages(
        self, dynamodb, make_order
    ):
        inside = [
            make_order(datetime(2026, 12, 30, 0, 0, tzinfo=PARIS)),
            make_order(datetime(2026, 12, 30, 23, 59, 59, tzinfo=PARIS)),
        ]
        dynamodb.tables["workflow_orders"].items = [
            make_order(datetime(2026, 12, 29, 23, 59, 59, tzinfo=PARIS)),
            *inside,
            make_order(datetime(2026, 12, 31, 0, 0, tzinfo=PARIS)),
        ]

        assert DynamoDBReader(dynamodb).get_orders(TODAY) == inside

    @pytest.mark.parametrize(
        "day, hours", [(date(2026, 3, 29), 23), (date(2026, 10, 25), 25)]
    )
    def test_day_follows_the_clock_changes(
        self, dynamodb, make_order, day, hours
    ):
        midnight = datetime(day.year, day.month, day.day, tzinfo=PARIS)
        start = int(midnight.timestamp())
        end = start + hours * 3600
        dynamodb.tables["workflow_orders"].items = [
            make_order(placed_at=midnight) | {"placed_at": placed_at}
            for placed_at in (start - 1, start, end - 1, end)
        ]

        orders = DynamoDBReader(dynamodb).get_orders(day)

        assert [o["placed_at"] for o in orders] == [start, end - 1]


class TestGetLatestDigest:
    def test_newest_digest_of_the_day_wins(self, dynamodb, make_digest):
        dynamodb.tables["alert_digests"].items = [
            make_digest(created_at=1),
            make_digest(created_at=3),
            make_digest(created_at=2),
        ]

        digest = DynamoDBReader(dynamodb).get_latest_digest(TODAY)

        assert digest["created_at"] == 3

    def test_single_asset_scan_does_not_hide_the_full_brief(
        self, dynamodb, make_digest
    ):
        dynamodb.tables["alert_digests"].items = [
            make_digest(created_at=1),
            make_digest(created_at=2, full_scan=False),
        ]

        digest = DynamoDBReader(dynamodb).get_latest_digest(TODAY)

        assert digest["created_at"] == 1

    def test_goes_back_past_a_day_with_only_a_single_asset_scan(
        self, dynamodb, make_digest
    ):
        dynamodb.tables["alert_digests"].items = [
            make_digest(full_scan=False),
            make_digest("2026-12-28", full_scan=True),
            make_digest("2026-12-24"),
        ]

        digest = DynamoDBReader(dynamodb).get_latest_digest(TODAY)

        assert digest["run_date"] == "2026-12-28"

    @pytest.mark.parametrize(
        "run_date, found", [("2026-12-23", True), ("2026-12-22", False)]
    )
    def test_looks_back_seven_days(
        self, dynamodb, make_digest, run_date, found
    ):
        dynamodb.tables["alert_digests"].items = [make_digest(run_date)]

        digest = DynamoDBReader(dynamodb).get_latest_digest(TODAY)

        assert (digest is not None) is found
