import re
from datetime import datetime

from model.enum_with_get_value import EnumWithGetValue
from telegram_bot import messages
from telegram_bot.reader import DynamoDBReader

COMMAND_PATTERN = re.compile(r"/(\w+)(?:@\w+)?")


class BotCommand(EnumWithGetValue):
    DAY = "jour"
    WORKFLOWS = "workflows"
    ALERTS = "alertes"


HELP = "\n".join(
    [
        "Commandes disponibles :",
        f"/{BotCommand.DAY} : workflows déclenchés et brief du jour",
        f"/{BotCommand.WORKFLOWS} : workflows déclenchés aujourd'hui",
        f"/{BotCommand.ALERTS} : brief du jour",
    ]
)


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
