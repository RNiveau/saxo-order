from typing import List, Optional

import pytest

from model import (
    AlertDigest,
    AlertType,
    Conviction,
    Direction,
    Order,
    TriagedAsset,
    Trigger,
    UnitTime,
    Workflow,
    WorkflowLocation,
    WorkflowSignal,
)
from services.notification_formatter import (
    format_brief_message,
    format_workflow_message,
    telegram_length,
    truncate,
)


def _asset(
    code: str,
    conviction: Conviction,
    rank: Optional[int],
    rationale: str = "",
) -> TriagedAsset:
    return TriagedAsset(
        asset_code=code,
        asset_description=f"{code} SA",
        exchange="saxo",
        conviction=conviction,
        rationale=rationale,
        patterns=[AlertType.COMBO, AlertType.MM50_TOUCH],
        rank=rank,
        country_code="xpar",
    )


def _digest(
    assets: List[TriagedAsset], fallback_used: bool = False
) -> AlertDigest:
    counts = {c.value: 0 for c in Conviction}
    for asset in assets:
        counts[asset.conviction.value] += 1
    return AlertDigest(
        run_date="2026-12-30",
        created_at=1,
        summary="No signals detected today.",
        counts=counts,
        triaged_assets=assets,
        model="test-model",
        fallback_used=fallback_used,
    )


def _workflow(dry_run: bool = False) -> Workflow:
    return Workflow(
        name="Cac breakout",
        index="CAC40.I",
        cfd="FRA40.I",
        conditions=[],
        trigger=Trigger(
            ut=UnitTime.H1,
            signal=WorkflowSignal.BREAKOUT,
            location=WorkflowLocation.LOWER,
            order_direction=Direction.SELL,
            quantity=9,
        ),
        dry_run=dry_run,
    )


def _order(direction: Optional[Direction] = Direction.SELL) -> Order:
    return Order(
        code="FRA40.I",
        price=7999.200000000001,
        quantity=9,
        direction=direction,
    )


def test_workflow_message_is_readable_without_the_ui() -> None:
    message = format_workflow_message(
        _workflow(), _order(), 8001.5, "https://tradingview.com/cac"
    )

    assert message == (
        "🔔 Workflow triggered: Cac breakout\n"
        "Sell 9 FRA40.I\n"
        "Order price: 7999.2\n"
        "Last price: 8001.5\n"
        "https://tradingview.com/cac"
    )


def test_workflow_message_marks_a_dry_run() -> None:
    assert "dry run" in format_workflow_message(
        _workflow(dry_run=True), _order(), 8001.5
    )


def test_workflow_message_without_direction() -> None:
    assert "No direction 9 FRA40.I" in format_workflow_message(
        _workflow(), _order(direction=None), 8001.5
    )


def test_brief_message_details_high_and_lists_watch_by_rank() -> None:
    digest = _digest(
        [
            _asset("W2", Conviction.WATCH, 4),
            _asset("H2", Conviction.HIGH, 2, "second"),
            _asset("N1", Conviction.NOISE, None),
            _asset("H1", Conviction.HIGH, 1, "first"),
            _asset("H3", Conviction.HIGH, None, "unranked"),
            _asset("W1", Conviction.WATCH, 3),
        ]
    )

    message = format_brief_message(
        digest, {"H1": "https://tv/h1", "H2:xpar": "https://tv/h2"}
    )

    assert message == (
        "📊 Daily brief (2026-12-30): 3 high, 2 watch, 1 filtered\n\n"
        "1. H1 SA (H1)\nPatterns: combo, mm50_touch\nfirst\nhttps://tv/h1\n\n"
        "2. H2 SA (H2)\nPatterns: combo, mm50_touch\nsecond\nhttps://tv/h2\n\n"
        "3. H3 SA (H3)\nPatterns: combo, mm50_touch\nunranked\n\n"
        "Watch: W1 SA (W1), W2 SA (W2)"
    )


def test_brief_message_mentions_the_fallback() -> None:
    digest = _digest([_asset("N", Conviction.NOISE, None)], True)

    assert "fallback ranking" in format_brief_message(digest, {})


def test_brief_message_without_signal_is_the_summary() -> None:
    assert (
        format_brief_message(_digest([]), {}) == "No signals detected today."
    )


def test_oversized_brief_drops_watch_first() -> None:
    digest = _digest(
        [_asset(f"H{i}", Conviction.HIGH, i, "r" * 300) for i in range(1, 6)]
        + [_asset(f"W{i}", Conviction.WATCH, 5 + i) for i in range(1, 301)]
    )

    message = format_brief_message(digest, {})

    assert telegram_length(message) <= 4096
    assert "5 high, 300 watch, 0 filtered" in message
    assert "5. H5 SA" in message
    kept = message[message.index("Watch: ") :].count(" SA (")
    assert kept > 0
    assert f"(+{300 - kept} not shown)" in message
    assert f"W{kept} SA" in message
    assert f"W{kept + 1} SA" not in message


def test_oversized_brief_then_drops_the_lowest_ranked_high() -> None:
    digest = _digest(
        [_asset(f"H{i}", Conviction.HIGH, i, "😀" * 450) for i in range(1, 11)]
        + [_asset("W1", Conviction.WATCH, 11)],
        fallback_used=True,
    )

    message = format_brief_message(digest, {})

    assert telegram_length(message) <= 4096
    assert "10 high, 1 watch, 0 filtered" in message
    assert "fallback ranking" in message
    assert "6. H6 SA" in message
    assert "H7 SA" not in message
    assert "High: 4 not shown" in message
    assert "Watch: 1 not shown" in message


def test_a_brief_whose_only_asset_does_not_fit_keeps_its_header() -> None:
    digest = _digest([_asset("H", Conviction.HIGH, 1, "r" * 5000)])

    assert format_brief_message(digest, {}, limit=200) == (
        "📊 Daily brief (2026-12-30): 1 high, 0 watch, 0 filtered\n\n"
        "High: 1 not shown"
    )


@pytest.mark.parametrize("prefix", ["", "a"])
def test_truncate_never_splits_an_emoji(prefix: str) -> None:
    result = truncate(prefix + "😀" * 3000)

    assert 4095 <= telegram_length(result) <= 4096
    assert set(result) <= {"a", "😀", "…"}


def test_truncate_keeps_a_message_at_the_limit() -> None:
    text = "😀" * 2048

    assert truncate(text) == text


def test_one_long_rationale_does_not_hide_the_other_high_assets() -> None:
    digest = _digest(
        [
            _asset("AAA", Conviction.HIGH, 1, "x" * 4200),
            _asset("BBB", Conviction.HIGH, 2, "short"),
        ]
    )

    message = format_brief_message(digest, {})

    assert "AAA SA (AAA)" in message
    assert "BBB SA (BBB)" in message
    assert "not shown" not in message
