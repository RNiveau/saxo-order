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

from telegram_bot.commands import answer
from telegram_bot.reader import PARIS, DynamoDBReader, create_dynamodb_resource

SECRET_HEADER = "x-telegram-bot-api-secret-token"
SECRET_VARIABLE = "TELEGRAM_WEBHOOK_SECRET"
TRADER_ID_VARIABLE = "TELEGRAM_TRADER_ID"
PRIVATE_CHAT = "private"
UNAVAILABLE = "Service indisponible, réessayez plus tard."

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

    message = _read_message(event)
    trader_id = os.environ.get(TRADER_ID_VARIABLE, "")
    if not _is_from_trader(message, trader_id):
        logger.warning("Update ignored: not a private message of the trader")
        return _response(HTTPStatus.OK)

    try:
        text = answer(message.get("text"), _get_reader(), datetime.now(PARIS))
    except Exception as e:
        logger.error(f"Command failed: {_describe(e)}")
        text = UNAVAILABLE
    return _reply(trader_id, text)


@cache
def _get_reader() -> DynamoDBReader:
    return DynamoDBReader(create_dynamodb_resource())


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


def _read_message(event: dict[str, Any]) -> dict[str, Any]:
    body = event.get("body") or ""
    try:
        if event.get("isBase64Encoded"):
            body = base64.b64decode(body)
        update = json.loads(body)
    except (ValueError, RecursionError):
        return {}
    message = update.get("message") if isinstance(update, dict) else None
    return message if isinstance(message, dict) else {}


def _is_from_trader(message: dict[str, Any], trader_id: str) -> bool:
    if not trader_id:
        logger.error(f"{TRADER_ID_VARIABLE} is not configured")
        return False
    chat = message.get("chat")
    sender = message.get("from")
    if not isinstance(chat, dict) or not isinstance(sender, dict):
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


def _reply(chat_id: str, text: str) -> Response:
    return _response(
        HTTPStatus.OK,
        {
            "method": "sendMessage",
            "chat_id": chat_id,
            "text": text,
            "link_preview_options": {"is_disabled": True},
        },
    )


def _response(
    status: HTTPStatus, payload: dict[str, Any] | None = None
) -> Response:
    return {
        "statusCode": status.value,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(payload) if payload else "",
    }
