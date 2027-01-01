import datetime
import logging
from unittest.mock import AsyncMock, call

import httpx
import pytest

from client.saxo_client import SaxoClient
from client.telegram_client import TelegramClient
from engines.workflow_engine import MA200_CANDLES, WorkflowEngine
from model import (
    Candle,
    Close,
    Condition,
    Direction,
    Indicator,
    IndicatorType,
    Trigger,
    UnitTime,
    Workflow,
    WorkflowDirection,
    WorkflowElement,
    WorkflowLocation,
    WorkflowSignal,
)
from model.enum import AssetType
from services.candles_service import CandlesService
from services.notification_service import NotificationService
from services.workflow_trigger_service import PARIS
from utils.exception import SaxoException, TelegramException


@pytest.fixture
def slack_client(mocker):
    return mocker.Mock()


@pytest.fixture
def dynamodb_client():
    client = AsyncMock()
    client.get_workflow_orders.return_value = []
    client.get_tradingview_link.return_value = None
    return client


@pytest.fixture
def saxo_client(mocker):
    client = mocker.Mock(spec=SaxoClient)
    client.get_asset.return_value = {
        "AssetType": AssetType.STOCK,
        "Identifier": 1,
    }
    client.get_asset_detail.return_value = {"TickSize": 0.05}
    return client


@pytest.fixture
def candles_service(mocker):
    """The engine asks for candles three times per run; the first call
    returns nothing so only the later two carry a candle."""
    service = mocker.Mock(spec=CandlesService)
    candle = Candle(close=10.6, lower=9, higher=10.5, open=8.5, ut=UnitTime.H1)
    service.build_candles.side_effect = [[], [candle], [candle]]
    return service


@pytest.fixture
def telegram_client(mocker):
    return mocker.Mock(spec=TelegramClient)


@pytest.fixture
def make_engine(slack_client, candles_service, saxo_client, dynamodb_client):
    def _make(workflows, telegram_client=None):
        return WorkflowEngine(
            workflows,
            NotificationService(slack_client, telegram_client, "42"),
            candles_service,
            saxo_client,
            dynamodb_client,
        )

    return _make


class TestWorkflowEngine:

    async def test_run_not_running_workflow(
        self, caplog, slack_client, make_engine
    ):
        with caplog.at_level(logging.INFO):
            workflows = [
                Workflow(
                    name="Test",
                    index="CAC40.I",
                    cfd="FRA40.I",
                    end_date=datetime.datetime.strptime(
                        "2022/01/01", "%Y/%m/%d"
                    ).date(),
                    enable=True,
                    conditions=list(),
                    trigger=None,
                )
            ]
            workflow_engine = make_engine(workflows)
            await workflow_engine.run()
            assert slack_client.chat_postMessage.call_count == 0
            assert (
                "Workflow Test will not run" == caplog.records[0].getMessage()
            )
            caplog.clear()
            workflows[0].name = "Test 2"
            workflows[0].enable = False
            workflows[0].end_date = datetime.datetime.now().date()
            await workflow_engine.run()
            assert (
                "Workflow Test 2 will not run"
                == caplog.records[0].getMessage()
            )
            assert slack_client.chat_postMessage.call_count == 0

    @pytest.mark.parametrize(
        "workflow, ma, slack_call, slack_message",
        [
            (
                Workflow(
                    name="Test",
                    index="CAC40.I",
                    cfd="FRA40.I",
                    end_date=datetime.datetime.now().date(),
                    enable=True,
                    dry_run=False,
                    conditions=[
                        Condition(
                            indicator=Indicator(
                                IndicatorType.MA50, UnitTime.H4
                            ),
                            close=Close(
                                direction=WorkflowDirection.BELOW,
                                ut=UnitTime.H1,
                                spread=1.5,
                            ),
                            element=WorkflowElement.CLOSE,
                        )
                    ],
                    trigger=Trigger(
                        ut=UnitTime.H1,
                        signal=WorkflowSignal.BREAKOUT,
                        location=WorkflowLocation.LOWER,
                        order_direction=Direction.SELL,
                        quantity=9,
                    ),
                ),
                12,
                1,
                "Workflow `Test` will trigger an order Sell"
                " for 9 FRA40.I at 8.95: last price 10.6",
            ),
            (
                Workflow(
                    name="Test",
                    index="CAC40.I",
                    cfd="FRA40.I",
                    end_date=datetime.datetime.now().date(),
                    enable=True,
                    dry_run=False,
                    conditions=[
                        Condition(
                            indicator=Indicator(
                                IndicatorType.MA50, UnitTime.H4
                            ),
                            close=Close(
                                direction=WorkflowDirection.ABOVE,
                                ut=UnitTime.H1,
                                spread=2,
                            ),
                            element=WorkflowElement.CLOSE,
                        )
                    ],
                    trigger=Trigger(
                        ut=UnitTime.H1,
                        signal=WorkflowSignal.BREAKOUT,
                        location=WorkflowLocation.HIGHER,
                        order_direction=Direction.BUY,
                        quantity=1,
                    ),
                ),
                10.5,
                1,
                "Workflow `Test` will trigger an order Buy for"
                " 1 FRA40.I at 10.55: last price 10.6",
            ),
        ],
    )
    async def test_run_ma_50_workflow(
        self,
        workflow: Workflow,
        ma: float,
        slack_call: int,
        slack_message: str,
        slack_client,
        candles_service,
        make_engine,
        mocker,
    ):
        workflows = [workflow]
        mocker.patch("engines.workflows.mobile_average", return_value=ma)

        workflow_engine = make_engine(workflows)
        await workflow_engine.run()
        assert candles_service.build_candles.call_count == 3
        assert slack_client.chat_postMessage.call_count == slack_call
        if slack_call > 0:
            assert slack_client.chat_postMessage.call_args_list[0] == call(
                channel="#workflows-stock", text=slack_message
            )

    async def test_run_ma_200_workflow_below(
        self, slack_client, candles_service, make_engine, mocker
    ):
        workflow = Workflow(
            name="Test",
            index="CAC40.I",
            cfd="FRA40.I",
            end_date=datetime.datetime.now().date(),
            enable=True,
            dry_run=False,
            conditions=[
                Condition(
                    indicator=Indicator(IndicatorType.MA200, UnitTime.D),
                    close=Close(
                        direction=WorkflowDirection.BELOW,
                        ut=UnitTime.H1,
                        spread=1.5,
                    ),
                    element=WorkflowElement.CLOSE,
                )
            ],
            trigger=Trigger(
                ut=UnitTime.H1,
                signal=WorkflowSignal.BREAKOUT,
                location=WorkflowLocation.LOWER,
                order_direction=Direction.SELL,
                quantity=9,
            ),
        )
        average = mocker.patch(
            "engines.workflows.mobile_average", return_value=12
        )

        workflow_engine = make_engine([workflow])
        await workflow_engine.run()

        assert (
            candles_service.build_candles.call_args_list[0].kwargs["count"]
            == 205
        )
        assert average.call_args.args[1] == 200
        assert slack_client.chat_postMessage.call_count == 1

    async def test_ma_200_weekly_workflow_requests_enough_weeks(
        self, slack_client, candles_service, make_engine, mocker
    ):
        workflow = Workflow(
            name="Test",
            index="CAC40.I",
            cfd="FRA40.I",
            end_date=datetime.datetime.now().date(),
            enable=True,
            dry_run=False,
            conditions=[
                Condition(
                    indicator=Indicator(IndicatorType.MA200, UnitTime.W),
                    close=Close(
                        direction=WorkflowDirection.BELOW,
                        ut=UnitTime.H1,
                        spread=1.5,
                    ),
                    element=WorkflowElement.CLOSE,
                )
            ],
            trigger=Trigger(
                ut=UnitTime.H1,
                signal=WorkflowSignal.BREAKOUT,
                location=WorkflowLocation.LOWER,
                order_direction=Direction.SELL,
                quantity=9,
            ),
        )
        candles_service.build_weekly_candles = AsyncMock(return_value=[])
        mocker.patch("engines.workflows.mobile_average", return_value=12)

        await make_engine([workflow]).run()

        assert (
            candles_service.build_weekly_candles.call_args.kwargs["nbr_weeks"]
            == MA200_CANDLES
        )

    async def test_ma_200_workflow_with_short_history_is_skipped(
        self, slack_client, candles_service, make_engine, mocker
    ):
        workflow = Workflow(
            name="Test",
            index="CAC40.I",
            cfd="FRA40.I",
            end_date=datetime.datetime.now().date(),
            enable=True,
            dry_run=False,
            conditions=[
                Condition(
                    indicator=Indicator(IndicatorType.MA200, UnitTime.D),
                    close=Close(
                        direction=WorkflowDirection.BELOW,
                        ut=UnitTime.H1,
                        spread=1.5,
                    ),
                    element=WorkflowElement.CLOSE,
                )
            ],
            trigger=Trigger(
                ut=UnitTime.H1,
                signal=WorkflowSignal.BREAKOUT,
                location=WorkflowLocation.LOWER,
                order_direction=Direction.SELL,
                quantity=9,
            ),
        )
        short_history = [
            Candle(close=10.0, lower=9, higher=11, open=10, ut=UnitTime.D)
        ] * 50
        candles_service.build_candles.side_effect = [short_history]

        workflow_engine = make_engine([workflow])
        warning = mocker.patch.object(workflow_engine.logger, "warning")

        await workflow_engine.run()

        warning.assert_called_once()
        assert "Skipping workflow Test" in warning.call_args.args[0]
        assert slack_client.chat_postMessage.call_count == 0

    async def test_run_ma_7_workflow_below(
        self, slack_client, candles_service, make_engine, mocker
    ):
        workflow = Workflow(
            name="Test",
            index="CAC40.I",
            cfd="FRA40.I",
            end_date=datetime.datetime.now().date(),
            enable=True,
            dry_run=False,
            conditions=[
                Condition(
                    indicator=Indicator(IndicatorType.MA7, UnitTime.H4),
                    close=Close(
                        direction=WorkflowDirection.BELOW,
                        ut=UnitTime.H1,
                        spread=1.5,
                    ),
                    element=WorkflowElement.CLOSE,
                )
            ],
            trigger=Trigger(
                ut=UnitTime.H1,
                signal=WorkflowSignal.BREAKOUT,
                location=WorkflowLocation.LOWER,
                order_direction=Direction.SELL,
                quantity=9,
            ),
        )
        mocker.patch("engines.workflows.mobile_average", return_value=12)

        workflow_engine = make_engine([workflow])
        await workflow_engine.run()
        assert candles_service.build_candles.call_count == 3
        assert slack_client.chat_postMessage.call_count == 1
        assert slack_client.chat_postMessage.call_args_list[0] == call(
            channel="#workflows-stock",
            text="Workflow `Test` will trigger an order Sell"
            " for 9 FRA40.I at 8.95: last price 10.6",
        )

    async def test_run_ma_7_workflow_above(
        self, slack_client, candles_service, make_engine, mocker
    ):
        workflow = Workflow(
            name="Test",
            index="CAC40.I",
            cfd="FRA40.I",
            end_date=datetime.datetime.now().date(),
            enable=True,
            dry_run=False,
            conditions=[
                Condition(
                    indicator=Indicator(IndicatorType.MA7, UnitTime.H4),
                    close=Close(
                        direction=WorkflowDirection.ABOVE,
                        ut=UnitTime.H1,
                        spread=2,
                    ),
                    element=WorkflowElement.CLOSE,
                )
            ],
            trigger=Trigger(
                ut=UnitTime.H1,
                signal=WorkflowSignal.BREAKOUT,
                location=WorkflowLocation.HIGHER,
                order_direction=Direction.BUY,
                quantity=1,
            ),
        )
        mocker.patch("engines.workflows.mobile_average", return_value=10.5)

        workflow_engine = make_engine([workflow])
        await workflow_engine.run()
        assert candles_service.build_candles.call_count == 3
        assert slack_client.chat_postMessage.call_count == 1
        assert slack_client.chat_postMessage.call_args_list[0] == call(
            channel="#workflows-stock",
            text="Workflow `Test` will trigger an order Buy for"
            " 1 FRA40.I at 10.55: last price 10.6",
        )


NOON = datetime.datetime(2026, 12, 30, 12, tzinfo=PARIS)


def _workflow(
    name="Test",
    id="wf-1",
    dry_run=False,
    index="ITP:xpar",
    cfd="FRA40.I",
):
    return Workflow(
        name=name,
        index=index,
        cfd=cfd,
        enable=True,
        dry_run=dry_run,
        id=id,
        conditions=[
            Condition(
                indicator=Indicator(IndicatorType.MA50, UnitTime.H4),
                close=Close(
                    direction=WorkflowDirection.BELOW,
                    ut=UnitTime.H1,
                    spread=1.5,
                ),
                element=WorkflowElement.CLOSE,
            )
        ],
        trigger=Trigger(
            ut=UnitTime.H1,
            signal=WorkflowSignal.BREAKOUT,
            location=WorkflowLocation.LOWER,
            order_direction=Direction.SELL,
            quantity=9,
        ),
    )


class TriggeringMarket:

    @pytest.fixture(autouse=True)
    def triggering_market(self, mocker, candles_service):
        candle = Candle(
            close=10.6, lower=9, higher=10.5, open=8.5, ut=UnitTime.H1
        )
        candles_service.build_candles.side_effect = None
        candles_service.build_candles.return_value = [candle]
        mocker.patch("engines.workflows.mobile_average", return_value=12)
        mocker.patch(
            "services.notification_service._now_paris", return_value=NOON
        )


class TestTriggerHandling(TriggeringMarket):

    @staticmethod
    def _silences(telegram_client):
        return [
            c.kwargs["silent"]
            for c in telegram_client.send_message.call_args_list
        ]

    async def test_trigger_is_recorded_with_its_dry_run_flag(
        self, make_engine, telegram_client, dynamodb_client, slack_client
    ):
        dynamodb_client.get_tradingview_link.side_effect = {
            "ITP": "https://tv/itp"
        }.get

        await make_engine([_workflow(dry_run=True)], telegram_client).run()

        recorded = dynamodb_client.record_workflow_order.call_args.kwargs
        assert recorded["dry_run"] is True
        text = telegram_client.send_message.call_args.args[1]
        assert "dry run" in text
        assert "https://tv/itp" in text
        slack_client.chat_postMessage.assert_not_called()

    async def test_trigger_is_recorded_before_it_is_notified(
        self, make_engine, telegram_client, dynamodb_client
    ):
        steps = []
        dynamodb_client.get_workflow_orders.side_effect = (
            lambda _: steps.append("read") or []
        )
        dynamodb_client.record_workflow_order.side_effect = (
            lambda **_: steps.append("record")
        )
        telegram_client.send_message.side_effect = (
            lambda *_, **__: steps.append("notify")
        )

        await make_engine([_workflow()], telegram_client).run()

        assert steps == ["read", "record", "notify"]

    async def test_trigger_is_recorded_when_nobody_can_be_notified(
        self, make_engine, telegram_client, dynamodb_client, slack_client
    ):
        telegram_client.send_message.side_effect = TelegramException("401")
        slack_client.chat_postMessage.side_effect = RuntimeError("down")

        await make_engine(
            [_workflow(id="a"), _workflow(id="b")], telegram_client
        ).run()

        assert dynamodb_client.record_workflow_order.call_count == 2

    @pytest.mark.parametrize("unrecordable", ["error", "id", "direction"])
    async def test_unrecordable_trigger_is_still_notified_with_sound(
        self, make_engine, telegram_client, dynamodb_client, unrecordable
    ):
        workflow = _workflow()
        if unrecordable == "error":
            dynamodb_client.record_workflow_order.side_effect = RuntimeError()
        elif unrecordable == "id":
            workflow.id = None
        else:
            workflow.trigger.order_direction = None

        await make_engine([workflow], telegram_client).run()

        assert self._silences(telegram_client) == [False]

    async def test_repeat_is_silent(
        self, make_engine, telegram_client, dynamodb_client
    ):
        dynamodb_client.get_workflow_orders.return_value = [
            {"placed_at": int(NOON.replace(hour=8).timestamp())}
        ]

        await make_engine([_workflow()], telegram_client).run()

        assert self._silences(telegram_client) == [True]

    async def test_unreadable_history_and_link_leave_the_sound(
        self, make_engine, telegram_client, dynamodb_client
    ):
        dynamodb_client.get_workflow_orders.side_effect = RuntimeError()
        dynamodb_client.get_tradingview_link.side_effect = RuntimeError()

        await make_engine([_workflow()], telegram_client).run()

        assert self._silences(telegram_client) == [False]

    @pytest.mark.parametrize(
        "asset_type, detail, direction, expected",
        [
            (
                AssetType.STOCK,
                {"TickSize": 0.01},
                WorkflowDirection.BELOW,
                25.79,
            ),
            (
                AssetType.STOCK,
                {"TickSize": 0.01},
                WorkflowDirection.ABOVE,
                26.11,
            ),
            (
                AssetType.STOCK,
                {
                    "TickSizeScheme": {
                        "DefaultTickSize": 0.1,
                        "Elements": [
                            {"HighPrice": 20, "TickSize": 0.005},
                            {"HighPrice": 50, "TickSize": 0.02},
                        ],
                    }
                },
                WorkflowDirection.BELOW,
                25.78,
            ),
            (AssetType.STOCK, {}, WorkflowDirection.BELOW, 25.8),
            (
                AssetType.STOCK,
                SaxoException("expired"),
                WorkflowDirection.ABOVE,
                26.1,
            ),
            (
                AssetType.CFDINDEX,
                {"TickSize": 0.01},
                WorkflowDirection.BELOW,
                24.8,
            ),
            (
                AssetType.CFDINDEX,
                {"TickSize": 0.01},
                WorkflowDirection.ABOVE,
                27.1,
            ),
        ],
    )
    async def test_order_price_is_just_beyond_the_trigger_candle(
        self,
        make_engine,
        saxo_client,
        candles_service,
        dynamodb_client,
        asset_type,
        detail,
        direction,
        expected,
    ):
        saxo_client.get_asset.return_value = {
            "AssetType": asset_type,
            "Identifier": 1,
        }
        saxo_client.get_asset_detail.side_effect = [detail]
        candle = Candle(
            lower=25.8, higher=26.1, open=26, close=26, ut=UnitTime.H1
        )
        candles_service.build_candles.side_effect = [[], [candle], [candle]]
        workflow = _workflow()
        workflow.conditions = [
            Condition(
                Indicator(IndicatorType.ZONE, UnitTime.H1, 25.6, 28.1),
                Close(direction, UnitTime.H1, 1),
            )
        ]
        if direction == WorkflowDirection.ABOVE:
            workflow.trigger.location = WorkflowLocation.HIGHER
            workflow.trigger.order_direction = Direction.BUY

        await make_engine([workflow]).run()

        recorded = dynamodb_client.record_workflow_order.call_args.kwargs
        assert recorded["order_price"] == expected

    async def test_unknown_asset_does_not_stop_the_others(
        self, make_engine, saxo_client, slack_client, dynamodb_client
    ):
        unknown = SaxoException("Stock FRA40.I doesn't exist")
        known = saxo_client.get_asset.return_value
        saxo_client.get_asset.side_effect = [unknown, unknown, known, known]

        await make_engine([_workflow(id="a"), _workflow(id="b")]).run()

        assert [
            c.kwargs["channel"]
            for c in slack_client.chat_postMessage.call_args_list
        ] == ["#workflows", "#workflows-stock"]
        assert dynamodb_client.record_workflow_order.call_count == 2

    async def test_unexpected_error_is_raised_after_the_other_workflows(
        self, make_engine, candles_service, telegram_client
    ):
        candles = candles_service.build_candles.return_value
        candles_service.build_candles.side_effect = [
            candles,
            IndexError("bad payload"),
            candles,
            candles,
            candles,
        ]

        with pytest.raises(
            SaxoException, match="Broken: IndexError: bad payload"
        ):
            await make_engine(
                [_workflow(name="Broken", id="a"), _workflow(id="b")],
                telegram_client,
            ).run()

        assert telegram_client.send_message.call_count == 1

    async def test_every_failing_workflow_is_named(
        self, make_engine, candles_service
    ):
        candles_service.build_candles.side_effect = KeyError("close")

        with pytest.raises(SaxoException) as error:
            await make_engine(
                [_workflow(name="A", id="a"), _workflow(name="B", id="b")]
            ).run()

        assert "A: KeyError" in str(error.value)
        assert "B: KeyError" in str(error.value)

    async def test_unreachable_saxo_stops_the_run_but_keeps_earlier_triggers(
        self, make_engine, candles_service, telegram_client, dynamodb_client
    ):
        candles = candles_service.build_candles.return_value
        calls = []

        async def build_candles(*args, **kwargs):
            calls.append(args)
            if telegram_client.send_message.called:
                raise httpx.ReadTimeout("timed out")
            return candles

        candles_service.build_candles.side_effect = build_candles

        with pytest.raises(SaxoException, match="Saxo is unreachable") as e:
            await make_engine(
                [
                    _workflow(name="First", id="a"),
                    _workflow(name="Second", id="b"),
                    _workflow(name="Third", id="c"),
                ],
                telegram_client,
            ).run()

        assert telegram_client.send_message.call_count == 1
        assert dynamodb_client.record_workflow_order.call_count == 1
        assert "Second: ReadTimeout" in str(e.value)
        assert "Third" not in str(e.value)


class TestOnlyOpenMarkets(TriggeringMarket):

    @pytest.fixture
    def now(self, mocker, candles_service):
        def _set(moment, quoted_at=None):
            mocker.patch(
                "engines.workflow_engine.get_date_utc0",
                return_value=moment.astimezone(datetime.UTC),
            )
            quoted_at = quoted_at or moment
            candles_service.get_latest_candle.return_value = Candle(
                close=10.6,
                lower=9,
                higher=10.5,
                open=8.5,
                ut=UnitTime.D,
                date=quoted_at.astimezone(datetime.UTC).replace(tzinfo=None),
            )

        return _set

    async def test_closed_market_is_neither_recorded_nor_notified(
        self, make_engine, telegram_client, dynamodb_client, now
    ):
        now(NOON.replace(hour=18, minute=31))

        await make_engine([_workflow()], telegram_client).run(
            only_open_markets=True
        )

        telegram_client.send_message.assert_not_called()
        dynamodb_client.record_workflow_order.assert_not_called()

    async def test_each_workflow_follows_its_own_market(
        self, make_engine, telegram_client, now
    ):
        now(NOON.replace(hour=20))

        await make_engine(
            [
                _workflow(name="Paris", id="a", cfd="ITP:xpar"),
                _workflow(name="Nasdaq", id="b", cfd="GOOG:xnas"),
            ],
            telegram_client,
        ).run(only_open_markets=True)

        sent = telegram_client.send_message.call_args_list
        assert len(sent) == 1
        assert "Nasdaq" in sent[0].args[1]

    async def test_open_market_triggers(
        self, make_engine, telegram_client, dynamodb_client, now
    ):
        now(NOON)

        await make_engine([_workflow()], telegram_client).run(
            only_open_markets=True
        )

        assert telegram_client.send_message.call_count == 1
        assert dynamodb_client.record_workflow_order.call_count == 1

    async def test_holiday_is_neither_recorded_nor_notified(
        self, make_engine, telegram_client, dynamodb_client, now
    ):
        now(
            datetime.datetime(2027, 1, 1, 12, tzinfo=PARIS),
            quoted_at=datetime.datetime(2026, 12, 31, 14, tzinfo=PARIS),
        )

        await make_engine([_workflow()], telegram_client).run(
            only_open_markets=True
        )

        telegram_client.send_message.assert_not_called()
        dynamodb_client.record_workflow_order.assert_not_called()

    @pytest.mark.parametrize("minute, notified", [(1, 1), (31, 0)])
    async def test_half_day_stops_an_hour_after_the_last_quote(
        self, make_engine, telegram_client, now, minute, notified
    ):
        now(
            datetime.datetime(2026, 12, 31, 15, minute, tzinfo=PARIS),
            quoted_at=datetime.datetime(2026, 12, 31, 14, 5, tzinfo=PARIS),
        )

        await make_engine([_workflow()], telegram_client).run(
            only_open_markets=True
        )

        assert telegram_client.send_message.call_count == notified

    async def test_unreadable_quote_keeps_the_trigger(
        self, make_engine, telegram_client, candles_service, now
    ):
        now(NOON)
        candles_service.get_latest_candle.side_effect = SaxoException("down")

        await make_engine([_workflow()], telegram_client).run(
            only_open_markets=True
        )

        assert telegram_client.send_message.call_count == 1

    async def test_manual_run_ignores_the_market_hours(
        self, make_engine, telegram_client, now
    ):
        now(NOON.replace(hour=23))

        await make_engine([_workflow()], telegram_client).run()

        assert telegram_client.send_message.call_count == 1
