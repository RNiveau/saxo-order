import asyncio
import datetime
import json
import os
import time
from functools import partial
from typing import Awaitable, Callable, Dict, List, Optional, Tuple, TypeVar

import click
from click.core import Context

from client.anthropic_client import AnthropicClient
from client.aws_client import DynamoDBClient
from client.saxo_client import SaxoClient
from model import (
    Alert,
    AlertDigest,
    AlertType,
    AssetType,
    Candle,
    EUMarket,
    UnitTime,
)
from saxo_order.async_utils import create_dynamodb_client
from saxo_order.commands import catch_exception
from saxo_order.notifications import create_notification_service
from services import candle_source, detection_service, indicator_service
from services.alert_triage_service import (
    TriageAgent,
    current_run_date,
)
from services.indicator_service import COMBO_SETTINGS
from services.notification_formatter import format_brief_message, high_assets
from services.notification_service import NotificationService
from services.workflow_trigger_service import collect_todays_triggers
from utils.configuration import Configuration
from utils.exception import SaxoException
from utils.logger import Logger

logger = Logger.get_logger("alerting")

T = TypeVar("T")


def _log_detector_failure(
    alert_type: AlertType, asset_description: str, e: Exception
) -> None:
    if isinstance(e, (SaxoException, IndexError)):
        logger.warning(
            f"{alert_type.value} skipped for {asset_description}: {e}"
        )
        return
    logger.error(
        f"{alert_type.value} failed unexpectedly for"
        f" {asset_description}: {e}",
        exc_info=e,
    )


def _safe_detect(
    alert_type: AlertType, asset_description: str, detector: Callable[[], T]
) -> Optional[T]:
    """
    Run one detector in isolation, returning None when it cannot run.

    Each detector has its own history requirement - combo needs 235 candles,
    double_inside_bar 3, double_top a non-empty list - and they used to share
    one try/except wrapping the whole chain plus the DynamoDB write. So the
    most demanding detector decided how much history an asset needed before
    *any* of its alerts were persisted, and an error type nobody had listed
    (IndexError on an asset that returned no candle) escaped the handler and
    aborted the entire scan. A detector that cannot run is not an error for
    the others, and never a reason to drop what has already been found.

    Insufficient history is routine and logs at warning; anything else is a
    bug that must stay visible, so it logs at error with a traceback rather
    than being flattened into the same routine-looking line.
    """
    try:
        return detector()
    except Exception as e:
        _log_detector_failure(alert_type, asset_description, e)
        return None


async def _safe_detect_async(
    alert_type: AlertType,
    asset_description: str,
    detector: Callable[[], Awaitable[T]],
) -> Optional[T]:
    """Async counterpart of ``_safe_detect`` for detectors calling Saxo."""
    try:
        return await detector()
    except Exception as e:
        _log_detector_failure(alert_type, asset_description, e)
        return None


def _parse_asset_code(code: str) -> Tuple[str, Optional[str]]:
    """
    Parse asset code to extract asset_code and country_code.

    Args:
        code: Asset code which may contain country code
              (e.g., "SAN:xpar" or "SAN")

    Returns:
        Tuple of (asset_code, country_code).
        country_code is None if not present.

    Examples:
        "SAN:xpar" -> ("SAN", "xpar")
        "SAN" -> ("SAN", None)
    """
    if ":" in code:
        parts = code.split(":", 1)
        return parts[0], parts[1]
    return code, None


async def fetch_french_stocks(saxo_client: SaxoClient) -> List[Dict]:
    """
    Fetch all French stocks from Saxo API using pagination.

    Args:
        saxo_client: Initialized SaxoClient instance

    Returns:
        List of stock dictionaries with format:
        {"name": str, "code": str, "saxo_uic": int}

    Raises:
        SaxoException: If API call fails
    """
    all_instruments = []
    skip = 0
    page_size = 1000

    logger.info("Fetching French stocks from Saxo API...")

    while True:
        response = await saxo_client.list_instruments(
            asset_type="Stock",
            exchange_id="PAR",
            top=page_size,
            skip=skip,
            include_non_tradable=False,
        )

        data = response.get("Data", [])
        if not data:
            break

        all_instruments.extend(data)
        logger.debug(
            f"Fetched page: {len(data)} instruments "
            f"(total: {len(all_instruments)})"
        )

        if len(data) < page_size:
            break

        skip += page_size

    # Transform to stock format
    stocks = []
    for instrument in all_instruments:
        stocks.append(
            {
                "name": instrument.get("Description", ""),
                "code": instrument.get("Symbol", ""),
                "saxo_uic": instrument.get("Identifier"),
            }
        )

    logger.info(f"Fetched {len(stocks)} French stocks from Saxo API")
    return stocks


@click.command()
@click.pass_context
@click.option(
    "--code",
    type=str,
    help="The code of the stock",
)
@click.option(
    "--country-code",
    type=str,
    required=True,
    default="xpar",
    help="The country code of the asset",
)
@catch_exception(handle=SaxoException)
def alerting(ctx: Context, code: str, country_code: str) -> None:
    asyncio.run(_alerting(ctx.obj["config"], code, country_code))


async def _alerting(config: str, code: str, country_code: str) -> None:
    if code is None or code == "":
        await run_alerting(config)
        return
    async with SaxoClient(Configuration(config)) as saxo_client:
        asset = await saxo_client.get_asset(code, country_code)
    await run_alerting(
        config,
        [
            {
                "name": asset["Description"],
                "code": asset["Symbol"],
                "saxo_uic": asset["Identifier"],
            }
        ],
    )


async def run_detection_for_asset(
    asset_code: str,
    country_code: Optional[str],
    exchange: str,
    asset_description: str,
    saxo_uic: Optional[str | int],
    saxo_client: SaxoClient,
    dynamodb_client: DynamoDBClient,
) -> List[Alert]:
    """
    Run all detection algorithms for a single asset and store results.

    Args:
        asset_code: Asset identifier (e.g., "SAN", "ITP")
        country_code: Country code (e.g., "xpar") or None
        exchange: Exchange identifier ("saxo" or "binance")
        asset_description: Human-readable asset name
        saxo_uic: Saxo UIC for the asset (None for non-Saxo assets)
        saxo_client: Saxo API client
        dynamodb_client: DynamoDB client for storage

    Returns:
        List of detected Alert objects
    """
    asset_alerts: List[Alert] = []

    if saxo_uic is None:
        logger.warning(f"No saxo_uic for {asset_code}, skipping detection")
        return asset_alerts

    asset_dict = {
        "name": asset_description,
        "code": asset_code,
        "saxo_uic": saxo_uic,
    }
    try:
        candles = await candle_source.build_daily_series(
            saxo_client, asset_dict["saxo_uic"], EUMarket()
        )
    except Exception as e:
        logger.error(f"{asset_description} can't be scanned: {e}")
        return asset_alerts
    if len(candles) == 0:
        logger.warning(f"No candle for {asset_description}, nothing to scan")
        return asset_alerts

    # Calculate MA50 slope for this asset (used for sorting alerts)
    ma50_slope: Optional[float] = None
    try:
        period = indicator_service.MM50_PERIOD
        if len(candles) >= period + indicator_service.MA_TOUCH_SLOPE_LOOKBACK:
            ma50_slope = indicator_service.ma_slope(candles, period)
    except SaxoException:
        logger.warning(
            f"Could not calculate ma50_slope for {asset_code} - "
            "insufficient candle data"
        )

    def detect(
        alert_type: AlertType, detector: Callable[[], T]
    ) -> Optional[T]:
        return _safe_detect(alert_type, asset_description, detector)

    def candle_alert(alert_type: AlertType, candle: Candle) -> Alert:
        return Alert(
            alert_type=alert_type,
            date=candle.date if candle.date else datetime.datetime.now(),
            data={
                "close": candle.close,
                "open": candle.open,
                "higher": candle.higher,
                "lower": candle.lower,
                "ma50_slope": ma50_slope,
            },
            asset_code=asset_code,
            asset_description=asset_description,
            exchange=exchange,
            country_code=country_code,
        )

    for (
        alert_type,
        length,
        minimal_touch_points,
    ) in detection_service.CONGESTION_SETTINGS:
        congestion_result = detect(
            alert_type,
            partial(
                detection_service.run_congestion_indicator,
                candles,
                length,
                minimal_touch_points,
                asset_description,
            ),
        )
        if congestion_result is not None and len(congestion_result[0]) > 0:
            touch_points = [
                f"{c.date.strftime('%Y-%m-%d') if c.date else 'Unknown'}: "
                + f"{c.higher} {c.lower}"
                for c in congestion_result[0]
            ]
            asset_alerts.append(
                Alert(
                    alert_type=alert_type,
                    date=datetime.datetime.now(),
                    data={
                        "touch_points": touch_points,
                        "candles": [
                            {
                                "date": (
                                    c.date.isoformat() if c.date else None
                                ),
                                "higher": c.higher,
                                "lower": c.lower,
                            }
                            for c in congestion_result[0]
                        ],
                        "ma50_slope": ma50_slope,
                    },
                    asset_code=asset_code,
                    asset_description=asset_description,
                    exchange=exchange,
                    country_code=country_code,
                )
            )

    for alert_type, saxo_detector in (
        (AlertType.DOUBLE_TOP, detection_service.run_double_top),
        (AlertType.DOUBLE_BOTTOM, detection_service.run_double_bottom),
    ):
        if (
            candle := await _safe_detect_async(
                alert_type,
                asset_description,
                partial(
                    saxo_detector,
                    saxo_client,
                    asset_dict["saxo_uic"],
                    candles,
                    AssetType.STOCK,
                    asset_description,
                ),
            )
        ) is not None:
            asset_alerts.append(candle_alert(alert_type, candle))

    for alert_type, candle_detector in (
        (
            AlertType.CONTAINING_CANDLE,
            partial(_run_containing_candle, asset_dict, candles),
        ),
        (
            AlertType.DOUBLE_INSIDE_BAR,
            partial(_run_double_inside_bar, asset_dict, candles),
        ),
    ):
        if (candle := detect(alert_type, candle_detector)) is not None:
            asset_alerts.append(candle_alert(alert_type, candle))

    if (
        combo := detect(
            AlertType.COMBO, partial(indicator_service.combo, candles)
        )
    ) is not None:
        asset_alerts.append(
            Alert(
                alert_type=AlertType.COMBO,
                date=datetime.datetime.now(),
                data={
                    "price": combo.price,
                    "direction": combo.direction.value,
                    "strength": combo.strength.value,
                    "has_been_triggered": combo.has_been_triggered,
                    "details": combo.details,
                    "ma50_slope": ma50_slope,
                },
                asset_code=asset_code,
                asset_description=asset_description,
                exchange=exchange,
                country_code=country_code,
            )
        )

    weekly_candles = await _safe_detect_async(
        AlertType.COMBO_WEEKLY,
        asset_description,
        partial(
            candle_source.build_weekly_series,
            saxo_client,
            asset_dict["saxo_uic"],
            candles,
        ),
    )
    if weekly_candles:
        weekly_combo = detect(
            AlertType.COMBO_WEEKLY,
            partial(
                indicator_service.combo,
                weekly_candles,
                COMBO_SETTINGS[UnitTime.W],
            ),
        )
        weekly_bar = weekly_candles[0].date
        if weekly_combo is not None and weekly_bar is not None:
            asset_alerts.append(
                Alert(
                    alert_type=AlertType.COMBO_WEEKLY,
                    date=datetime.datetime.now(),
                    data={
                        "price": weekly_combo.price,
                        "direction": weekly_combo.direction.value,
                        "strength": weekly_combo.strength.value,
                        "has_been_triggered": (
                            weekly_combo.has_been_triggered
                        ),
                        "details": weekly_combo.details,
                        # The asset's daily slope, as every other alert
                        # carries: the digest keeps the first one it finds
                        # and its threshold is tuned on daily values.
                        "ma50_slope": ma50_slope,
                        "weekly_bar_date": weekly_bar.date().isoformat(),
                        "timeframe": UnitTime.W.value,
                    },
                    asset_code=asset_code,
                    asset_description=asset_description,
                    exchange=exchange,
                    country_code=country_code,
                )
            )

    for touch_type, touch_detector in (
        (AlertType.MM50_TOUCH, indicator_service.mm50_touch),
        (AlertType.MM200_TOUCH, indicator_service.mm200_touch),
    ):
        touch_result = detect(touch_type, partial(touch_detector, candles))
        if touch_result is not None:
            asset_alerts.append(
                Alert(
                    alert_type=touch_type,
                    date=datetime.datetime.now(),
                    data={
                        **touch_result,
                        "ma50_slope": ma50_slope,
                    },
                    asset_code=asset_code,
                    asset_description=asset_description,
                    exchange=exchange,
                    country_code=country_code,
                )
            )

    mm7_break_result = detect(
        AlertType.MM7_BREAK, partial(indicator_service.mm7_break, candles)
    )
    if mm7_break_result is not None:
        asset_alerts.append(
            Alert(
                alert_type=AlertType.MM7_BREAK,
                date=datetime.datetime.now(),
                data={
                    **mm7_break_result,
                    "ma50_slope": ma50_slope,
                },
                asset_code=asset_code,
                asset_description=asset_description,
                exchange=exchange,
                country_code=country_code,
            )
        )

    # Store what was found even if some detector above could not run
    if len(asset_alerts) > 0:
        try:
            await dynamodb_client.store_alerts(
                asset_code,
                country_code,
                asset_alerts,
            )
        except Exception as e:
            logger.error(
                f"Failed to store the alerts of {asset_description}: {e}"
            )

    return asset_alerts


async def run_alerting(
    config: str, assets: Optional[List[Dict]] = None
) -> None:
    """Scan every followed stock, or only the given assets.

    Only the full scan notifies: a manual one prints its brief.
    """
    configuration = Configuration(config)
    notification_service = create_notification_service(configuration)
    full_scan = assets is None
    scan_completed = False

    try:
        async with (
            SaxoClient(configuration) as saxo_client,
            create_dynamodb_client() as dynamodb_client,
        ):
            await _scan(
                configuration,
                saxo_client,
                dynamodb_client,
                notification_service,
                assets,
            )
            scan_completed = True
    except Exception:
        if full_scan and not scan_completed:
            notification_service.notify_no_brief("the scan crashed.")
        raise


async def _scan(
    configuration: Configuration,
    saxo_client: SaxoClient,
    dynamodb_client: DynamoDBClient,
    notification_service: NotificationService,
    assets: Optional[List[Dict]],
) -> None:
    full_scan = assets is None
    if assets is None:
        # Fetch French stocks from API with fallback to JSON
        try:
            start_time = time.time()
            french_stocks = await fetch_french_stocks(saxo_client)
            fetch_duration = time.time() - start_time
            logger.info(f"API fetch completed in {fetch_duration:.2f}s")
        except Exception as e:
            logger.error(f"Failed to fetch French stocks from API: {e}")
            # Fallback to JSON
            try:
                with open("stocks.json") as f:
                    french_stocks = json.load(f)
                logger.info(
                    f"Loaded {len(french_stocks)} stocks from stocks.json "
                    "(fallback)"
                )
                # Notify error channel
                notification_service.report_error(
                    "Alert system failed to fetch French stocks "
                    f"from API. Using fallback to stocks.json. "
                    f"Error: {str(e)}"
                )
            except FileNotFoundError:
                logger.error("stocks.json file not found, cannot proceed")
                raise click.Abort()

        # Load followup stocks (non-French, manual additions)
        try:
            with open("followup-stocks.json") as f:
                followup_stocks = json.load(f)
            logger.debug("Followup stocks file loaded")
        except FileNotFoundError:
            logger.warning(
                "followup-stocks.json not found, using only French stocks"
            )
            followup_stocks = []

        # Combine API stocks + followup stocks
        all_stocks = french_stocks + followup_stocks

        # Deduplicate by code (API takes precedence)
        seen = set()
        unique_stocks = []
        for stock in all_stocks:
            if stock["code"] not in seen:
                unique_stocks.append(stock)
                seen.add(stock["code"])

        logger.info(
            f"Processing {len(unique_stocks)} total stocks "
            f"({len(french_stocks)} French + "
            f"{len(followup_stocks)} followup)"
        )

        assets = unique_stocks

    # Filter out excluded assets
    excluded_asset_ids = await dynamodb_client.get_excluded_assets()
    logger.info(f"Excluded assets: {excluded_asset_ids}")

    original_count = len(assets)

    # Filter assets by constructing full asset_id for exclusion check
    filtered_assets = []
    for asset in assets:
        # Parse asset code to separate asset_code and country_code
        parsed_asset_code, parsed_country_code = _parse_asset_code(
            asset["code"]
        )
        # Prefer explicit country_code from asset dict, fallback to parsed
        final_country_code = asset.get("country_code") or parsed_country_code

        # Construct full asset_id for exclusion check
        asset_id = (
            f"{parsed_asset_code}:{final_country_code}"
            if final_country_code
            else parsed_asset_code
        )

        if asset_id not in excluded_asset_ids:
            filtered_assets.append(asset)

    assets = filtered_assets
    filtered_count = original_count - len(assets)

    logger.info(f"Assets after exclusion filtering: {len(assets)}")
    logger.info(f"Filtered out {filtered_count} excluded assets")

    if len(assets) == 0:
        logger.warning("All assets are excluded. No alerts will be generated.")
        message = "No alerts for today (all assets excluded)."
        if full_scan:
            notification_service.notify_no_alerts(message)
        else:
            print(message)
        return

    all_alerts: List[Alert] = []
    for asset in assets:
        logger.debug(f"scan {asset['name']}")

        # Parse asset code to separate asset_code and country_code
        parsed_asset_code, parsed_country_code = _parse_asset_code(
            asset["code"]
        )
        # Prefer explicit country_code from asset dict, fallback to parsed
        final_country_code = asset.get("country_code") or parsed_country_code

        # Call extracted detection function
        asset_alerts = await run_detection_for_asset(
            asset_code=parsed_asset_code,
            country_code=final_country_code,
            exchange="saxo",
            asset_description=asset["name"],
            saxo_uic=asset.get("saxo_uic"),
            saxo_client=saxo_client,
            dynamodb_client=dynamodb_client,
        )
        all_alerts.extend(asset_alerts)

    digest = await _triage(
        configuration, dynamodb_client, all_alerts, full_scan
    )
    if digest is None:
        if full_scan:
            notification_service.notify_no_brief("the triage failed.")
        else:
            print("No brief: the triage failed.")
        return

    tradingview_links = await _get_tradingview_links(dynamodb_client, digest)
    if full_scan:
        notification_service.notify_brief(digest, tradingview_links)
    else:
        print(format_brief_message(digest, tradingview_links))


async def _triage(
    configuration: Configuration,
    dynamodb_client: DynamoDBClient,
    alerts: List[Alert],
    full_scan: bool,
) -> Optional[AlertDigest]:
    try:
        triage_agent = TriageAgent(
            AnthropicClient(configuration),
            configuration.triage_slope_threshold,
        )
        run_date = current_run_date()
        triggers = await collect_todays_triggers(
            dynamodb_client, run_date, alerts
        )
        digest = triage_agent.synthesize(alerts, triggers, run_date=run_date)
    except Exception as e:
        logger.error(f"Triage step failed: {e}")
        return None

    digest.full_scan = full_scan
    try:
        await dynamodb_client.store_alert_digest(digest)
    except Exception as e:
        logger.error(f"Failed to persist alert digest: {e}")
    logger.info(
        f"Triage digest for {digest.run_date}: {digest.counts} "
        f"(fallback={digest.fallback_used})"
    )
    return digest


async def _get_tradingview_links(
    dynamodb_client: DynamoDBClient, digest: AlertDigest
) -> Dict[str, str]:
    if not high_assets(digest):
        return {}
    try:
        return await dynamodb_client.get_all_tradingview_links()
    except Exception as e:
        logger.warning(f"Failed to fetch the TradingView links: {e}")
        return {}


def _run_double_inside_bar(
    asset: Dict, candles: List[Candle]
) -> Optional[Candle]:
    if indicator_service.double_inside_bar(candles):
        logger.debug(f"{asset['name']}, {candles[0]}")
        return candles[0]
    return None


def _run_containing_candle(
    asset: Dict,
    candles: List[Candle],
) -> Optional[Candle]:
    containing_candle = indicator_service.containing_candle(candles)
    if containing_candle is not None:
        logger.debug(f"{asset['name']}, {containing_candle}")
        return containing_candle
    return None


def _load_assets() -> List[Dict]:
    if os.path.isfile("stocks.json"):
        with open("stocks.json", "r") as f:
            assets = json.load(f)
        logger.debug("Stocks file loaded")
    else:
        logger.error("Fill the stocks.json file first")
        raise click.Abort()
    if os.path.isfile("followup-stocks.json"):
        with open("followup-stocks.json", "r") as f:
            assets += json.load(f)
        logger.debug("Followup stocks file loaded")
    else:
        logger.warning("Fill the followup-stocks.json to include other stocks")
    return assets
