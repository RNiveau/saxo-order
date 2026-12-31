from unittest.mock import patch

import pytest
from click.testing import CliRunner

from saxo_order.commands.k_order import k_order

URL = "https://abc.execute-api.eu-west-1.amazonaws.com/prod/telegram"
SECRET = "a-Valid_secret-0123456789-0123456"


@pytest.fixture
def post():
    with patch("client.telegram_client.requests.post") as post:
        post.return_value.ok = True
        yield post


@pytest.fixture
def configuration():
    with patch("saxo_order.commands.internal.Configuration") as configuration:
        configuration.return_value.telegram_bot_token = "bot-token"
        yield configuration


def _register(url: str, secret: str):
    return CliRunner().invoke(
        k_order,
        ["internal", "register-telegram-webhook", "--url", url],
        input=f"{secret}\n",
    )


class TestRegisterTelegramWebhook:
    def test_registers_without_showing_the_secret(self, post, configuration):
        result = _register(URL, SECRET)

        assert result.exit_code == 0
        assert SECRET not in result.output
        payload = post.call_args.kwargs["json"]
        assert payload["url"] == URL
        assert payload["secret_token"] == SECRET
        assert payload["allowed_updates"] == ["message", "callback_query"]

    @pytest.mark.parametrize(
        "secret", ["a" * 31, "a" * 257, "a" * 32 + "!", "é" * 32]
    )
    def test_invalid_secret_is_refused(self, post, configuration, secret):
        result = _register(URL, secret)

        assert result.exit_code != 0
        assert secret not in result.output
        post.assert_not_called()

    @pytest.mark.parametrize(
        "url", ["http://abc/telegram", "https://abc/prod", "abc"]
    )
    def test_invalid_url_is_refused(self, post, configuration, url):
        assert _register(url, SECRET).exit_code != 0
        post.assert_not_called()

    def test_missing_bot_token(self, post, configuration):
        configuration.return_value.telegram_bot_token = None

        result = _register(URL, SECRET)

        assert result.exit_code != 0
        assert "telegram_bot_token" in result.output
        post.assert_not_called()
