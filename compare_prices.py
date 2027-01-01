"""Compare the old and the new order price on the last real H1 candle.

Read-only: it only reads Saxo's candles and asset details. Run it from the
repository, on the branch of the fix:

    poetry run python compare_prices.py prod_config.yml [codes...]
"""

import asyncio
import os
import sys
from unittest.mock import Mock

sys.path.insert(0, os.getcwd())

from client.saxo_client import SaxoClient  # noqa: E402
from engines.workflow_engine import WorkflowEngine  # noqa: E402
from model import EUMarket, UnitTime, USMarket, WorkflowDirection  # noqa: E402
from model.enum import MarketName, market_name_from_symbol  # noqa: E402
from services.candles_service import CandlesService  # noqa: E402
from utils.configuration import Configuration  # noqa: E402
from utils.helper import get_date_utc0  # noqa: E402

DEFAULT_CODES = ["OVH:xpar", "ENGI:xpar", "GER40.I"]


async def main() -> None:
    codes = sys.argv[2:] or DEFAULT_CODES
    async with SaxoClient(Configuration(sys.argv[1])) as client:
        candles_service = CandlesService(client)
        engine = WorkflowEngine([], Mock(), candles_service, client, Mock())
        for code in codes:
            try:
                is_us = market_name_from_symbol(code) is MarketName.US
                (candle, *_) = await candles_service.build_candles(
                    code=code,
                    ut=UnitTime.H1,
                    market=USMarket() if is_us else EUMarket(),
                    count=1,
                    date=get_date_utc0(),
                )
                asset = await client.get_asset(code)
                low, high = candle.lower, candle.higher
                sell = await engine._get_order_price(
                    code, low, WorkflowDirection.BELOW
                )
                buy = await engine._get_order_price(
                    code, high, WorkflowDirection.ABOVE
                )
            except Exception as e:
                print(f"\n{code}: {type(e).__name__}: {e}")
                continue
            print(f"\n{code} ({asset['AssetType']}), H1 candle {candle.date}")
            print(f"  sell: low {low}, old {low - 1:.10g}, new {sell}")
            print(f"  buy: high {high}, old {high + 1:.10g}, new {buy}")


if __name__ == "__main__":
    asyncio.run(main())
