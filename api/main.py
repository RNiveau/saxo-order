from contextlib import asynccontextmanager

import aioboto3
from botocore.config import Config
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse

from api.dependencies import build_saxo_client, get_configuration
from api.middleware import ForeignOriginMiddleware
from api.routers import (
    alert_digest,
    alerting,
    asset_details,
    backtest,
    fund,
    homepage,
    indexes,
    indicator,
    order,
    positions,
    report,
    search,
    trade_republic,
    tradingview,
    watchlist,
    workflow,
)
from client.aws_client import DynamoDBClient, DynamoDBOperationError
from utils.logger import Logger

logger = Logger.get_logger("api_main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage application lifecycle with async DynamoDB resource."""
    logger.info("Starting saxo-order API...")

    session = aioboto3.Session()
    config = Config(
        max_pool_connections=10,
        connect_timeout=10,
        read_timeout=10,
        tcp_keepalive=True,
        retries={"mode": "standard", "total_max_attempts": 3},
    )

    app.state.saxo_client = build_saxo_client(get_configuration())
    app.state.report_service = None
    try:
        async with session.resource(
            "dynamodb", region_name="eu-west-1", config=config
        ) as dynamodb:
            app.state.dynamodb = dynamodb
            yield
    finally:
        app.state.report_service = None
        await app.state.saxo_client.aclose()
        app.state.saxo_client = None

    stats = DynamoDBClient.get_stats()
    logger.info(
        f"DynamoDB stats on shutdown: "
        f"total_requests={stats['total_requests']}, "
        f"avg_latency={stats['avg_latency_ms']}ms"
    )
    logger.info("Shutting down saxo-order API...")


app = FastAPI(
    title="Saxo Order API",
    description="Backend API for Saxo Order management system",
    version="0.1.0",
    lifespan=lifespan,
)

ALLOWED_HOSTS = ["localhost", "127.0.0.1"]
ALLOWED_ORIGINS = [
    "http://localhost:3000",
    "http://localhost:5173",
    "http://127.0.0.1:3000",
    "http://127.0.0.1:5173",
    # The interactive documentation, served by the API itself
    "http://localhost:8000",
    "http://127.0.0.1:8000",
]

# The last middleware added is the first to see the request
app.add_middleware(ForeignOriginMiddleware, allowed_origins=ALLOWED_ORIGINS)
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)


@app.exception_handler(DynamoDBOperationError)
async def dynamodb_error_handler(
    request: Request, exc: DynamoDBOperationError
):
    """Return HTTP 503 for DynamoDB failures without exposing internals."""
    logger.error(f"DynamoDB error on {request.url.path}: {exc}")
    return JSONResponse(
        status_code=503,
        content={
            "detail": (
                "Service temporarily unavailable. Please try again later."
            )
        },
    )


# Include routers
app.include_router(alert_digest.router)
app.include_router(alerting.router)
app.include_router(asset_details.router)
app.include_router(backtest.router)
app.include_router(fund.router)
app.include_router(homepage.router)
app.include_router(indexes.router)
app.include_router(indicator.router)
app.include_router(order.router)
app.include_router(positions.router)
app.include_router(report.router)
app.include_router(search.router)
app.include_router(trade_republic.router)
app.include_router(tradingview.router)
app.include_router(watchlist.router)
app.include_router(workflow.router)


@app.get("/")
async def root():
    """Root endpoint for health check."""
    return {"message": "Saxo Order API is running", "version": "0.1.0"}


@app.get("/health")
async def health_check():
    """Health check endpoint."""
    return {"status": "healthy"}
