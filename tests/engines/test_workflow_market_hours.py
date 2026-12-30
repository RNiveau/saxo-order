"""Scheduled runs against the real candle builders, on 30-minute bars."""

import datetime
from typing import Dict, List
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest

from client.saxo_client import SaxoClient
from client.telegram_client import TelegramClient
from engines.workflow_engine import WorkflowEngine
from model import (
    Close,
    Condition,
    Direction,
    Indicator,
    IndicatorType,
    Trigger,
    UnitTime,
    Workflow,
    WorkflowDirection,
    WorkflowLocation,
    WorkflowSignal,
)
from model.enum import AssetType
from services.candles_service import CandlesService
from services.notification_service import NotificationService

PARIS = ZoneInfo("Europe/Paris")
NEW_YORK = ZoneInfo("America/New_York")
HALF_HOUR = datetime.timedelta(minutes=30)
QUIET, SIGNAL = 50.0, 100.0


def _bars(
    days: List[datetime.date],
    timezone: ZoneInfo,
    first: datetime.time,
    last: datetime.time,
    signal: datetime.datetime,
) -> List[Dict]:
    """Every bar is quiet, except the one starting at ``signal``."""
    bars = []
    for day in days:
        start = datetime.datetime.combine(day, first, timezone)
        while start <= datetime.datetime.combine(day, last, timezone):
            price = SIGNAL if start == signal else QUIET
            bars.append(
                {
                    "Time": start.astimezone(datetime.UTC).replace(
                        tzinfo=None
                    ),
                    "Open": price,
                    "High": price,
                    "Low": price,
                    "Close": price,
                }
            )
            start += HALF_HOUR
    return bars


class FakeClock:
    now: datetime.datetime


async def _notified_at(
    mocker,
    bars: List[Dict],
    cfd: str,
    runs: List[datetime.datetime],
    close_ut: UnitTime = UnitTime.H1,
) -> List[datetime.datetime]:
    clock = FakeClock()

    async def get_historical_data(horizon, count, date, **_):
        until = min(date, clock.now).replace(tzinfo=None)
        visible = [bar for bar in reversed(bars) if bar["Time"] <= until]
        if horizon == 1:
            end = visible[0]["Time"] + HALF_HOUR
            return [{**visible[0], "Time": min(end, until)}]
        return visible[:count]

    saxo_client = mocker.Mock(spec=SaxoClient)
    saxo_client.get_asset = AsyncMock(
        return_value={"Identifier": 1, "AssetType": AssetType.STOCK}
    )
    saxo_client.get_historical_data = get_historical_data
    telegram_client = mocker.Mock(spec=TelegramClient)
    dynamodb_client = AsyncMock()
    dynamodb_client.get_workflow_orders.return_value = []
    dynamodb_client.get_tradingview_link.return_value = None
    workflow = Workflow(
        name="Zone",
        index=cfd,
        cfd=cfd,
        enable=True,
        id="wf-1",
        conditions=[
            Condition(
                indicator=Indicator(
                    IndicatorType.ZONE, UnitTime.H1, value=90, zone_value=110
                ),
                close=Close(
                    direction=WorkflowDirection.BELOW,
                    ut=close_ut,
                    spread=0,
                ),
            )
        ],
        trigger=Trigger(
            ut=UnitTime.H1,
            signal=WorkflowSignal.BREAKOUT,
            location=WorkflowLocation.LOWER,
            order_direction=Direction.BUY,
            quantity=1,
        ),
    )
    mocker.patch(
        "engines.workflow_engine.get_date_utc0", side_effect=lambda: clock.now
    )
    engine = WorkflowEngine(
        [workflow],
        NotificationService(mocker.Mock(), telegram_client, "42"),
        CandlesService(saxo_client),
        saxo_client,
        dynamodb_client,
    )
    notified = []
    for run in runs:
        clock.now = run.astimezone(datetime.UTC)
        telegram_client.send_message.reset_mock()
        await engine.run(only_open_markets=True)
        if telegram_client.send_message.called:
            notified.append(run)
    return notified


def _runs(
    start: datetime.datetime, end: datetime.datetime
) -> List[datetime.datetime]:
    runs = []
    while start <= end:
        runs.append(start)
        start += HALF_HOUR
    return runs


def _paris(day: int, hour: int, minute: int) -> datetime.datetime:
    return datetime.datetime(2026, 12, day, hour, minute, tzinfo=PARIS)


DAYS = [datetime.date(2026, 12, day) for day in (28, 29, 30)]
TWO_DAYS_OF_RUNS = _runs(_paris(29, 15, 1), _paris(30, 23, 31))


@pytest.mark.parametrize("cfd, last_bar", [("ITP:xpar", 17), ("FRA40.I", 21)])
async def test_paris_closing_candle_fires_only_on_its_own_evening(
    mocker, cfd: str, last_bar: int
) -> None:
    bars = _bars(
        DAYS,
        PARIS,
        datetime.time(9),
        datetime.time(last_bar, 30),
        signal=_paris(29, 17, 30),
    )

    assert await _notified_at(mocker, bars, cfd, TWO_DAYS_OF_RUNS) == [
        _paris(29, 17, 31),
        _paris(29, 18, 1),
    ]


async def test_first_candle_of_the_day_fires_from_the_first_run(
    mocker,
) -> None:
    bars = _bars(
        DAYS,
        PARIS,
        datetime.time(9),
        datetime.time(17, 30),
        signal=_paris(30, 9, 30),
    )

    assert await _notified_at(mocker, bars, "ITP:xpar", TWO_DAYS_OF_RUNS) == [
        _paris(30, 9, 31),
        _paris(30, 10, 1),
    ]


async def test_us_closing_candle_does_not_fire_after_the_session(
    mocker,
) -> None:
    bars = _bars(
        DAYS,
        NEW_YORK,
        datetime.time(9, 30),
        datetime.time(15, 30),
        signal=_paris(29, 21, 0),
    )

    notified = await _notified_at(mocker, bars, "GOOG:xnas", TWO_DAYS_OF_RUNS)

    assert notified[0] == _paris(29, 21, 1)
    assert notified[-1] == _paris(29, 22, 31)


async def test_missing_second_bar_does_not_replay_the_day_before(
    mocker,
) -> None:
    bars = [
        bar
        for bar in _bars(
            DAYS,
            PARIS,
            datetime.time(9),
            datetime.time(17, 30),
            signal=_paris(29, 17, 30),
        )
        if bar["Time"] != datetime.datetime(2026, 12, 30, 8, 30)
    ]

    assert (
        await _notified_at(
            mocker, bars, "ITP:xpar", [_paris(30, 9, 31), _paris(30, 10, 1)]
        )
        == []
    )


async def test_delayed_opening_still_fires(mocker) -> None:
    bars = [
        bar
        for bar in _bars(
            DAYS,
            PARIS,
            datetime.time(9),
            datetime.time(17, 30),
            signal=_paris(30, 9, 30),
        )
        if bar["Time"] != datetime.datetime(2026, 12, 30, 8, 0)
    ]

    assert await _notified_at(mocker, bars, "ITP:xpar", TWO_DAYS_OF_RUNS) == [
        _paris(30, 9, 31),
        _paris(30, 10, 1),
    ]


async def test_daily_candle_of_the_day_before_fires_the_next_day(
    mocker,
) -> None:
    bars = _bars(
        DAYS,
        PARIS,
        datetime.time(9),
        datetime.time(17, 30),
        signal=_paris(29, 17, 30),
    )

    notified = await _notified_at(
        mocker, bars, "ITP:xpar", TWO_DAYS_OF_RUNS, close_ut=UnitTime.D
    )

    assert notified[:3] == [
        _paris(29, 17, 31),
        _paris(29, 18, 1),
        _paris(30, 9, 31),
    ]
