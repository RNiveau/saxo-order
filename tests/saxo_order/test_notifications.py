from unittest.mock import MagicMock

import pytest

from client.telegram_client import TelegramClient
from saxo_order import notifications
from utils.configuration import Configuration


def _notify_from(secrets: dict, mocker) -> tuple[MagicMock, MagicMock]:
    slack = MagicMock()
    mocker.patch.object(notifications, "WebClient", return_value=slack)
    telegram = mocker.patch.object(TelegramClient, "send_message")
    configuration = Configuration.__new__(Configuration)
    configuration.config = {}
    configuration.secrets = {"slack_token": "slack", **secrets}
    notifications.create_notification_service(configuration).notify_no_alerts(
        "nothing today"
    )
    return telegram, slack.chat_postMessage


@pytest.mark.parametrize(
    "secrets",
    [
        {},
        {"telegram_bot_token": "", "telegram_chat_id": ""},
        {"telegram_bot_token": "123:abc"},
        {"telegram_chat_id": 42},
    ],
)
def test_incomplete_telegram_configuration_keeps_slack(secrets, mocker):
    telegram, slack = _notify_from(secrets, mocker)

    telegram.assert_not_called()
    assert slack.call_args.kwargs["text"] == "nothing today"


def test_telegram_is_used_once_configured(mocker):
    telegram, slack = _notify_from(
        {"telegram_bot_token": "123:abc", "telegram_chat_id": 42}, mocker
    )

    assert telegram.call_args.args == ("42", "nothing today")
    slack.assert_not_called()
