from datetime import datetime

import pytest

from telegram_bot.commands import HELP, answer
from telegram_bot.reader import PARIS, DynamoDBReader

NOW = datetime(2026, 12, 30, 20, 0, tzinfo=PARIS)


@pytest.fixture
def reader(dynamodb, make_order, make_digest) -> DynamoDBReader:
    dynamodb.tables["workflow_orders"].items = [make_order()]
    dynamodb.tables["alert_digests"].items = [make_digest()]
    return DynamoDBReader(dynamodb)


@pytest.mark.parametrize(
    "text, has_workflows, has_brief",
    [
        ("/jour", True, True),
        ("/workflows", True, False),
        ("/alertes", False, True),
        ("/jour@my_bot", True, True),
        (" /Alertes merci", False, True),
    ],
)
def test_command_content(reader, text, has_workflows, has_brief):
    result = answer(text, reader, NOW)

    assert ("DAX breakout" in result) is has_workflows
    assert ("Brief du" in result) is has_brief


@pytest.mark.parametrize(
    "text", [None, "", "  ", "/start", "jour", "/jour@", "/journal", 12]
)
def test_anything_else_lists_the_commands(reader, text):
    assert answer(text, reader, NOW) == HELP


def test_help_names_every_command():
    for command in ("/jour", "/workflows", "/alertes", "/creer"):
        assert command in HELP
