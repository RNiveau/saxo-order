import re
from datetime import datetime
from typing import Any

from model.enum_with_get_value import EnumWithGetValue
from telegram_bot import creation, messages
from telegram_bot.reader import DynamoDBReader
from telegram_bot.replies import Reply

COMMAND_PATTERN = re.compile(r"/(\w+)(?:@\w+)?")


class BotCommand(EnumWithGetValue):
    DAY = "jour"
    WORKFLOWS = "workflows"
    ALERTS = "alertes"
    CREATE = "creer"


HELP = "\n".join(
    [
        "Commandes disponibles :",
        f"/{BotCommand.DAY} : workflows déclenchés et brief du jour",
        f"/{BotCommand.WORKFLOWS} : workflows déclenchés aujourd'hui",
        f"/{BotCommand.ALERTS} : brief du jour",
        f"/{BotCommand.CREATE} ITP:xpar : créer un workflow",
    ]
)


def reply_to(
    message: dict[str, Any], reader: DynamoDBReader, now: datetime
) -> Reply:
    text = message.get("text")
    command = _parse(text)
    if isinstance(text, str):
        if command == BotCommand.CREATE:
            return creation.start(text)
        question = message.get("reply_to_message")
        draft = question.get("text") if isinstance(question, dict) else None
        if (
            command is None
            and isinstance(draft, str)
            and creation.is_draft(draft)
        ):
            return creation.enter_numbers(draft, text, now.date())
    return Reply(answer(text, reader, now))


def answer(text: object, reader: DynamoDBReader, now: datetime) -> str:
    today = now.date()
    match _parse(text):
        case BotCommand.DAY:
            return messages.day(
                reader.get_orders(today),
                reader.get_latest_digest(today),
                today,
            )
        case BotCommand.WORKFLOWS:
            return messages.workflows(reader.get_orders(today), today)
        case BotCommand.ALERTS:
            return messages.brief(reader.get_latest_digest(today), today)
        case _:
            return HELP


def _parse(text: object) -> BotCommand | None:
    if not isinstance(text, str) or not text.strip():
        return None
    match = COMMAND_PATTERN.fullmatch(text.split()[0])
    if match is None:
        return None
    try:
        return BotCommand.get_value(match.group(1))
    except ValueError:
        return None
