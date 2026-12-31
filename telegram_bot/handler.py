import base64
import hmac
import json
import logging
import os
from datetime import datetime
from functools import cache
from http import HTTPStatus
from typing import Any

from botocore.exceptions import ClientError

from telegram_bot import creation
from telegram_bot.commands import reply_to
from telegram_bot.reader import PARIS, DynamoDBReader, create_dynamodb_resource
from telegram_bot.replies import Reply
from telegram_bot.writer import DynamoDBWriter

SECRET_HEADER = "x-telegram-bot-api-secret-token"
SECRET_VARIABLE = "TELEGRAM_WEBHOOK_SECRET"
TRADER_ID_VARIABLE = "TELEGRAM_TRADER_ID"
PRIVATE_CHAT = "private"
UNAVAILABLE = "Service indisponible, réessayez plus tard."
CLICK_UNAVAILABLE = (
    "Service indisponible. Appuyez à nouveau sur le même bouton : "
    "le workflow ne sera pas créé deux fois."
)

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

Response = dict[str, Any]


def handler(event: dict[str, Any], _context: Any) -> Response:
    """Answer a Telegram update received through API Gateway.

    Headers, secret and message content must never be logged.
    """
    if not _has_valid_secret(event):
        logger.warning("Call rejected: missing or wrong secret")
        return _response(HTTPStatus.FORBIDDEN)

    update = _read_update(event)
    click = _get_dict(update, "callback_query")
    message = _get_dict(click or update, "message")
    sender = _get_dict(click or message, "from")
    trader_id = os.environ.get(TRADER_ID_VARIABLE, "")
    if not _is_from_trader(sender, _get_dict(message, "chat"), trader_id):
        logger.warning("Update ignored: not a private message of the trader")
        return _response(HTTPStatus.OK)

    now = datetime.now(PARIS)
    reply: Reply | None
    try:
        if click:
            reply = creation.click(
                click.get("data"), message, _get_writer(), now
            )
        else:
            reply = reply_to(message, _get_reader(), now)
    except Exception as e:
        logger.error(f"Command failed: {_describe(e)}")
        reply = Reply(CLICK_UNAVAILABLE if click else UNAVAILABLE)
    if reply is None:
        return _response(
            HTTPStatus.OK,
            {
                "method": "answerCallbackQuery",
                "callback_query_id": click.get("id"),
            },
        )
    return _response(HTTPStatus.OK, reply.to_payload(trader_id))


@cache
def _get_reader() -> DynamoDBReader:
    return DynamoDBReader(create_dynamodb_resource())


@cache
def _get_writer() -> DynamoDBWriter:
    return DynamoDBWriter(create_dynamodb_resource())


def _has_valid_secret(event: dict[str, Any]) -> bool:
    expected = os.environ.get(SECRET_VARIABLE, "")
    if not expected:
        logger.error(f"{SECRET_VARIABLE} is not configured")
        return False
    headers = {
        name.lower(): value
        for name, value in (event.get("headers") or {}).items()
    }
    received = headers.get(SECRET_HEADER) or ""
    return hmac.compare_digest(
        received.encode(errors="replace"), expected.encode()
    )


def _read_update(event: dict[str, Any]) -> dict[str, Any]:
    body = event.get("body") or ""
    try:
        if event.get("isBase64Encoded"):
            body = base64.b64decode(body)
        update = json.loads(body)
    except (ValueError, RecursionError):
        return {}
    return update if isinstance(update, dict) else {}


def _get_dict(source: dict[str, Any], key: str) -> dict[str, Any]:
    value = source.get(key)
    return value if isinstance(value, dict) else {}


def _is_from_trader(
    sender: dict[str, Any], chat: dict[str, Any], trader_id: str
) -> bool:
    if not trader_id:
        logger.error(f"{TRADER_ID_VARIABLE} is not configured")
        return False
    return (
        chat.get("type") == PRIVATE_CHAT
        and str(sender.get("id")) == trader_id
        and str(chat.get("id")) == trader_id
    )


def _describe(error: Exception) -> str:
    name = type(error).__name__
    if isinstance(error, ClientError):
        return f"{name} {error.response.get('Error', {}).get('Code')}"
    return name


def _response(
    status: HTTPStatus, payload: dict[str, Any] | None = None
) -> Response:
    return {
        "statusCode": status.value,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(payload) if payload else "",
    }
