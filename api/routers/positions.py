from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException

from api.dependencies import get_break_even_service
from api.models.positions import (
    DerivativePositionResponse,
    DerivativePositionsResponse,
)
from model import PositionRow
from services.break_even_service import BreakEvenService
from utils.exception import DerivativesAccountNotConfigured, SaxoException
from utils.logger import Logger

router = APIRouter(prefix="/api/positions", tags=["positions"])
logger = Logger.get_logger("positions_router")


def _to_response(row: PositionRow) -> DerivativePositionResponse:
    position = row.position
    return DerivativePositionResponse(
        net_position_id=position.net_position_id,
        symbol=position.symbol,
        description=position.description,
        exchange=position.exchange,
        asset_type=position.asset_type,
        direction=position.direction,
        amount=position.amount,
        average_open_price=position.average_open_price,
        current_price=position.current_price,
        pnl_points=position.pnl_points,
        pnl_account_currency=position.pnl_account_currency,
        decimals=position.decimals,
        stop_prices=[stop.price for stop in position.stops],
        break_even_price=row.break_even_price,
        status=row.status,
        status_reason=row.status_reason,
        creates_standalone_stop=row.creates_standalone_stop,
    )


@router.get("/derivatives", response_model=DerivativePositionsResponse)
async def get_derivative_positions(
    service: BreakEvenService = Depends(get_break_even_service),
):
    try:
        account_id, account, currency, rows = await service.list_positions()
    except DerivativesAccountNotConfigured as e:
        raise HTTPException(status_code=503, detail=str(e))
    except SaxoException as e:
        logger.error(f"Saxo error listing derivative positions: {e}")
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.exception(f"Unexpected error listing derivative positions: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")

    return DerivativePositionsResponse(
        account_id=account_id,
        account_name=account.name,
        currency=currency,
        break_even_offset_points=service.break_even_offset_points,
        total_pnl=sum(row.position.pnl_account_currency for row in rows),
        positions=[_to_response(row) for row in rows],
        updated_at=datetime.now(timezone.utc),
    )
