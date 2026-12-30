import datetime
import logging
from typing import List, Optional
from unittest.mock import MagicMock

import pytest

from client.telegram_client import TelegramClient
from model import (
    AlertDigest,
    AlertType,
    Conviction,
    Direction,
    Order,
    TriagedAsset,
    Trigger,
    UnitTime,
    Workflow,
    WorkflowLocation,
    WorkflowSignal,
)
from model.enum import AssetType
from services.notification_service import NotificationService
from services.workflow_trigger_service import PARIS
from utils.exception import TelegramException


def at(hour: int, minute: int = 0, day: int = 30) -> datetime.datetime:
    return datetime.datetime(2026, 12, day, hour, minute, tzinfo=PARIS)


@pytest.fixture
def clock(monkeypatch):
    def _set(now: datetime.datetime) -> None:
        monkeypatch.setattr(
            "services.notification_service._now_paris", lambda: now
        )

    _set(at(10))
    return _set


@pytest.fixture
def slack():
    return MagicMock()


@pytest.fixture
def telegram():
    return MagicMock(spec=TelegramClient)


@pytest.fixture
def service(slack, telegram, clock):
    return NotificationService(slack, telegram, "42", "http://app")


@pytest.fixture
def slack_only_service(slack, clock):
    return NotificationService(slack, app_url="http://app")


WORKFLOW = Workflow(
    name="Test",
    index="CAC40.I",
    cfd="FRA40.I",
    conditions=[],
    trigger=Trigger(
        ut=UnitTime.H1,
        signal=WorkflowSignal.BREAKOUT,
        location=WorkflowLocation.LOWER,
        order_direction=Direction.SELL,
        quantity=9,
    ),
)
ORDER = Order(code="FRA40.I", price=8, quantity=9, direction=Direction.SELL)


def notify_workflow(
    service: NotificationService,
    previous: Optional[List[datetime.datetime]] = None,
    asset_type: Optional[str] = AssetType.INDEX.value,
) -> None:
    service.notify_workflow(
        WORKFLOW,
        ORDER,
        10.6,
        asset_type=asset_type,
        previous_triggers=[int(d.timestamp()) for d in previous or []],
    )


def digest(*convictions: Conviction) -> AlertDigest:
    counts = {c.value: convictions.count(c) for c in Conviction}
    return AlertDigest(
        run_date="2026-12-30",
        created_at=1,
        summary="No signals detected today.",
        counts=counts,
        triaged_assets=[
            TriagedAsset(
                asset_code="AI",
                asset_description="Air Liquide",
                exchange="saxo",
                conviction=conviction,
                rationale="r",
                patterns=[AlertType.COMBO],
                rank=1,
            )
            for conviction in convictions
        ],
        model="m",
    )


def is_silent(telegram: MagicMock) -> bool:
    return telegram.send_message.call_args.kwargs["silent"]


@pytest.mark.parametrize(
    "now, previous, silent",
    [
        (at(7), [], False),
        (at(10), [], False),
        (at(21, 59), [], False),
        (at(10), [at(8)], True),
        (at(10), [at(7)], True),
        (at(10), [at(6, 59)], False),
        (at(10), [at(0, 31)], False),
        (at(10), [at(15, day=29)], False),
        (at(10), [at(8), at(0, 31)], True),
        (at(22), [], True),
        (at(0, 31), [], True),
        (at(6, 59), [], True),
    ],
)
def test_sound_of_a_workflow(
    service, telegram, clock, now, previous, silent
) -> None:
    clock(now)

    notify_workflow(service, previous)

    assert is_silent(telegram) is silent


def test_telegram_success_leaves_slack_alone(service, slack, telegram) -> None:
    notify_workflow(service)
    service.notify_brief(digest(Conviction.HIGH), {})
    service.notify_no_alerts("nothing")
    service.notify_no_brief("the scan crashed.")

    assert telegram.send_message.call_count == 4
    slack.chat_postMessage.assert_not_called()


@pytest.mark.parametrize(
    "asset_type, channel",
    [
        (AssetType.STOCK.value, "#workflows-stock"),
        (AssetType.CFDINDEX.value, "#workflows"),
        (None, "#workflows"),
    ],
)
def test_workflow_falls_back_to_its_slack_channel(
    service, slack, telegram, asset_type, channel
) -> None:
    telegram.send_message.side_effect = TelegramException("HTTP 401")

    notify_workflow(service, asset_type=asset_type)

    sent = slack.chat_postMessage.call_args.kwargs
    assert sent["channel"] == channel
    assert sent["text"] == telegram.send_message.call_args.args[1]


def test_brief_and_missing_brief_fall_back_to_the_stock_channel(
    service, slack, telegram
) -> None:
    telegram.send_message.side_effect = TelegramException("HTTP 401")

    service.notify_brief(digest(Conviction.HIGH), {})
    service.notify_no_brief("the triage failed.")

    sent = [c.kwargs for c in slack.chat_postMessage.call_args_list]
    assert [s["channel"] for s in sent] == ["#stock", "#stock"]
    assert "Air Liquide" in sent[0]["text"]
    assert "the triage failed" in sent[1]["text"]


def test_failure_of_both_is_logged_and_not_raised(
    service, slack, telegram, caplog
) -> None:
    telegram.send_message.side_effect = TelegramException("telegram is down")
    slack.chat_postMessage.side_effect = RuntimeError("slack is down")

    with caplog.at_level(logging.ERROR):
        notify_workflow(service)

    assert "telegram is down" in caplog.text
    assert "slack is down" in caplog.text


def test_unexpected_telegram_error_does_not_leak_its_message(
    service, slack, telegram, caplog
) -> None:
    telegram.send_message.side_effect = ValueError("/bot123:TOKEN/")

    with caplog.at_level(logging.ERROR):
        notify_workflow(service)

    slack.chat_postMessage.assert_called_once()
    assert "TOKEN" not in caplog.text


@pytest.mark.parametrize(
    "convictions, silent",
    [
        ([Conviction.HIGH, Conviction.WATCH], False),
        ([Conviction.WATCH, Conviction.NOISE], True),
        ([], True),
    ],
)
def test_sound_of_a_brief(service, telegram, convictions, silent) -> None:
    service.notify_brief(digest(*convictions), {})

    assert is_silent(telegram) is silent


def test_missing_brief_has_sound_except_at_night(
    service, telegram, clock
) -> None:
    service.notify_no_brief("the scan crashed.")
    assert is_silent(telegram) is False

    clock(at(23))
    service.notify_no_brief("the scan crashed.")
    assert is_silent(telegram) is True


def test_no_alerts_is_silent(service, telegram) -> None:
    service.notify_no_alerts("nothing")

    assert is_silent(telegram) is True


def test_slack_is_unchanged_without_telegram(
    slack_only_service, slack
) -> None:
    notify_workflow(slack_only_service, asset_type=AssetType.STOCK.value)
    slack_only_service.notify_brief(digest(Conviction.HIGH), {})
    slack_only_service.notify_no_alerts("nothing")
    slack_only_service.notify_no_brief("the scan crashed.")

    assert [c.kwargs for c in slack.chat_postMessage.call_args_list] == [
        {
            "channel": "#workflows-stock",
            "text": "Workflow `Test` will trigger an order Sell"
            " for 9 FRA40.I at 8: last price 10.6",
        },
        {
            "channel": "#stock",
            "text": "📊 Daily brief (2026-12-30): 1 high, 0 watch, 0 filtered"
            "\nTop: Air Liquide (AI)\nhttp://app",
        },
        {"channel": "#stock", "text": "nothing"},
    ]


def test_missing_chat_id_keeps_slack(slack, telegram, clock) -> None:
    notify_workflow(NotificationService(slack, telegram, None))

    telegram.send_message.assert_not_called()
    slack.chat_postMessage.assert_called_once()


def test_errors_only_go_to_slack(service, slack, telegram) -> None:
    service.report_error("boom")

    telegram.send_message.assert_not_called()
    slack.chat_postMessage.assert_called_once_with(
        channel="#errors", text="boom"
    )


def test_failing_slack_channel_is_reported_in_errors(
    slack_only_service, slack
) -> None:
    def post(channel: str, text: str) -> None:
        if channel != "#errors":
            raise RuntimeError("channel_not_found")

    slack.chat_postMessage.side_effect = post

    notify_workflow(slack_only_service)

    report = slack.chat_postMessage.call_args.kwargs
    assert report["channel"] == "#errors"
    assert "channel_not_found" in report["text"]
    assert "will trigger an order" in report["text"]
