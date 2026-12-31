from unittest.mock import MagicMock, patch

import pytest
import requests

from client.telegram_client import TelegramClient
from utils.exception import TelegramException

TOKEN = "123:secret-token"


def _response(status_code: int, body: bytes) -> requests.Response:
    response = requests.Response()
    response.status_code = status_code
    response._content = body
    return response


@patch("client.telegram_client.requests.post")
def test_send_message_payload(post: MagicMock) -> None:
    post.return_value = _response(200, b'{"ok": true}')

    TelegramClient(TOKEN).send_message("42", "hello", silent=True)

    payload = post.call_args.kwargs["json"]
    assert payload["chat_id"] == "42"
    assert payload["text"] == "hello"
    assert payload["disable_notification"] is True
    assert "parse_mode" not in payload
    assert sum(post.call_args.kwargs["timeout"]) == 5


@patch("client.telegram_client.requests.post")
def test_set_webhook_only_asks_for_messages_and_clicks(
    post: MagicMock,
) -> None:
    post.return_value = _response(200, b'{"ok": true}')

    TelegramClient(TOKEN).set_webhook("https://example.com/telegram", "s3cr3t")

    payload = post.call_args.kwargs["json"]
    assert payload["url"] == "https://example.com/telegram"
    assert payload["secret_token"] == "s3cr3t"
    assert payload["allowed_updates"] == ["message", "callback_query"]


@patch("client.telegram_client.requests.post")
def test_network_error_does_not_leak_the_token(post: MagicMock) -> None:
    post.side_effect = requests.ConnectionError(f"/bot{TOKEN}/sendMessage")

    with pytest.raises(TelegramException) as error:
        TelegramClient(TOKEN).send_message("42", "hello")

    assert TOKEN not in str(error.value)
    assert error.value.__cause__ is None
    assert error.value.__suppress_context__ is True


@pytest.mark.parametrize(
    "body, expected",
    [
        (b'{"ok": false, "description": "Unauthorized"}', "Unauthorized"),
        (b"not json", "HTTP 401"),
        (b"[]", "HTTP 401"),
    ],
)
@patch("client.telegram_client.requests.post")
def test_http_error_raises(
    post: MagicMock, body: bytes, expected: str
) -> None:
    post.return_value = _response(401, body)

    with pytest.raises(TelegramException, match=expected):
        TelegramClient(TOKEN).send_message("42", "hello")
