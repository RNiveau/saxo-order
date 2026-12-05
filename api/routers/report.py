import asyncio
from typing import Any, List, Union

from fastapi import APIRouter, Depends, HTTPException, Query

from api.dependencies import (
    get_binance_report_service,
    get_ouinex_report_service,
    get_report_service,
)
from api.models.report import (
    CreateGSheetOrderRequest,
    ReportListResponse,
    ReportOrderResponse,
    ReportSummaryResponse,
    UpdateGSheetOrderRequest,
)
from api.services.binance_report_service import BinanceReportService
from api.services.ouinex_report_service import OuinexReportService
from api.services.report_service import LongTermSheetError, ReportService
from model import Signal, Strategy
from utils.exception import OuinexException, SaxoException
from utils.logger import Logger

router = APIRouter(prefix="/api/report", tags=["report"])
logger = Logger.get_logger("report_router")

AnyReportService = Union[
    BinanceReportService, OuinexReportService, ReportService
]


async def _get_orders_report(
    report_service: AnyReportService, account_id: str, from_date: str
) -> List:
    if isinstance(report_service, ReportService):
        return await report_service.get_orders_report(account_id, from_date)
    return await asyncio.to_thread(
        report_service.get_orders_report, account_id, from_date
    )


async def _create_gsheet_order(
    report_service: AnyReportService, **kwargs: Any
) -> None:
    if isinstance(report_service, ReportService):
        await report_service.create_gsheet_order(**kwargs)
        return
    await asyncio.to_thread(report_service.create_gsheet_order, **kwargs)


async def _update_gsheet_order(
    report_service: AnyReportService, **kwargs: Any
) -> None:
    if isinstance(report_service, ReportService):
        await report_service.update_gsheet_order(**kwargs)
        return
    await asyncio.to_thread(report_service.update_gsheet_order, **kwargs)


@router.get("/config")
async def get_report_config():
    """Get report configuration including strategies and signals."""
    return {
        "strategies": [{"value": s.name, "label": s.value} for s in Strategy],
        "signals": [{"value": s.name, "label": s.value} for s in Signal],
    }


@router.get("/orders", response_model=ReportListResponse)
async def get_report_orders(
    account_id: str = Query(..., description="Account ID (Saxo or Binance)"),
    from_date: str = Query(..., description="Start date (YYYY-MM-DD format)"),
    saxo_report_service: ReportService = Depends(get_report_service),
    binance_report_service: BinanceReportService = Depends(
        get_binance_report_service
    ),
    ouinex_report_service: OuinexReportService = Depends(
        get_ouinex_report_service
    ),
):
    """
    Get trading report orders for a specific account from a given date.

    Supports both Saxo and Binance accounts. Binance accounts use the
    "binance_" prefix in account_id.

    Returns a list of executed orders with currency conversion and
    summary data.
    """
    try:
        report_service: AnyReportService
        if account_id.startswith("binance_"):
            report_service = binance_report_service
        elif account_id.startswith("ouinex_"):
            report_service = ouinex_report_service
        else:
            report_service = saxo_report_service

        orders = await _get_orders_report(
            report_service, account_id, from_date
        )

        # Convert orders to response format
        order_responses = []
        for order in orders:
            price_eur, total_eur, _, _ = report_service.convert_order_to_eur(
                order
            )
            order_responses.append(
                ReportOrderResponse.from_report_order(
                    order, price_eur=price_eur, total_eur=total_eur
                )
            )

        return ReportListResponse(
            orders=order_responses,
            total_count=len(order_responses),
            from_date=from_date,
        )

    except ValueError as e:
        logger.error(f"Invalid request: {e}")
        raise HTTPException(status_code=400, detail=str(e))
    except (SaxoException, OuinexException) as e:
        logger.error(f"Provider error getting report: {e}")
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        import traceback

        logger.error(f"Unexpected error getting report: {e}")
        logger.error(f"Traceback: {traceback.format_exc()}")
        raise HTTPException(status_code=500, detail="Internal server error")


@router.get("/summary", response_model=ReportSummaryResponse)
async def get_report_summary(
    account_id: str = Query(..., description="Account ID (Saxo or Binance)"),
    from_date: str = Query(..., description="Start date (YYYY-MM-DD format)"),
    saxo_report_service: ReportService = Depends(get_report_service),
    binance_report_service: BinanceReportService = Depends(
        get_binance_report_service
    ),
    ouinex_report_service: OuinexReportService = Depends(
        get_ouinex_report_service
    ),
):
    """
    Get summary statistics for trading report.

    Supports both Saxo and Binance accounts.

    Returns aggregated data like total orders, volume, fees, etc.
    """
    try:
        report_service: AnyReportService
        if account_id.startswith("binance_"):
            report_service = binance_report_service
        elif account_id.startswith("ouinex_"):
            report_service = ouinex_report_service
        else:
            report_service = saxo_report_service

        orders = await _get_orders_report(
            report_service, account_id, from_date
        )

        summary = report_service.calculate_summary(orders)
        return ReportSummaryResponse(**summary)

    except ValueError as e:
        logger.error(f"Invalid request: {e}")
        raise HTTPException(status_code=400, detail=str(e))
    except (SaxoException, OuinexException) as e:
        logger.error(f"Provider error getting summary: {e}")
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Unexpected error getting summary: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")


@router.post("/gsheet/create")
async def create_gsheet_order(
    request: CreateGSheetOrderRequest,
    saxo_report_service: ReportService = Depends(get_report_service),
    binance_report_service: BinanceReportService = Depends(
        get_binance_report_service
    ),
    ouinex_report_service: OuinexReportService = Depends(
        get_ouinex_report_service
    ),
):
    """
    Create a new order entry in Google Sheets.

    Supports both Saxo and Binance accounts.

    This opens a new position with stop loss, target, and strategy tracking.
    """
    try:
        report_service: AnyReportService
        if request.account_id.startswith("binance_"):
            report_service = binance_report_service
        elif request.account_id.startswith("ouinex_"):
            report_service = ouinex_report_service
        else:
            report_service = saxo_report_service

        long_term_kwargs: dict = {}
        if request.long_term:
            if not isinstance(report_service, ReportService):
                raise ValueError(
                    "Long-term investment is only available for Saxo accounts"
                )
            long_term_kwargs = {
                "long_term": True,
                "long_term_comment": request.long_term_comment,
            }

        # Get orders using the same from_date as the frontend used
        orders = await _get_orders_report(
            report_service, request.account_id, request.from_date
        )

        if request.order_index >= len(orders):
            raise HTTPException(status_code=400, detail="Invalid order index")

        order = orders[request.order_index]

        await _create_gsheet_order(
            report_service,
            account_id=request.account_id,
            order=order,
            stop=request.stop,
            objective=request.objective,
            strategy=request.strategy,
            signal=request.signal,
            comment=request.comment,
            **long_term_kwargs,
        )

        return {
            "status": "success",
            "message": "Order created in Google Sheets",
        }

    except LongTermSheetError as e:
        logger.error(f"Long-term row not written: {e}")
        return {"status": "warning", "message": str(e)}
    except ValueError as e:
        logger.error(f"Invalid request: {e}")
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Error creating order in Google Sheets: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/gsheet/update")
async def update_gsheet_order(
    request: UpdateGSheetOrderRequest,
    saxo_report_service: ReportService = Depends(get_report_service),
    binance_report_service: BinanceReportService = Depends(
        get_binance_report_service
    ),
    ouinex_report_service: OuinexReportService = Depends(
        get_ouinex_report_service
    ),
):
    """
    Update an existing order entry in Google Sheets.

    Supports both Saxo and Binance accounts.

    This can either update an open position or close it.
    """
    try:
        report_service: AnyReportService
        if request.account_id.startswith("binance_"):
            report_service = binance_report_service
        elif request.account_id.startswith("ouinex_"):
            report_service = ouinex_report_service
        else:
            report_service = saxo_report_service

        # Get orders using the same from_date as the frontend used
        orders = await _get_orders_report(
            report_service, request.account_id, request.from_date
        )

        if request.order_index >= len(orders):
            raise HTTPException(status_code=400, detail="Invalid order index")

        order = orders[request.order_index]

        # Update in Google Sheets
        await _update_gsheet_order(
            report_service,
            account_id=request.account_id,
            order=order,
            line_number=request.line_number,
            close=request.close,
            stopped=request.stopped,
            be_stopped=request.be_stopped,
            stop=request.stop,
            objective=request.objective,
            strategy=request.strategy,
            signal=request.signal,
            comment=request.comment,
        )

        return {
            "status": "success",
            "message": "Order updated in Google Sheets",
        }

    except ValueError as e:
        logger.error(f"Invalid request: {e}")
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Error updating order in Google Sheets: {e}")
        raise HTTPException(status_code=500, detail=str(e))
