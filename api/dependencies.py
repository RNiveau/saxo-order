import os
from functools import lru_cache
from typing import Optional, Union

from fastapi import Depends, HTTPException, Request

from api.services.asset_details_service import AssetDetailsService
from api.services.backtest import BacktestService
from api.services.binance_report_service import BinanceReportService
from api.services.ouinex_report_service import OuinexReportService
from api.services.report_service import ReportService
from api.services.trade_republic_service import TradeRepublicService
from client.aws_client import AwsClient, DynamoDBClient
from client.binance_client import BinanceClient
from client.gsheet_client import GSheetClient
from client.mock_saxo_client import MockSaxoClient
from client.ouinex_client import OuinexClient
from client.saxo_client import SaxoClient
from services.break_even_service import BreakEvenService
from services.candles_service import CandlesService
from services.workflow_service import WorkflowService
from utils.configuration import Configuration
from utils.logger import Logger

logger = Logger.get_logger("api_dependencies")


@lru_cache()
def get_configuration() -> Configuration:
    """Get cached configuration instance."""
    config_file = os.getenv("CONFIG_FILE", "config.yml")
    logger.info(f"Loading configuration from: {config_file}")
    return Configuration(config_file)


def build_saxo_client(
    config: Configuration,
) -> Union[SaxoClient, MockSaxoClient]:
    """Create the process-wide Saxo client, owned by the app lifespan."""
    if not config.access_token:
        logger.warning(
            "No access token found, using MockSaxoClient for local development"
        )
        return MockSaxoClient(config)

    logger.debug("Using SaxoClient with token refresh capability")
    try:
        return SaxoClient(config)
    except Exception as e:
        logger.error(f"Failed to initialize SaxoClient: {e}")
        logger.warning("Falling back to MockSaxoClient")
        return MockSaxoClient(config)


def get_saxo_client(request: Request) -> Union[SaxoClient, MockSaxoClient]:
    saxo_client = getattr(request.app.state, "saxo_client", None)
    if saxo_client is None:
        raise RuntimeError(
            "No Saxo client on app.state: the API lifespan has not run"
        )
    return saxo_client


def get_candles_service(
    saxo_client: SaxoClient = Depends(get_saxo_client),
) -> CandlesService:
    return CandlesService(saxo_client)


def get_break_even_service(
    saxo_client: SaxoClient = Depends(get_saxo_client),
    configuration: Configuration = Depends(get_configuration),
) -> BreakEvenService:
    return BreakEvenService(saxo_client, configuration)


def get_dynamodb_client(request: Request) -> DynamoDBClient:
    if not AwsClient.is_aws_context():
        raise HTTPException(
            status_code=403,
            detail="AWS context not available. "
            "Set AWS_PROFILE environment variable.",
        )
    dynamodb = getattr(request.app.state, "dynamodb", None)
    return DynamoDBClient(dynamodb_resource=dynamodb)


def get_dynamodb_client_optional(request: Request) -> Optional[DynamoDBClient]:
    if AwsClient.is_aws_context():
        dynamodb = getattr(request.app.state, "dynamodb", None)
        return DynamoDBClient(dynamodb_resource=dynamodb)
    return None


def get_dynamodb_client_best_effort(request: Request) -> DynamoDBClient:
    """Always returns a DynamoDBClient, even outside an AWS context -
    unlike get_dynamodb_client, it never raises, and unlike
    get_dynamodb_client_optional, it's never None. Its underlying
    resource may be unset (local/dev without AWS), in which case any
    actual DynamoDB call raises RuntimeError; for a caller that treats
    DynamoDB as a best-effort cache rather than a hard dependency (e.g.
    BacktestService's candle cache), that's expected and caught there."""
    dynamodb = getattr(request.app.state, "dynamodb", None)
    return DynamoDBClient(dynamodb_resource=dynamodb)


@lru_cache()
def get_binance_client() -> BinanceClient:
    config = get_configuration()
    logger.debug("Using authenticated BinanceClient")
    return BinanceClient(
        key=config.binance_keys[0], secret=config.binance_keys[1]
    )


@lru_cache()
def get_ouinex_client() -> OuinexClient:
    config = get_configuration()
    logger.debug("Using authenticated OuinexClient")
    return OuinexClient(
        key=config.ouinex_keys[0],
        secret=config.ouinex_keys[1],
        graphql_url=config.ouinex_graphql_url,
    )


@lru_cache()
def get_gsheet_client() -> GSheetClient:
    config = get_configuration()
    logger.debug("Using GSheetClient for order logging")
    return GSheetClient(
        key_path=config.gsheet_creds_path,
        spreadsheet_id=config.spreadsheet_id,
        trade_republic_sheet_name=config.trade_republic_sheet_name,
    )


def get_report_service(
    request: Request,
    saxo_client: SaxoClient = Depends(get_saxo_client),
) -> ReportService:
    report_service = getattr(request.app.state, "report_service", None)
    if report_service is None:
        report_service = ReportService(saxo_client, get_configuration())
        request.app.state.report_service = report_service
    return report_service


@lru_cache()
def get_binance_report_service() -> BinanceReportService:
    binance_client = get_binance_client()
    config = get_configuration()
    return BinanceReportService(binance_client, config)


@lru_cache()
def get_ouinex_report_service() -> OuinexReportService:
    ouinex_client = get_ouinex_client()
    config = get_configuration()
    return OuinexReportService(ouinex_client, config)


@lru_cache()
def get_trade_republic_service() -> TradeRepublicService:
    gsheet_client = get_gsheet_client()
    return TradeRepublicService(gsheet_client)


def get_backtest_service(
    dynamodb_client: DynamoDBClient = Depends(get_dynamodb_client_best_effort),
    candles_service: CandlesService = Depends(get_candles_service),
) -> BacktestService:
    return BacktestService(candles_service, dynamodb_client)


def get_asset_details_service(
    dynamodb_client: DynamoDBClient = Depends(get_dynamodb_client),
) -> AssetDetailsService:
    return AssetDetailsService(dynamodb_client)


def get_workflow_service(
    dynamodb_client: DynamoDBClient = Depends(get_dynamodb_client),
) -> WorkflowService:
    return WorkflowService(dynamodb_client)
