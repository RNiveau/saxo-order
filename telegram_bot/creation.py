"""Creation of a workflow, one choice at a time (spec 033).

The choices are written in the bot's messages and read back from them:
nothing is stored until the trader confirms.
"""

import re
import uuid
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from model.enum import Direction
from model.enum_with_get_value import EnumWithGetValue
from model.workflow import (
    IndicatorType,
    UnitTime,
    WorkflowDirection,
    WorkflowLocation,
    WorkflowSignal,
)
from telegram_bot.reader import Item
from telegram_bot.replies import Button, Reply
from telegram_bot.writer import DynamoDBWriter

DRAFT_HEADER = "🆕 Nouveau workflow"
CREATED_HEADER = "✅ Workflow créé"
CANCELLED_HEADER = "❌ Création annulée"
CANCELLED = "\n".join(
    [
        CANCELLED_HEADER,
        "Si vous aviez déjà appuyé sur « Créer », le workflow existe : "
        "vérifiez dans l'interface.",
    ]
)

USAGE = "\n".join(
    [
        "Indiquez l'actif, avec son code pays s'il en a un :",
        "/creer ITP:xpar",
        "/creer DAX.I GER40.I (indice, puis CFD)",
    ]
)
START_OVER = "Ce message n'est plus utilisable. Recommencez avec /creer."

# The same rule as utils.helper.market_name_from_symbol, which the image does
# not carry.
US_COUNTRY_CODES = ("xnys", "xnas", "xase")

CODE_PATTERN = re.compile(r"[A-Za-z0-9._/-]{1,30}(:[A-Za-z0-9_]{2,10})?")
NUMBER_PATTERN = re.compile(r"[0-9]{1,9}([.,][0-9]{1,6})?")
DATE_FORMAT = "%d/%m/%Y"
# The engine asks Saxo about each weekday of the line, twice, at every run:
# a longer line could use up the time of the whole run.
MAX_POINT_AGE = timedelta(days=365)
TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
UNUSED_SPREAD = Decimal(1)


class CreationStep(EnumWithGetValue):
    MARKET = "market"
    INDICATOR = "indicator"
    UNIT = "unit"
    DIRECTION = "direction"
    CONFIRM = "confirm"


class Confirmation(EnumWithGetValue):
    CREATE = "create"
    CANCEL = "cancel"


class Region(EnumWithGetValue):
    EUROPE = "Europe"
    US = "US"


class Label(EnumWithGetValue):
    INDEX = "Indice"
    CFD = "CFD"
    REGION = "Marché"
    INDICATOR = "Indicateur"
    UNIT = "Unité"
    DIRECTION = "Sens"
    NUMBERS = "Saisie"


INDICATOR_LABELS = {
    IndicatorType.MA7: "MM7",
    IndicatorType.MA50: "MM50",
    IndicatorType.MA200: "MM200",
    IndicatorType.COMBO: "Combo",
    IndicatorType.BBB: "BBB",
    IndicatorType.BBH: "BBH",
    IndicatorType.POL: "Polarité",
    IndicatorType.ZONE: "Zone",
    IndicatorType.INCLINED: "Droite inclinée",
}
UNITS = {
    UnitTime.M15: "15m",
    UnitTime.H1: "H1",
    UnitTime.H4: "H4",
    UnitTime.D: "Daily",
    UnitTime.W: "Weekly",
}
DIRECTION_LABELS = {
    Direction.BUY: "Achat",
    Direction.SELL: "Vente",
}
COUNTRY_LABELS = {
    "xpar": "Paris",
    "xnas": "Nasdaq",
    "xnys": "NYSE",
}
REGION_LABELS = {
    Region.EUROPE: "Sans code pays, Europe",
    Region.US: "Sans code pays, US",
}


class InvalidInput(ValueError):
    """Its message is shown to the trader."""


@dataclass(frozen=True)
class Point:
    day: date
    price: Decimal


@dataclass(frozen=True)
class Numbers:
    quantity: Decimal
    spread: Decimal | None = None
    value: Decimal | None = None
    zone_value: Decimal | None = None
    points: tuple[Point, Point] | None = None


@dataclass(frozen=True)
class Draft:
    index: str
    cfd: str
    region: Region | None = None
    indicator: IndicatorType | None = None
    unit: UnitTime | None = None
    direction: Direction | None = None
    numbers: str | None = None


@dataclass(frozen=True)
class CompleteDraft:
    index: str
    cfd: str
    region: Region
    indicator: IndicatorType
    unit: UnitTime
    direction: Direction
    numbers: Numbers

    @property
    def name(self) -> str:
        return (
            f"{self.direction} {self.indicator} {self.unit}".upper()
            + f" {self.cfd}"
        )

    @property
    def close_direction(self) -> WorkflowDirection:
        if self.direction == Direction.BUY:
            return WorkflowDirection.ABOVE
        return WorkflowDirection.BELOW

    @property
    def location(self) -> WorkflowLocation:
        if self.direction == Direction.BUY:
            return WorkflowLocation.HIGHER
        return WorkflowLocation.LOWER


def start(text: str) -> Reply:
    codes = text.split()[1:]
    if len(codes) not in (1, 2):
        return Reply(USAGE)
    if any(CODE_PATTERN.fullmatch(code) is None for code in codes):
        return Reply(f"Code invalide.\n{USAGE}")
    index, cfd = _normalize(codes[0]), _normalize(codes[-1])
    return _ask(Draft(index, cfd, region=_region(cfd)))


def is_draft(text: object) -> bool:
    return isinstance(text, str) and DRAFT_HEADER in text.split("\n")


def enter_numbers(draft_text: str, text: str, today: date) -> Reply:
    """Handle a reply to the bot's question, or to a summary to correct it."""
    try:
        draft = _parse_draft(draft_text)
        if None in (draft.region, draft.unit, draft.direction):
            raise ValueError("Incomplete draft")
    except ValueError:
        return Reply(START_OVER)
    is_correction = draft.numbers is not None
    draft = replace(draft, numbers=" ".join(text.split()))
    try:
        return _summary(draft, today, is_correction)
    except InvalidInput as e:
        return _ask_numbers(replace(draft, numbers=None), error=str(e))


def click(
    data: object,
    message: dict[str, Any],
    writer: DynamoDBWriter,
    now: datetime,
) -> Reply | None:
    """Handle a button. None: the message was already dealt with."""
    text = message.get("text")
    if isinstance(text, str) and text.startswith(
        (CREATED_HEADER, CANCELLED_HEADER)
    ):
        return None
    try:
        if not isinstance(text, str) or not isinstance(data, str):
            raise ValueError("Unreadable click")
        name, _, value = data.partition(":")
        step = CreationStep.get_value(name)
        draft = _parse_draft(text)
        if step == CreationStep.CONFIRM:
            return _confirm(value, draft, message, writer, now)
        # Otherwise a double click: the choice is already made
        if step == _next_step(draft):
            draft = _choose(draft, step, value)
        reply = _ask(draft)
        if reply.force_reply:
            # Telegram cannot ask for a reply in an edited message
            return reply
        return replace(reply, edited_message_id=_id(message))
    except ValueError:
        return Reply(START_OVER)


def _confirm(
    value: str,
    draft: Draft,
    message: dict[str, Any],
    writer: DynamoDBWriter,
    now: datetime,
) -> Reply:
    if Confirmation.get_value(value) == Confirmation.CANCEL:
        return Reply(CANCELLED, edited_message_id=_id(message))
    complete = _complete(draft, now.date())
    writer.create_workflow(
        _build_item(complete, _workflow_id(message), now.astimezone(UTC))
    )
    return Reply(
        "\n".join(
            [
                CREATED_HEADER,
                *_details(complete),
                "",
                "⏳ Actif pas encore vérifié : il le sera au prochain "
                "passage du moteur, et vous recevrez le résultat.",
            ]
        ),
        edited_message_id=_id(message),
    )


def _workflow_id(message: dict[str, Any]) -> str:
    """The same for every click on a given summary."""
    key = f"{message['chat']['id']}:{_id(message)}:{message.get('date')}"
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"telegram-workflow:{key}"))


def _id(message: dict[str, Any]) -> int:
    message_id = message.get("message_id")
    if not isinstance(message_id, int):
        raise ValueError("Message without id")
    return message_id


def _normalize(code: str) -> str:
    symbol, separator, country = code.partition(":")
    return f"{symbol.upper()}{separator}{country.lower()}"


def _region(cfd: str) -> Region | None:
    _, separator, country = cfd.partition(":")
    if not separator:
        return None
    return Region.US if country in US_COUNTRY_CODES else Region.EUROPE


def _next_step(draft: Draft) -> CreationStep | None:
    """None: only the numbers are missing."""
    if draft.region is None:
        return CreationStep.MARKET
    if draft.indicator is None:
        return CreationStep.INDICATOR
    if draft.unit is None:
        return CreationStep.UNIT
    if draft.direction is None:
        return CreationStep.DIRECTION
    return None


def _choose(draft: Draft, step: CreationStep, value: str) -> Draft:
    match step:
        case CreationStep.MARKET:
            if value in COUNTRY_LABELS and draft.index == draft.cfd:
                code = f"{draft.cfd}:{value}"
                return replace(
                    draft, index=code, cfd=code, region=_region(code)
                )
            return replace(draft, region=Region.get_value(value))
        case CreationStep.INDICATOR:
            return replace(draft, indicator=IndicatorType.get_value(value))
        case CreationStep.UNIT:
            return replace(draft, unit=_unit(value))
        case CreationStep.DIRECTION:
            return replace(draft, direction=Direction.get_value(value))
        case _:
            raise ValueError(f"Not a choice: {step}")


def _unit(value: str) -> UnitTime:
    unit = UnitTime.get_value(value)
    if unit not in UNITS:
        raise ValueError(f"Unsupported unit: {unit}")
    return unit


def _ask(draft: Draft) -> Reply:
    match _next_step(draft):
        case CreationStep.MARKET:
            choices: dict[str, str] = {}
            if draft.index == draft.cfd:
                choices |= COUNTRY_LABELS
            choices |= {str(k): v for k, v in REGION_LABELS.items()}
            return _question(
                draft, "Quel marché ?", CreationStep.MARKET, choices
            )
        case CreationStep.INDICATOR:
            return _question(
                draft,
                "Quel indicateur ?",
                CreationStep.INDICATOR,
                {str(k): v for k, v in INDICATOR_LABELS.items()},
            )
        case CreationStep.UNIT:
            return _question(
                draft,
                "Quelle unité de temps ?",
                CreationStep.UNIT,
                {str(k): v for k, v in UNITS.items()},
            )
        case CreationStep.DIRECTION:
            return _question(
                draft,
                "Quel sens ?",
                CreationStep.DIRECTION,
                {str(k): v for k, v in DIRECTION_LABELS.items()},
            )
        case _:
            return _ask_numbers(draft)


def _question(
    draft: Draft, question: str, step: CreationStep, choices: dict[str, str]
) -> Reply:
    return Reply(
        "\n".join([DRAFT_HEADER, *_draft_lines(draft), "", question]),
        buttons=tuple(
            Button(label, f"{step}:{value}")
            for value, label in choices.items()
        ),
    )


def _ask_numbers(draft: Draft, error: str | None = None) -> Reply:
    if draft.indicator is None:
        raise ValueError("Missing indicator")
    return Reply(
        "\n".join(
            [
                *([f"⚠️ {error}", ""] if error else []),
                DRAFT_HEADER,
                *_draft_lines(draft),
                "",
                "Répondez à ce message avec :",
                _expected_format(draft.indicator),
            ]
        ),
        force_reply=True,
    )


def _expected_format(indicator: IndicatorType) -> str:
    match indicator:
        case IndicatorType.COMBO:
            return "quantité (exemple : 0.1)"
        case IndicatorType.POL:
            return "prix, spread, quantité (exemple : 24100 20 0.1)"
        case IndicatorType.ZONE:
            return "deux bornes, quantité (exemple : 24100 24150 0.1)"
        case IndicatorType.INCLINED:
            return (
                "date et prix du premier point, date et prix du second, "
                "spread, quantité "
                "(exemple : 05/10/2026 102.5 10/12/2026 98 1 10)"
            )
        case _:
            return "spread, quantité (exemple : 20 0.1)"


def _draft_lines(draft: Draft) -> list[str]:
    values = {
        Label.INDEX: draft.index,
        Label.CFD: draft.cfd,
        Label.REGION: draft.region,
        Label.INDICATOR: draft.indicator and INDICATOR_LABELS[draft.indicator],
        Label.UNIT: draft.unit and UNITS[draft.unit],
        Label.DIRECTION: draft.direction and DIRECTION_LABELS[draft.direction],
        Label.NUMBERS: draft.numbers,
    }
    return [
        f"{label} : {value}"
        for label, value in values.items()
        if value is not None
    ]


def _parse_draft(text: str) -> Draft:
    """Raises ValueError when the message does not hold a valid draft."""
    if not is_draft(text):
        raise ValueError("Not a draft")
    lines = text.split("\n")
    values: dict[str, str] = {}
    for line in lines[lines.index(DRAFT_HEADER) + 1 :]:
        label, separator, value = line.partition(" : ")
        if not separator:
            break
        values[label] = value

    index, cfd = values.get(Label.INDEX, ""), values.get(Label.CFD, "")
    if not CODE_PATTERN.fullmatch(index) or not CODE_PATTERN.fullmatch(cfd):
        raise ValueError("Invalid code")
    region = values.get(Label.REGION)
    return Draft(
        index=index,
        cfd=cfd,
        region=None if region is None else Region.get_value(region),
        indicator=_from_label(INDICATOR_LABELS, values.get(Label.INDICATOR)),
        unit=_from_label(UNITS, values.get(Label.UNIT)),
        direction=_from_label(DIRECTION_LABELS, values.get(Label.DIRECTION)),
        numbers=values.get(Label.NUMBERS),
    )


def _from_label[T](labels: dict[T, str], label: str | None) -> T | None:
    if label is None:
        return None
    for value, known_label in labels.items():
        if known_label == label:
            return value
    raise ValueError("Unknown label")


def _complete(draft: Draft, today: date) -> CompleteDraft:
    if (
        draft.region is None
        or draft.indicator is None
        or draft.unit is None
        or draft.direction is None
        or draft.numbers is None
    ):
        raise ValueError("Incomplete draft")
    return CompleteDraft(
        index=draft.index,
        cfd=draft.cfd,
        region=draft.region,
        indicator=draft.indicator,
        unit=draft.unit,
        direction=draft.direction,
        numbers=_parse_numbers(draft.indicator, draft.numbers, today),
    )


def _parse_numbers(
    indicator: IndicatorType, text: str, today: date
) -> Numbers:
    values = text.split()
    match indicator, values:
        case IndicatorType.COMBO, [quantity]:
            return Numbers(_number(quantity))
        case IndicatorType.POL, [value, spread, quantity]:
            return Numbers(
                _number(quantity), _number(spread), value=_number(value)
            )
        case IndicatorType.ZONE, [value, zone_value, quantity]:
            return Numbers(
                _number(quantity),
                value=_number(value),
                zone_value=_number(zone_value),
            )
        case IndicatorType.INCLINED, [d1, p1, d2, p2, spread, quantity]:
            return Numbers(
                _number(quantity),
                _number(spread),
                points=_points(
                    Point(_day(d1, today), _number(p1)),
                    Point(_day(d2, today), _number(p2)),
                ),
            )
        case (
            (
                IndicatorType.MA7
                | IndicatorType.MA50
                | IndicatorType.MA200
                | IndicatorType.BBB
                | IndicatorType.BBH
            ),
            [spread, quantity],
        ):
            return Numbers(_number(quantity), _number(spread))
        case _:
            raise InvalidInput(
                f"Nombre de valeurs incorrect ({len(values)} reçues)."
            )


def _number(text: str) -> Decimal:
    if NUMBER_PATTERN.fullmatch(text) is None:
        raise InvalidInput(f"Nombre invalide : {text[:30]}")
    number = Decimal(text.replace(",", "."))
    if number <= 0:
        raise InvalidInput("Les nombres doivent être supérieurs à zéro.")
    return number


def _day(text: str, today: date) -> date:
    try:
        day = datetime.strptime(text, DATE_FORMAT).date()
    except ValueError:
        raise InvalidInput(
            f"Date invalide : {text[:30]} (attendu : JJ/MM/AAAA)"
        ) from None
    if day > today:
        raise InvalidInput("Les dates ne peuvent pas être dans le futur.")
    if day < today - MAX_POINT_AGE:
        raise InvalidInput(
            f"Date trop ancienne : {text[:30]} "
            f"({MAX_POINT_AGE.days} jours au maximum)"
        )
    return day


def _points(first: Point, second: Point) -> tuple[Point, Point]:
    if first.day == second.day:
        raise InvalidInput("Les deux dates doivent être différentes.")
    if first.day > second.day:
        first, second = second, first
    days = (second.day - first.day).days
    if all(
        (first.day + timedelta(days=n)).weekday() >= 5
        for n in range(1, days + 1)
    ):
        raise InvalidInput(
            "Il faut au moins un jour de bourse entre les deux dates."
        )
    return first, second


def _summary(draft: Draft, today: date, is_correction: bool) -> Reply:
    complete = _complete(draft, today)
    return Reply(
        "\n".join(
            [
                DRAFT_HEADER,
                *_draft_lines(draft),
                "",
                *_details(complete),
                "",
                *(
                    ["⚠️ N'utilisez plus le récapitulatif précédent."]
                    if is_correction
                    else []
                ),
                "Pour corriger les nombres, répondez à ce message.",
            ]
        ),
        buttons=(
            Button(
                "✅ Créer", f"{CreationStep.CONFIRM}:{Confirmation.CREATE}"
            ),
            Button(
                "❌ Annuler", f"{CreationStep.CONFIRM}:{Confirmation.CANCEL}"
            ),
        ),
    )


def _details(draft: CompleteDraft) -> list[str]:
    numbers = draft.numbers
    lines = [
        f"Nom : {draft.name}",
        f"Indice : {draft.index}, CFD : {draft.cfd}, "
        f"marché : {draft.region}",
        f"Indicateur : {INDICATOR_LABELS[draft.indicator]} "
        f"{UNITS[draft.unit]}",
    ]
    if numbers.zone_value is not None:
        lines.append(f"Bornes : {numbers.value} et {numbers.zone_value}")
    elif numbers.value is not None:
        lines.append(f"Prix : {numbers.value}")
    if numbers.points is not None:
        lines.extend(
            f"Point {position} : {point.day.strftime(DATE_FORMAT)} "
            f"à {point.price}"
            for position, point in enumerate(numbers.points, start=1)
        )
    spread = (
        f"{UNUSED_SPREAD} (non utilisé par cet indicateur)"
        if numbers.spread is None
        else str(numbers.spread)
    )
    return lines + [
        f"Clôture : {UNITS[UnitTime.H1]} {draft.close_direction}, "
        f"spread : {spread}",
        f"Déclencheur : {UNITS[UnitTime.H1]} {WorkflowSignal.BREAKOUT} "
        f"{draft.location}, {draft.direction.lower()}, "
        f"quantité : {numbers.quantity}",
        "Activé, sans dry run, sans date de fin, sans élément",
    ]


def _build_item(draft: CompleteDraft, workflow_id: str, now: datetime) -> Item:
    """The format of WorkflowService, plus the pending asset check."""
    numbers = draft.numbers
    indicator: Item = {
        "name": draft.indicator.value,
        "ut": draft.unit.value,
        "value": numbers.value,
        "zone_value": numbers.zone_value,
    }
    if numbers.points is not None:
        for key, point in zip(("x1", "x2"), numbers.points):
            indicator[key] = {
                "x": point.day.isoformat(),
                "y": point.price,
            }
    timestamp = now.strftime(TIMESTAMP_FORMAT)
    return {
        "id": workflow_id,
        "name": draft.name,
        "index": draft.index,
        "cfd": draft.cfd,
        "enable": True,
        "dry_run": False,
        "is_us": draft.region == Region.US,
        "end_date": None,
        "conditions": [
            {
                "indicator": indicator,
                "close": {
                    "direction": draft.close_direction.value,
                    "ut": UnitTime.H1.value,
                    "spread": numbers.spread or UNUSED_SPREAD,
                },
                "element": None,
            }
        ],
        "trigger": {
            "ut": UnitTime.H1.value,
            "signal": WorkflowSignal.BREAKOUT.value,
            "location": draft.location.value,
            "order_direction": draft.direction.value.lower(),
            "quantity": numbers.quantity,
        },
        "created_at": timestamp,
        "updated_at": timestamp,
        "asset_check_pending": True,
    }
