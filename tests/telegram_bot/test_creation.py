from datetime import datetime
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock

import pytest

from client.aws_client import DynamoDBClient
from engines import workflow_loader
from model.workflow import IndicatorType
from model.workflow_api import WorkflowCreateRequest
from services.workflow_service import WorkflowService
from telegram_bot.commands import HELP, reply_to
from telegram_bot.creation import (
    CANCELLED_HEADER,
    CREATED_HEADER,
    START_OVER,
    US_COUNTRY_CODES,
    USAGE,
    click,
)
from telegram_bot.reader import PARIS, DynamoDBReader
from telegram_bot.replies import Reply
from telegram_bot.writer import DynamoDBWriter
from utils.helper import US_EXCHANGE_SUFFIXES

NOW = datetime(2026, 12, 31, 10, 0, tzinfo=PARIS)


DRAFT = "🆕 New workflow\nIndex: A\nCFD: A\nMarket: US"


class Phone:
    """The trader's side of the chat: what Telegram shows and sends back."""

    def __init__(self, dynamodb: Any) -> None:
        self.dynamodb = dynamodb
        self.message_id = 1
        self.shown = Reply("")

    def send(self, text: str, reply: bool = False) -> Reply:
        message: Dict[str, Any] = {"text": text}
        if reply:
            message["reply_to_message"] = {"text": self.shown.text}
        return self._show(
            reply_to(message, DynamoDBReader(self.dynamodb), NOW)
        )

    def press(self, data: str) -> Optional[Reply]:
        assert data in [button.data for button in self.shown.buttons]
        assert len(data.encode()) <= 64
        reply = self.click(data, self.shown.text)
        return None if reply is None else self._show(reply)

    def click(self, data: Any, text: Optional[str]) -> Optional[Reply]:
        message = {"message_id": self.message_id, "date": 1, "chat": {"id": 4}}
        if text is not None:
            message["text"] = text
        return click(data, message, DynamoDBWriter(self.dynamodb), NOW)

    def _show(self, reply: Reply) -> Reply:
        if reply.edited_message_id is None:
            self.message_id += 1
        else:
            assert reply.edited_message_id == self.message_id
            assert not reply.force_reply
        self.shown = reply
        return reply

    def fill(self, command: str, indicator: str, unit: str, way: str) -> Reply:
        self.send(command)
        self.press(f"indicator:{indicator}")
        self.press(f"unit:{unit}")
        reply = self.press(f"direction:{way}")
        assert reply is not None
        return reply

    @property
    def workflows(self) -> List[Dict[str, Any]]:
        return self.dynamodb.tables["workflows"].items


@pytest.fixture
def phone(dynamodb) -> Phone:
    return Phone(dynamodb)


VALUES: Dict[IndicatorType, Any] = {
    IndicatorType.MA7: ("20 0,1", {}, 20),
    IndicatorType.MA50: ("20 0.1", {}, 20),
    IndicatorType.MA200: ("20 0.1", {}, 20),
    IndicatorType.BBB: ("20 0.1", {}, 20),
    IndicatorType.BBH: ("20 0.1", {}, 20),
    IndicatorType.COMBO: ("0.1", {}, 1),
    IndicatorType.POL: ("24100.5 20 0.1", {"value": 24100.5}, 20),
    IndicatorType.ZONE: (
        "24100 24150 0.1",
        {"value": 24100, "zone_value": 24150},
        1,
    ),
    IndicatorType.INCLINED: (
        "10/12/2026 98 05/10/2026 102.5 20 0.1",
        {
            "x1": {"date": "2026-10-05", "price": 102.5},
            "x2": {"date": "2026-12-10", "price": 98},
        },
        20,
    ),
}


@pytest.mark.parametrize("buy", [True, False])
@pytest.mark.parametrize("indicator", list(IndicatorType))
async def test_same_workflow_as_the_ui(phone, monkeypatch, indicator, buy):
    numbers, ui_indicator, spread = VALUES[indicator]
    way = "buy" if buy else "sell"
    phone.send("/create dax.i ger40.i")
    phone.press("market:eu")
    phone.press(f"indicator:{indicator}")
    phone.press("unit:daily")
    question = phone.press(f"direction:{way.capitalize()}")
    assert question.force_reply
    phone.send(numbers, reply=True)
    phone.press("confirm:create")

    resource = AsyncMock()
    table = resource.Table.return_value
    table.put_item.return_value = {"ResponseMetadata": {"HTTPStatusCode": 200}}
    await WorkflowService(
        DynamoDBClient(dynamodb_resource=resource)
    ).create_workflow(
        WorkflowCreateRequest.model_validate(
            {
                "name": f"{way} {indicator} daily GER40.I".upper(),
                "index": "DAX.I",
                "cfd": "GER40.I",
                "enable": True,
                "dry_run": False,
                "conditions": [
                    {
                        "indicator": {
                            "name": indicator.value,
                            "ut": "daily",
                            **ui_indicator,
                        },
                        "close": {
                            "direction": "above" if buy else "below",
                            "ut": "h1",
                            "spread": spread,
                        },
                    }
                ],
                "trigger": {
                    "ut": "h1",
                    "location": "higher" if buy else "lower",
                    "order_direction": way,
                    "quantity": 0.1,
                },
            }
        )
    )
    from_ui = table.put_item.call_args.kwargs["Item"]
    (from_bot,) = phone.workflows
    generated = {"id", "created_at", "updated_at"}
    assert from_bot.keys() - from_ui.keys() == {"asset_check_pending"}
    assert from_bot["asset_check_pending"] is True
    assert from_bot["created_at"] == "2026-12-31T09:00:00Z"
    assert {k: from_bot[k] for k in from_ui.keys() - generated} == {
        k: from_ui[k] for k in from_ui.keys() - generated
    }

    monkeypatch.setattr(
        workflow_loader, "_load_from_yaml", lambda *_: phone.workflows
    )
    (loaded,) = await workflow_loader.load_workflows(force_from_disk=True)
    assert loaded.conditions[0].indicator.name == indicator
    assert loaded.dry_run is False


@pytest.mark.parametrize(
    "command, market, index, cfd, is_us",
    [
        ("/create itp:XPAR", None, "ITP:xpar", "ITP:xpar", False),
        ("/create SAP:xetr", None, "SAP:xetr", "SAP:xetr", False),
        ("/create AAPL:xnas", None, "AAPL:xnas", "AAPL:xnas", True),
        ("/create ITP", "xpar", "ITP:xpar", "ITP:xpar", False),
        ("/create AAPL", "xnas", "AAPL:xnas", "AAPL:xnas", True),
        ("/create IBM", "xnys", "IBM:xnys", "IBM:xnys", True),
        ("/create DAX.I GER40.I", "eu", "DAX.I", "GER40.I", False),
        ("/create US500.I", "us", "US500.I", "US500.I", True),
    ],
)
def test_asset_and_market(phone, command, market, index, cfd, is_us):
    phone.send(command)
    if market:
        phone.press(f"market:{market}")
    phone.press("indicator:combo")
    phone.press("unit:h1")
    phone.press("direction:Buy")
    phone.send("1", reply=True)
    phone.press("confirm:create")

    (workflow,) = phone.workflows
    assert workflow["index"] == index
    assert workflow["cfd"] == cfd
    assert workflow["is_us"] is is_us


def test_two_codes_are_not_given_a_country(phone):
    reply = phone.send("/create DAX.I GER40.I")

    assert [b.data for b in reply.buttons] == ["market:eu", "market:us"]


def test_us_country_codes_match_the_engine():
    assert {f":{c}" for c in US_COUNTRY_CODES} == set(US_EXCHANGE_SUFFIXES)


@pytest.mark.parametrize(
    "command", ["/create", "/create a b c", "/create A&x=1", "/create ITP:"]
)
def test_unusable_asset_gives_the_usage(phone, command):
    reply = phone.send(command)

    assert USAGE in reply.text
    assert not reply.buttons


@pytest.mark.parametrize(
    "indicator, numbers, error",
    [
        ("zone", "24100 0.1", "Wrong number of values"),
        ("zone", "24100 24150 20 0.1", "Wrong number of values"),
        ("zone", "24100 24100.0 0.1", "bounds must be different"),
        ("ma50", "0 0.1", "greater than zero"),
        ("ma50", "-1 0.1", "Invalid number"),
        ("ma50", "NaN 0.1", "Invalid number"),
        ("ma50", "1e5 0.1", "Invalid number"),
        ("inclined", "32/10/2026 1 10/12/2026 2 1 1", "Invalid date"),
        ("inclined", "05/10/26 1 10/12/2026 2 1 1", "Invalid date"),
        ("inclined", "05/10/2026 1 01/01/2027 2 1 1", "future"),
        ("inclined", "05/10/2026 1 05/10/2026 2 1 1", "different"),
        ("inclined", "05/10/0026 1 10/12/2026 2 1 1", "too old"),
        ("inclined", "30/12/2025 1 10/12/2026 2 1 1", "too old"),
        ("inclined", "04/12/2026 1 06/12/2026 2 1 1", "trading day"),
    ],
)
def test_invalid_numbers_can_be_corrected(phone, indicator, numbers, error):
    phone.fill("/create ITP:xpar", indicator, "h1", "Buy")

    reply = phone.send(numbers, reply=True)

    assert error in reply.text
    assert "example:" in reply.text
    assert reply.force_reply
    assert not phone.workflows

    valid = VALUES[IndicatorType(indicator)][0]
    assert phone.send(valid, reply=True).buttons


def test_oldest_accepted_point(phone):
    phone.fill("/create ITP:xpar", "inclined", "h1", "Buy")

    assert phone.send("31/12/2025 1 10/12/2026 2 1 1", reply=True).buttons


def test_summary_can_be_corrected_by_replying(phone):
    phone.fill("/create ITP:xpar", "ma50", "h1", "Buy")
    assert "previous summary" not in phone.send("20 1", True).text

    assert "previous summary" in phone.send("30 2", True).text
    phone.press("confirm:create")

    (workflow,) = phone.workflows
    assert workflow["trigger"]["quantity"] == 2
    assert workflow["conditions"][0]["close"]["spread"] == 30


def test_failed_correction_still_cancels_the_previous_summary(phone):
    phone.fill("/create ITP:xpar", "ma50", "h1", "Buy")
    phone.send("20 1", True)

    assert "previous summary" in phone.send("oops", True).text
    assert "previous summary" in phone.send("oops", True).text
    assert "previous summary" in phone.send("30 2", True).text


def test_summary_shows_deduced_values(phone):
    phone.fill("/create DAX.I:xetr", "zone", "h1", "Sell")
    text = phone.send("24100 24150 0.1", reply=True).text

    for value in (
        "SELL ZONE H1 DAX.I:xetr",
        "24100 and 24150",
        "below",
        "lower",
        "breakout",
        "quantity: 0.1",
        "no dry run",
        "no end date",
    ):
        assert value in text


def test_creating_twice_gives_one_workflow(phone):
    phone.fill("/create ITP:xpar", "combo", "h1", "Buy")
    summary = phone.send("1", reply=True)

    first = phone.press("confirm:create")
    again = phone.click("confirm:create", summary.text)

    assert first == again
    assert first.text.startswith(CREATED_HEADER)
    assert "not checked yet" in first.text
    assert phone.click("confirm:create", first.text) is None
    assert len(phone.workflows) == 1


def test_cancelling_creates_nothing(phone):
    phone.fill("/create ITP:xpar", "combo", "h1", "Buy")
    phone.send("1", reply=True)

    cancelled = phone.press("confirm:cancel")

    assert cancelled.text.startswith(CANCELLED_HEADER)
    assert "the workflow exists" in cancelled.text
    assert not cancelled.buttons
    assert phone.click("confirm:create", cancelled.text) is None
    assert not phone.workflows


def test_choice_clicked_twice_shows_the_same_question(phone):
    phone.send("/create ITP:xpar")
    question = phone.press("indicator:zone")

    assert phone.click("indicator:combo", question.text) == question


@pytest.mark.parametrize(
    "data, text",
    [
        ("indicator:zone", None),
        ("indicator:zone", "another message"),
        (None, DRAFT),
        ("indicator:rsi", DRAFT),
        ("indicator", DRAFT),
        ("confirm:create", "🆕 New workflow\nIndex: A\nCFD: A"),
        ("market:US", "🆕 New workflow\nIndex: &\nCFD: A"),
    ],
)
def test_unusable_click_asks_to_start_over(phone, data, text):
    assert phone.click(data, text) == Reply(START_OVER)
    assert not phone.workflows


def test_unsupported_unit_is_refused(phone):
    phone.send("/create ITP:xpar")
    question = phone.press("indicator:zone")

    assert phone.click("unit:monthly", question.text) == Reply(START_OVER)


def test_reply_before_the_question_asks_to_start_over(phone):
    phone.send("/create ITP:xpar")

    assert phone.send("20 1", reply=True).text == START_OVER


def test_other_replies_and_commands_are_unchanged(phone):
    assert phone.send("thanks", reply=True).text == HELP
    phone.fill("/create ITP:xpar", "ma50", "h1", "Buy")
    assert phone.send("/workflows", reply=True).text.startswith("No workflow")
