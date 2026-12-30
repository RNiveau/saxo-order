"""Who is told about the outcome of a scan, and how often."""

from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock

import pytest

import lambda_function
from client.telegram_client import TelegramClient
from model import AlertDigest, AlertType, Conviction, TriagedAsset
from saxo_order.commands import alerting
from services.notification_service import NotificationService

STOCK = {"name": "Air Liquide", "code": "AI:xpar", "saxo_uic": 1}


def _digest() -> AlertDigest:
    return AlertDigest(
        run_date="2026-12-30",
        created_at=1,
        summary="s",
        counts={"high": 1, "watch": 0, "noise": 0},
        triaged_assets=[
            TriagedAsset(
                asset_code="AI",
                asset_description="Air Liquide",
                exchange="saxo",
                conviction=Conviction.HIGH,
                rationale="strong combo",
                patterns=[AlertType.COMBO],
                rank=1,
            )
        ],
        model="m",
    )


@pytest.fixture
def slack():
    return MagicMock()


@pytest.fixture
def telegram():
    return MagicMock(spec=TelegramClient)


@pytest.fixture
def dynamodb():
    client = MagicMock()
    client.get_excluded_assets = AsyncMock(return_value=[])
    client.store_alert_digest = AsyncMock()
    client.get_all_tradingview_links = AsyncMock(
        return_value={"AI": "https://tv/ai"}
    )
    return client


@pytest.fixture
def triage(mocker):
    agent = mocker.patch.object(alerting, "TriageAgent").return_value
    agent.synthesize.return_value = _digest()
    return agent


@pytest.fixture(autouse=True)
def scan(mocker, monkeypatch, tmp_path, slack, telegram, dynamodb, triage):
    monkeypatch.chdir(tmp_path)

    @asynccontextmanager
    async def _context(client):
        yield client

    mocker.patch.object(alerting, "Configuration")
    mocker.patch.object(alerting, "AnthropicClient")
    mocker.patch.object(
        alerting, "SaxoClient", side_effect=lambda _: _context(MagicMock())
    )
    mocker.patch.object(
        alerting,
        "create_dynamodb_client",
        side_effect=lambda: _context(dynamodb),
    )
    mocker.patch.object(
        alerting,
        "create_notification_service",
        return_value=NotificationService(slack, telegram, "42"),
    )
    mocker.patch.object(
        alerting, "fetch_french_stocks", AsyncMock(return_value=[STOCK])
    )
    mocker.patch.object(
        alerting, "run_detection_for_asset", AsyncMock(return_value=[])
    )
    mocker.patch.object(
        alerting, "collect_todays_triggers", AsyncMock(return_value={})
    )


def sent_texts(telegram: MagicMock) -> list:
    return [c.args[1] for c in telegram.send_message.call_args_list]


async def test_full_scan_sends_and_stores_its_brief(
    telegram, slack, dynamodb
) -> None:
    await alerting.run_alerting("config.yml")

    (text,) = sent_texts(telegram)
    assert "strong combo\nhttps://tv/ai" in text
    slack.chat_postMessage.assert_not_called()
    assert dynamodb.store_alert_digest.call_args.args[0].full_scan is True


async def test_manual_scan_prints_its_brief_and_notifies_nobody(
    telegram, slack, dynamodb, capsys
) -> None:
    await alerting.run_alerting("config.yml", [STOCK])

    assert "strong combo\nhttps://tv/ai" in capsys.readouterr().out
    telegram.send_message.assert_not_called()
    slack.chat_postMessage.assert_not_called()
    assert dynamodb.store_alert_digest.call_args.args[0].full_scan is False


@pytest.mark.parametrize("failure", ["excluded", "triage", "crash"])
async def test_manual_scan_without_brief_notifies_nobody(
    telegram, slack, dynamodb, triage, failure
) -> None:
    if failure == "excluded":
        dynamodb.get_excluded_assets.return_value = ["AI:xpar"]
    elif failure == "triage":
        triage.synthesize.side_effect = RuntimeError("boom")
    else:
        dynamodb.get_excluded_assets.side_effect = RuntimeError("boom")

    try:
        await alerting.run_alerting("config.yml", [STOCK])
    except RuntimeError:
        assert failure == "crash"

    telegram.send_message.assert_not_called()
    slack.chat_postMessage.assert_not_called()


async def test_all_assets_excluded_says_no_alerts(telegram, dynamodb) -> None:
    dynamodb.get_excluded_assets.return_value = ["AI:xpar"]

    await alerting.run_alerting("config.yml")

    assert sent_texts(telegram) == [
        "No alerts for today (all assets excluded)."
    ]
    assert telegram.send_message.call_args.kwargs["silent"] is True


async def test_failed_triage_is_notified_once(telegram, triage) -> None:
    triage.synthesize.side_effect = RuntimeError("boom")

    await alerting.run_alerting("config.yml")

    (text,) = sent_texts(telegram)
    assert "triage failed" in text


async def test_brief_survives_unreadable_links_and_a_failed_store(
    telegram, dynamodb
) -> None:
    dynamodb.get_all_tradingview_links.side_effect = RuntimeError("boom")
    dynamodb.store_alert_digest.side_effect = RuntimeError("boom")

    await alerting.run_alerting("config.yml")

    (text,) = sent_texts(telegram)
    assert "strong combo" in text


async def test_a_failure_while_closing_does_not_deny_the_sent_brief(
    telegram, dynamodb, mocker
) -> None:
    @asynccontextmanager
    async def _fails_on_exit():
        yield dynamodb
        raise RuntimeError("close failed")

    mocker.patch.object(alerting, "create_dynamodb_client", _fails_on_exit)

    with pytest.raises(RuntimeError):
        await alerting.run_alerting("config.yml")

    (text,) = sent_texts(telegram)
    assert "Daily brief (2026-12-30)" in text


async def test_unreachable_slack_does_not_stop_the_stocks_fallback(
    telegram, slack, mocker, tmp_path
) -> None:
    (tmp_path / "stocks.json").write_text(
        '[{"name": "Air Liquide", "code": "AI:xpar"}]'
    )
    mocker.patch.object(
        alerting,
        "fetch_french_stocks",
        AsyncMock(side_effect=RuntimeError("saxo is down")),
    )
    slack.chat_postMessage.side_effect = RuntimeError("slack is down")

    await alerting.run_alerting("config.yml")

    assert slack.chat_postMessage.call_args.kwargs["channel"] == "#errors"
    assert len(sent_texts(telegram)) == 1


def test_crashed_scan_is_notified_once_and_reported_in_errors(
    telegram, slack, dynamodb, mocker
) -> None:
    dynamodb.get_excluded_assets.side_effect = RuntimeError("boom")
    mocker.patch.object(lambda_function, "Configuration")
    mocker.patch.object(lambda_function, "WebClient", return_value=slack)

    result = lambda_function.handler({"command": "alerting"}, None)

    assert result["result"] == "ko"
    (text,) = sent_texts(telegram)
    assert "scan crashed" in text
    slack.chat_postMessage.assert_called_once_with(
        channel="#errors", text="Command alerting fails:\n```boom```"
    )


def test_scheduled_workflows_only_run_on_open_markets(mocker) -> None:
    execute = mocker.patch.object(lambda_function, "execute_workflow")

    assert lambda_function.handler({"command": "workflows"}, None) == {
        "result": "ok"
    }
    assert execute.call_args.kwargs["only_open_markets"] is True
