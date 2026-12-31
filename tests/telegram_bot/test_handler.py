import base64
import json
import logging
from typing import Any, Dict, Optional

import pytest
from botocore.exceptions import ClientError

from telegram_bot import handler as bot
from telegram_bot.commands import HELP
from telegram_bot.creation import CREATED_HEADER, start
from telegram_bot.reader import DynamoDBReader
from telegram_bot.writer import DynamoDBWriter

SECRET = "test-secret-0123456789-0123456789"
TRADER_ID = 4242


@pytest.fixture(autouse=True)
def configured(monkeypatch, dynamodb):
    monkeypatch.setenv(bot.SECRET_VARIABLE, SECRET)
    monkeypatch.setenv(bot.TRADER_ID_VARIABLE, str(TRADER_ID))
    monkeypatch.setattr(bot, "_get_reader", lambda: DynamoDBReader(dynamodb))
    monkeypatch.setattr(bot, "_get_writer", lambda: DynamoDBWriter(dynamodb))


def _message(**overrides: Any) -> Dict[str, Any]:
    return {
        "text": "/workflows",
        "from": {"id": TRADER_ID},
        "chat": {"id": TRADER_ID, "type": "private"},
    } | overrides


def _event(
    body: Optional[str] = None,
    header: str = "X-Telegram-Bot-Api-Secret-Token",
    secret: str = SECRET,
    **overrides: Any,
) -> Dict[str, Any]:
    if body is None:
        body = json.dumps({"update_id": 1, "message": _message()})
    return {
        "headers": {header: secret},
        "body": body,
        "isBase64Encoded": False,
    } | overrides


def _update_event(message: Any) -> Dict[str, Any]:
    return _event(json.dumps({"message": message}))


def _is_empty_ok(response: Dict[str, Any]) -> bool:
    return response["statusCode"] == 200 and response["body"] == ""


class TestAnswer:
    def test_is_sent_in_the_http_response(self):
        response = bot.handler(_event(), None)

        payload = json.loads(response["body"])
        assert response["statusCode"] == 200
        assert response["headers"]["Content-Type"] == "application/json"
        assert payload["method"] == "sendMessage"
        assert payload["chat_id"] == str(TRADER_ID)
        assert payload["text"].startswith("Aucun workflow déclenché")
        assert "parse_mode" not in payload

    def test_photo_without_text_lists_the_commands(self):
        message = _message(photo=[])
        del message["text"]

        response = bot.handler(_update_event(message), None)

        assert json.loads(response["body"])["text"] == HELP

    def test_base64_body(self):
        event = _event()
        event["body"] = base64.b64encode(event["body"].encode()).decode()
        event["isBase64Encoded"] = True

        assert "sendMessage" in bot.handler(event, None)["body"]

    def test_failure_gives_no_details(self, monkeypatch, caplog, dynamodb):
        def _denied(**_):
            raise ClientError(
                {"Error": {"Code": "AccessDenied", "Message": "arn:secret"}},
                "Scan",
            )

        monkeypatch.setattr(
            dynamodb.tables["workflow_orders"], "scan", _denied
        )

        response = bot.handler(_event(), None)

        assert response["statusCode"] == 200
        assert json.loads(response["body"])["text"] == bot.UNAVAILABLE
        assert "AccessDenied" in caplog.text
        assert "arn:secret" not in caplog.text


class TestSecret:
    @pytest.mark.parametrize(
        "header",
        [
            "x-telegram-bot-api-secret-token",
            "X-TELEGRAM-BOT-API-SECRET-TOKEN",
        ],
    )
    def test_header_name_is_case_insensitive(self, header):
        response = bot.handler(_event(header=header), None)

        assert "sendMessage" in response["body"]

    @pytest.mark.parametrize("secret", ["", "wrong", SECRET + "x", "é\ud800"])
    def test_wrong_secret_is_forbidden(self, secret):
        response = bot.handler(_event(secret=secret), None)

        assert response["statusCode"] == 403
        assert response["body"] == ""

    @pytest.mark.parametrize("headers", [None, {}, {"Host": "x"}])
    def test_missing_header_is_forbidden(self, headers):
        response = bot.handler(_event(headers=headers), None)

        assert response["statusCode"] == 403

    def test_is_checked_before_the_body(self):
        response = bot.handler(_event("not json", secret="wrong"), None)

        assert response["statusCode"] == 403

    @pytest.mark.parametrize("configured_secret", [None, ""])
    def test_unconfigured_secret_refuses_everything(
        self, monkeypatch, configured_secret
    ):
        if configured_secret is None:
            monkeypatch.delenv(bot.SECRET_VARIABLE)
        else:
            monkeypatch.setenv(bot.SECRET_VARIABLE, configured_secret)

        response = bot.handler(_event(secret=""), None)

        assert response["statusCode"] == 403


class TestSender:
    @pytest.mark.parametrize(
        "message",
        [
            _message(**{"from": {"id": 1}}),
            _message(chat={"id": 1, "type": "private"}),
            _message(chat={"id": TRADER_ID, "type": "group"}),
            _message(chat={"id": TRADER_ID}),
            _message(**{"from": None}),
            _message(chat="private"),
            {},
            None,
            "text",
        ],
    )
    def test_anyone_else_gets_an_empty_answer(self, message):
        assert _is_empty_ok(bot.handler(_update_event(message), None))

    @pytest.mark.parametrize("trader_id", ["", None])
    def test_unconfigured_trader_answers_nobody(self, monkeypatch, trader_id):
        if trader_id is None:
            monkeypatch.delenv(bot.TRADER_ID_VARIABLE)
        else:
            monkeypatch.setenv(bot.TRADER_ID_VARIABLE, trader_id)
        message = _message(
            **{"from": {"id": ""}, "chat": {"id": "", "type": "private"}}
        )

        assert _is_empty_ok(bot.handler(_event(), None))
        assert _is_empty_ok(bot.handler(_update_event(message), None))


class TestClick:
    def _event(self, sender: int = TRADER_ID, **message: Any):
        click = {
            "id": "c1",
            "data": "unit:h1",
            "from": {"id": sender},
            "message": _message(message_id=7, **message),
        }
        return _event(json.dumps({"callback_query": click}))

    def test_is_answered_by_editing_the_message(self):
        text = start("/creer ITP:xpar").text.replace(
            "\n\n", "\nIndicateur : Zone\n\n"
        )

        response = bot.handler(self._event(text=text), None)

        payload = json.loads(response["body"])
        assert payload["method"] == "editMessageText"
        assert payload["message_id"] == 7
        assert "Unité : H1" in payload["text"]
        assert payload["reply_markup"]["inline_keyboard"]

    def test_failure_tells_that_clicking_again_is_safe(self, monkeypatch):
        monkeypatch.setattr(bot.creation, "click", lambda *_: 1 / 0)

        response = bot.handler(self._event(), None)

        assert json.loads(response["body"])["text"] == bot.CLICK_UNAVAILABLE

    def test_already_handled_only_stops_the_spinner(self):
        response = bot.handler(self._event(text=CREATED_HEADER), None)

        assert json.loads(response["body"]) == {
            "method": "answerCallbackQuery",
            "callback_query_id": "c1",
        }

    @pytest.mark.parametrize(
        "event",
        [
            {"sender": 1},
            {"chat": {"id": 1, "type": "private"}},
            {"chat": {"id": TRADER_ID, "type": "group"}},
            # The sender of the message is the bot, only the click counts
            {"sender": 1, "from": {"id": TRADER_ID}},
        ],
    )
    def test_from_anyone_else_is_ignored(self, event):
        assert _is_empty_ok(bot.handler(self._event(**event), None))

    def test_wrong_secret_is_forbidden(self):
        event = self._event()
        event["headers"] = {bot.SECRET_HEADER: "wrong"}

        assert bot.handler(event, None)["statusCode"] == 403


class TestMalformedBody:
    @pytest.mark.parametrize(
        "body", ["", "{", "[]", "null", '"text"', "[" * 200_000]
    )
    def test_gets_an_empty_answer(self, body):
        assert _is_empty_ok(bot.handler(_event(body), None))

    def test_missing_body(self):
        assert _is_empty_ok(bot.handler(_event() | {"body": None}, None))

    @pytest.mark.parametrize("body", ["a", "/////w=="])
    def test_invalid_base64(self, body):
        event = _event(body, isBase64Encoded=True)

        assert _is_empty_ok(bot.handler(event, None))


def test_nothing_sensitive_is_logged(caplog):
    caplog.set_level(logging.DEBUG)
    bot.handler(_event(), None)
    bot.handler(_event(secret="wrong-secret"), None)
    bot.handler(_event("not json"), None)
    bot.handler(_update_event(_message(**{"from": {"id": 9191}})), None)

    for sensitive in (
        SECRET,
        "wrong-secret",
        "/workflows",
        "not json",
        str(TRADER_ID),
        "9191",
    ):
        assert sensitive not in caplog.text
