import datetime
import logging
from decimal import Decimal
from typing import List, Optional
from zoneinfo import ZoneInfo

import httpx

from client.aws_client import DynamoDBClient
from client.saxo_client import SaxoClient
from engines.workflows import (
    AbstractWorkflow,
    BBWorkflow,
    ComboWorkflow,
    InclinedWorkflow,
    MA7Workflow,
    MA50Workflow,
    MA200Workflow,
    PolariteWorkflow,
    ZoneWorkflow,
)
from model import (
    Candle,
    Direction,
    EUMarket,
    Indicator,
    IndicatorType,
    MarketName,
    Order,
    OrderType,
    UnitTime,
    USMarket,
    Workflow,
    WorkflowDirection,
    WorkflowElement,
    WorkflowLocation,
    WorkflowSignal,
)
from model.enum import AssetType, market_name_from_symbol
from services.break_even_service import tick_size_for
from services.candles_service import CandlesService
from services.notification_service import NotificationService
from utils.exception import SaxoException
from utils.helper import (
    as_utc,
    get_date_utc0,
    has_fresh_candles,
)
from utils.logger import Logger

MA_CANDLES_BUFFER = 5
MA7_CANDLES = MA7Workflow.period + MA_CANDLES_BUFFER
MA50_CANDLES = MA50Workflow.period + MA_CANDLES_BUFFER
MA200_CANDLES = MA200Workflow.period + MA_CANDLES_BUFFER


# Runs are 30 minutes apart and Saxo may delay quotes by 15 minutes: a price
# older than this was already seen by an earlier run.
MAX_QUOTE_AGE = datetime.timedelta(hours=1)

DEFAULT_BREAKOUT_MARGIN = 1.0


class WorkflowEngine:

    def __init__(
        self,
        workflows: List[Workflow],
        notification_service: NotificationService,
        candles_service: CandlesService,
        saxo_client: SaxoClient,
        dynamodb_client: DynamoDBClient,
    ) -> None:
        self.logger = Logger.get_logger("workflow_engine", logging.DEBUG)
        self.workflows = workflows
        self.notification_service = notification_service
        self.candles_service = candles_service
        self.saxo_client = saxo_client
        self.dynamodb_client = dynamodb_client

    async def run(self, only_open_markets: bool = False) -> None:
        """Evaluate every workflow and notify its trigger straight away.

        With only_open_markets, a workflow whose market is closed is skipped:
        it would fire again on the last candle of the previous session.

        Unexpected errors are raised together once the other workflows are
        handled, so that the caller reports them. When Saxo is unreachable
        the run stops: each call takes minutes to fail, and Lambda would kill
        the run before anything is reported.
        """
        started_at = get_date_utc0()
        failures: List[str] = []
        first_error: Optional[Exception] = None
        for workflow in self.workflows:
            if not workflow.enable or (
                workflow.end_date is not None
                and workflow.end_date < get_date_utc0().date()
            ):
                self.logger.info(f"Workflow {workflow.name} will not run")
                continue
            if only_open_markets and not has_fresh_candles(
                self._get_market(workflow), started_at
            ):
                self.logger.info(f"Market closed, skip {workflow.name}")
                continue
            self.logger.info(f"Run workflow {workflow.name}")
            try:
                result = await self._evaluate(workflow)
                if result is None:
                    continue
                close_candle, order = result
                if only_open_markets and await self._is_stale(
                    workflow, close_candle, started_at
                ):
                    self.logger.info(f"Stale trigger, skip {workflow.name}")
                    continue
                await self._handle_trigger(workflow, close_candle, order)
            except SaxoException as e:
                self.logger.warning(f"Skipping workflow {workflow.name}: {e}")
            except Exception as e:
                self.logger.error(
                    f"Workflow {workflow.name} failed unexpectedly: {e}",
                    exc_info=e,
                )
                failures.append(f"{workflow.name}: {type(e).__name__}: {e}")
                first_error = first_error or e
                if isinstance(e, httpx.TransportError):
                    failures.append(
                        "Saxo is unreachable, the next workflows did not run"
                    )
                    break

        if first_error is not None:
            raise SaxoException("\n".join(failures)) from first_error

    async def _evaluate(
        self, workflow: Workflow
    ) -> Optional[tuple[Candle, Order]]:
        condition = workflow.conditions[0]
        try:
            candles = await self._get_candles_from_indicator_ut(
                workflow, condition.indicator
            )
        except SaxoException as e:
            self.logger.error(f"Can't get candles for {workflow.name} {e}")
            return None
        if len(candles) > 0:
            self.logger.debug(
                f"first candle for this indicator is {candles[0]}"
            )
        workflow_map = {
            IndicatorType.MA7: MA7Workflow,
            IndicatorType.MA50: MA50Workflow,
            IndicatorType.MA200: MA200Workflow,
            IndicatorType.COMBO: ComboWorkflow,
            IndicatorType.BBB: BBWorkflow,
            IndicatorType.BBH: BBWorkflow,
            IndicatorType.POL: PolariteWorkflow,
            IndicatorType.ZONE: ZoneWorkflow,
        }
        indicator_name = condition.indicator.name
        workflow_instance: AbstractWorkflow
        if indicator_name == IndicatorType.INCLINED:
            workflow_instance = InclinedWorkflow(
                self.saxo_client, workflow.index
            )
        else:
            workflow_class = workflow_map.get(indicator_name)
            if workflow_class is None:
                self.logger.error(f"indicator {indicator_name} is not handle")
                return None
            workflow_instance = workflow_class()
        return await self._run_workflow(workflow, candles, workflow_instance)

    async def _handle_trigger(
        self,
        workflow: Workflow,
        close_candle: Candle,
        order: Order,
    ) -> None:
        self.logger.debug(
            f"Workflow {workflow.name} triggered: {order.direction} "
            f"{order.quantity} {order.code} at {order.price}, last price "
            f"{close_candle.close}"
        )
        asset_type = await self._get_asset_type(order.code)
        previous_triggers = await self._get_previous_triggers(workflow)
        await self._record_trigger(workflow, close_candle, order, asset_type)
        self.notification_service.notify_workflow(
            workflow=workflow,
            order=order,
            last_price=close_candle.close,
            asset_type=asset_type,
            tradingview_url=await self._get_tradingview_url(workflow),
            previous_triggers=previous_triggers,
        )

    async def _is_stale(
        self, workflow: Workflow, close_candle: Candle, now: datetime.datetime
    ) -> bool:
        """Whether the trigger comes from a market that no longer moves.

        An H1 candle of an earlier day means that today's first one does not
        exist yet. No recent quote means a holiday or a half day. When the
        last quote cannot be read, the trigger is kept: a needless message is
        better than a missed one.
        """
        if close_candle.ut == UnitTime.H1 and close_candle.date is not None:
            timezone = ZoneInfo(self._get_market(workflow).timezone)
            candle_day = as_utc(close_candle.date).astimezone(timezone).date()
            if candle_day != now.astimezone(timezone).date():
                return True
        try:
            quote = await self.candles_service.get_latest_candle(workflow.cfd)
        except Exception as e:
            self.logger.error(
                f"Can't get the last quote of {workflow.cfd}: {e}"
            )
            return False
        return (
            quote.date is not None and now - as_utc(quote.date) > MAX_QUOTE_AGE
        )

    async def _get_asset_type(self, code: str) -> Optional[str]:
        try:
            asset = await self.saxo_client.get_asset(code)
            return asset.get("AssetType") or None
        except Exception as e:
            self.logger.error(f"Can't get the asset type of {code}: {e}")
            return None

    async def _get_previous_triggers(self, workflow: Workflow) -> List[int]:
        if workflow.id is None:
            return []
        try:
            orders = await self.dynamodb_client.get_workflow_orders(
                workflow.id
            )
            return [int(order["placed_at"]) for order in orders]
        except Exception as e:
            self.logger.error(
                f"Can't read the previous triggers of {workflow.name}: {e}"
            )
            return []

    async def _record_trigger(
        self,
        workflow: Workflow,
        close_candle: Candle,
        order: Order,
        asset_type: Optional[str],
    ) -> None:
        if order.direction is None or order.type is None:
            self.logger.error(
                f"Order for {workflow.name} missing direction or type"
            )
            return
        if workflow.id is None:
            self.logger.error(f"Workflow {workflow.name} missing id")
            return
        try:
            await self.dynamodb_client.record_workflow_order(
                workflow_id=workflow.id,
                workflow_name=workflow.name,
                order_code=order.code,
                order_price=float(order.price),
                order_quantity=float(order.quantity),
                order_direction=order.direction.name,
                order_type=order.type.name,
                asset_type=asset_type,
                trigger_close=(
                    float(close_candle.close) if close_candle.close else None
                ),
                execution_context="workflow_engine",
                dry_run=workflow.dry_run,
            )
        except Exception as e:
            self.logger.error(
                f"Failed to track order for {workflow.name}: {e}"
            )
            return
        self.logger.info(f"Recorded order for workflow {workflow.name}")

    async def _get_tradingview_url(self, workflow: Workflow) -> Optional[str]:
        try:
            return await self.dynamodb_client.get_tradingview_link(
                workflow.index.split(":", 1)[0]
            )
        except Exception as e:
            self.logger.warning(
                f"Can't get the TradingView link of {workflow.index}: {e}"
            )
            return None

    def _get_market(self, workflow: Workflow):
        if workflow.is_us:
            return USMarket()
        if market_name_from_symbol(workflow.cfd) is MarketName.US:
            return USMarket()
        return EUMarket()

    async def _get_candles_from_indicator_ut(
        self, workflow: Workflow, indicator: Indicator
    ) -> List[Candle]:
        market = self._get_market(workflow)

        if indicator.ut == UnitTime.W:
            match indicator.name:
                case IndicatorType.MA7:
                    nbr_weeks = MA7_CANDLES
                case IndicatorType.MA50:
                    nbr_weeks = MA50_CANDLES
                case IndicatorType.MA200:
                    nbr_weeks = MA200_CANDLES
                case IndicatorType.COMBO:
                    nbr_weeks = 750
                case IndicatorType.BBH | IndicatorType.BBB:
                    nbr_weeks = 21
                case (
                    IndicatorType.POL
                    | IndicatorType.ZONE
                    | IndicatorType.INCLINED
                ):
                    nbr_weeks = 1
                case _:
                    self.logger.error(
                        f"indicator {indicator.name} isn't managed"
                    )
                    return []

            self.logger.debug(
                f"get candles for {indicator.name} {indicator.ut}, "
                f"we need {nbr_weeks} weekly candles"
            )

            return await self.candles_service.build_weekly_candles(
                code=workflow.index,
                market=market,
                nbr_weeks=nbr_weeks,
                date=get_date_utc0(),
            )

        match indicator.name:
            case IndicatorType.MA7:
                count = MA7_CANDLES
            case IndicatorType.MA50:
                count = MA50_CANDLES
            case IndicatorType.MA200:
                count = MA200_CANDLES
            case IndicatorType.COMBO:
                count = 750
            case IndicatorType.BBH | IndicatorType.BBB:
                count = 21
            case (
                IndicatorType.POL | IndicatorType.ZONE | IndicatorType.INCLINED
            ):
                count = 1
            case _:
                self.logger.error(f"indicator {indicator.name} isn't managed")
                return []
        self.logger.debug(
            f"get candles for {indicator.name} {indicator.ut}, "
            f"we need {count} candles"
        )
        return await self.candles_service.build_candles(
            code=workflow.index,
            ut=indicator.ut,
            market=market,
            count=count,
            date=get_date_utc0(),
        )

    def _get_price_from_element(
        self, candle: Candle, element: Optional[WorkflowElement]
    ) -> Optional[float]:
        match element:
            case WorkflowElement.CLOSE:
                return candle.close
            case WorkflowElement.HIGH:
                return candle.higher
            case WorkflowElement.LOW:
                return candle.lower
            case None:
                return None
            case _:
                raise SaxoException(f"We don't handle {element} price")

    async def _run_workflow(
        self, workflow: Workflow, candles: List[Candle], run: AbstractWorkflow
    ) -> Optional[tuple[Candle, Order]]:
        await run.init_workflow(workflow.conditions[0].indicator, candles)
        market = self._get_market(workflow)

        close_candles = await self.candles_service.build_candles(
            code=workflow.cfd,
            ut=workflow.conditions[0].close.ut,
            market=market,
            count=1,
            date=get_date_utc0(),
        )
        if not close_candles:
            self.logger.error(
                f"can't retrive close candle for {workflow.cfd} "
                f"{workflow.name}"
            )
            raise SaxoException("Can't retrive candle")
        close_candle = close_candles[0]

        element = self._get_price_from_element(
            close_candle, workflow.conditions[0].element
        )
        price = 0.0
        trigger = workflow.trigger
        trigger_candle = await self._get_trigger_candle(workflow)
        if workflow.conditions[0].close.direction == WorkflowDirection.BELOW:
            if run.below_condition(
                close_candle, workflow.conditions[0].close.spread, element
            ):
                if (
                    trigger.location == WorkflowLocation.LOWER
                    and trigger.signal == WorkflowSignal.BREAKOUT
                ):
                    price = await self._get_order_price(
                        workflow.cfd,
                        trigger_candle.lower,
                        WorkflowDirection.BELOW,
                    )
                    order_type = (
                        OrderType.OPEN_STOP
                        if trigger.order_direction == Direction.SELL
                        else OrderType.LIMIT
                    )
                    return close_candle, Order(
                        code=workflow.cfd,
                        price=price,
                        quantity=trigger.quantity,
                        direction=trigger.order_direction,
                        type=order_type,
                    )
                self.logger.warning(
                    f"we don't manage order {trigger.location}, "
                    f"signal: {trigger.signal}"
                )
        elif workflow.conditions[0].close.direction == WorkflowDirection.ABOVE:
            if run.above_condition(
                close_candle, workflow.conditions[0].close.spread, element
            ):
                if (
                    trigger.location == WorkflowLocation.HIGHER
                    and trigger.signal == WorkflowSignal.BREAKOUT
                ):
                    price = await self._get_order_price(
                        workflow.cfd,
                        trigger_candle.higher,
                        WorkflowDirection.ABOVE,
                    )
                    order_type = (
                        OrderType.OPEN_STOP
                        if trigger.order_direction == Direction.BUY
                        else OrderType.LIMIT
                    )
                    return close_candle, Order(
                        code=workflow.cfd,
                        price=price,
                        quantity=trigger.quantity,
                        direction=trigger.order_direction,
                        type=order_type,
                    )
                self.logger.warning(
                    f"we don't manage order {trigger.location}, "
                    f"signal: {trigger.signal}"
                )
        return None

    async def _get_order_price(
        self, code: str, extreme: float, direction: WorkflowDirection
    ) -> float:
        """The price just beyond the high or the low of the trigger candle."""
        margin = Decimal(str(await self._get_breakout_margin(code, extreme)))
        if direction == WorkflowDirection.BELOW:
            margin = -margin
        return float(Decimal(str(extreme)) + margin)

    async def _get_breakout_margin(self, code: str, price: float) -> float:
        """One tick for a stock, where a point can be several percents.

        Without tick the alert must still be sent: the order price is then
        the high or the low itself.
        """
        try:
            asset = await self.saxo_client.get_asset(code)
            if asset["AssetType"] != AssetType.STOCK:
                return DEFAULT_BREAKOUT_MARGIN
            detail = await self.saxo_client.get_asset_detail(
                asset["Identifier"], asset["AssetType"]
            )
            return tick_size_for(detail, price)
        except Exception as e:
            self.logger.error(
                f"Can't get the tick of {code}: {type(e).__name__}: {e}"
            )
            return 0.0

    async def _get_trigger_candle(self, workflow: Workflow) -> Candle:
        # we use the cdf here to run the workflow even in index off hours
        # TODO manage the cfd spread for some index
        self.logger.debug(
            f"get trigger candle for {workflow.cfd} {workflow.trigger.ut}"
        )
        market = self._get_market(workflow)
        trigger_candles = await self.candles_service.build_candles(
            code=workflow.cfd,
            ut=workflow.trigger.ut,
            market=market,
            count=1,
            date=get_date_utc0(),
        )
        if not trigger_candles:
            self.logger.error(
                f"can't retrive trigger candle for {workflow.cfd}"
            )
            raise SaxoException("Can't retrive candle")
        return trigger_candles[0]
