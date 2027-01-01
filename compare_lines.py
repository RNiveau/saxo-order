"""Compare the old and the new value of every inclined workflow, on real data.

Read-only: it only reads the `workflows` table and Saxo's daily candles.
Run it from the repository, on the branch of the fix:

    poetry run python compare_lines.py [config file, config.yml by default]
"""

import asyncio
import datetime
import os
import sys

sys.path.insert(0, os.getcwd())

from client.saxo_client import SaxoClient  # noqa: E402
from model.workflow import IndicatorType, Point  # noqa: E402
from saxo_order.async_utils import create_dynamodb_client  # noqa: E402
from services.indicator_service import (  # noqa: E402
    apply_linear_function,
    inclined_line_value,
)
from utils.configuration import Configuration  # noqa: E402

UTC = datetime.UTC


async def old_count(client, asset, start, end):
    """number_of_day_between_dates and is_day_open, as they were."""
    count = 0
    while start < end:
        start += datetime.timedelta(days=1)
        if start.weekday() >= 5:
            continue
        data = await client.get_historical_data(
            asset["Identifier"],
            asset["AssetType"],
            1440,
            1,
            start.replace(hour=23, minute=59, second=0, microsecond=0),
        )
        if data and data[0]["Time"].day == start.day:
            count += 1
    return count


async def old_value(client, code, x1, x2, now):
    asset = await client.get_asset(code)
    x1_to_x2 = await old_count(client, asset, x1.x, x2.x)
    x1_to_now = await old_count(client, asset, x1.x, now)
    return apply_linear_function(0, x1.y, x1_to_x2, x2.y, x1_to_now)


async def measure(client, compute):
    client.historical_data_cache.clear()
    requests = 0
    send = client._send

    async def counted_send(*args, **kwargs):
        nonlocal requests
        requests += 1
        return await send(*args, **kwargs)

    client._send = counted_send
    try:
        value = f"{await compute():.5f}"
    except Exception as e:
        value = f"{type(e).__name__}: {e}"
    finally:
        client._send = send
    return value, requests


async def main() -> None:
    config = sys.argv[1] if len(sys.argv) > 1 else "config.yml"
    now = datetime.datetime.now(UTC)
    async with create_dynamodb_client() as dynamodb:
        workflows = await dynamodb.get_all_workflows()
    lines = [
        (workflow, workflow["conditions"][0]["indicator"])
        for workflow in workflows
        if workflow["conditions"][0]["indicator"]["name"]
        == IndicatorType.INCLINED
    ]
    print(f"{len(lines)} inclined workflows, now = {now:%Y-%m-%d %H:%M} UTC")

    async with SaxoClient(Configuration(config)) as client:
        for workflow, indicator in lines:
            x1, x2 = (
                Point(
                    datetime.datetime.strptime(
                        indicator[key]["x"], "%Y-%m-%d"
                    ).replace(tzinfo=UTC),
                    float(indicator[key]["y"]),
                )
                for key in ("x1", "x2")
            )
            code = workflow["index"]
            print(
                f"\n{workflow['name']} ({code}, "
                f"{'enabled' if workflow['enable'] else 'disabled'}) "
                f"{x1.x:%Y-%m-%d} {x1.y} -> {x2.x:%Y-%m-%d} {x2.y}"
            )
            try:
                asset = await client.get_asset(code)
                latest = await client.get_historical_data(
                    asset["Identifier"], asset["AssetType"], 1440, 1, now
                )
                print(f"  latest daily candle: {latest[0]['Time']} UTC")
            except Exception as e:
                print(f"  skipped: {type(e).__name__}: {e}")
                continue
            new, new_requests = await measure(
                client, lambda: inclined_line_value(client, code, x1, x2, now)
            )
            old, old_requests = await measure(
                client, lambda: old_value(client, code, x1, x2, now)
            )
            print(f"  old: {old} ({old_requests} requests)")
            print(f"  new: {new} ({new_requests} requests)")
            print(f"  {'SAME' if old == new else '*** DIFFERENT ***'}")


if __name__ == "__main__":
    asyncio.run(main())
