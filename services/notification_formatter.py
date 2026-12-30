from typing import Dict, List, Optional, Union

from client.telegram_client import MAX_MESSAGE_LENGTH
from model import AlertDigest, Conviction, Order, TriagedAsset, Workflow

ELLIPSIS = "…"
MAX_RATIONALE_LENGTH = 600


def telegram_length(text: str) -> int:
    """Telegram counts UTF-16 code units: most emoji count for two."""
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def truncate(text: str, limit: int = MAX_MESSAGE_LENGTH) -> str:
    if telegram_length(text) <= limit:
        return text
    kept_bytes = (limit - telegram_length(ELLIPSIS)) * 2
    kept = text.encode("utf-16-le", "surrogatepass")[:kept_bytes]
    return kept.decode("utf-16-le", "ignore") + ELLIPSIS


def format_workflow_slack(
    workflow: Workflow, order: Order, last_price: float
) -> str:
    return (
        f"Workflow `{workflow.name}` will trigger an order "
        f"{order.direction} for {order.quantity} "
        f"{order.code} at {order.price}: last price "
        f"{last_price}"
    )


def format_workflow_message(
    workflow: Workflow,
    order: Order,
    last_price: float,
    tradingview_url: Optional[str] = None,
) -> str:
    direction = order.direction.value if order.direction else "No direction"
    lines = [
        f"\U0001f514 Workflow triggered: {workflow.name}",
        f"{direction} {_number(order.quantity)} {order.code}",
        f"Order price: {_number(order.price)}",
        f"Last price: {_number(last_price)}",
    ]
    if workflow.dry_run:
        lines.insert(1, "(dry run)")
    if tradingview_url:
        lines.append(tradingview_url)
    return "\n".join(lines)


def high_assets(digest: AlertDigest) -> List[TriagedAsset]:
    return _by_rank(digest, Conviction.HIGH)


def format_brief_message(
    digest: AlertDigest,
    tradingview_links: Dict[str, str],
    limit: int = MAX_MESSAGE_LENGTH,
) -> str:
    if not digest.triaged_assets:
        return truncate(digest.summary, limit)

    high = high_assets(digest)
    watch = _by_rank(digest, Conviction.WATCH)

    def render(kept_high: int, kept_watch: int) -> str:
        return _render_brief(
            digest, high, watch, kept_high, kept_watch, tradingview_links
        )

    for kept_watch in range(len(watch), -1, -1):
        message = render(len(high), kept_watch)
        if telegram_length(message) <= limit:
            return message
    for kept_high in range(len(high) - 1, -1, -1):
        message = render(kept_high, 0)
        if telegram_length(message) <= limit:
            return message
    return truncate(render(0, 0), limit)


def _render_brief(
    digest: AlertDigest,
    high: List[TriagedAsset],
    watch: List[TriagedAsset],
    kept_high: int,
    kept_watch: int,
    tradingview_links: Dict[str, str],
) -> str:
    counts = digest.counts
    header = (
        f"\U0001f4ca Daily brief ({digest.run_date}): "
        f"{counts.get(Conviction.HIGH.value, 0)} high, "
        f"{counts.get(Conviction.WATCH.value, 0)} watch, "
        f"{counts.get(Conviction.NOISE.value, 0)} filtered"
    )
    if digest.fallback_used:
        header += "\n(fallback ranking - reasoning was unavailable)"

    sections = [header]
    sections.extend(
        _render_high_asset(position, asset, tradingview_links)
        for position, asset in enumerate(high[:kept_high], start=1)
    )
    if dropped_high := len(high) - kept_high:
        sections.append(f"High: {dropped_high} not shown")
    if watch:
        sections.append(_render_watch(watch, kept_watch))
    return "\n\n".join(sections)


def _render_high_asset(
    position: int, asset: TriagedAsset, tradingview_links: Dict[str, str]
) -> str:
    lines = [f"{position}. {_asset_label(asset)}"]
    if asset.patterns:
        lines.append(f"Patterns: {', '.join(p.value for p in asset.patterns)}")
    if asset.rationale:
        lines.append(truncate(asset.rationale, MAX_RATIONALE_LENGTH))
    link = tradingview_links.get(asset.asset_code) or tradingview_links.get(
        f"{asset.asset_code}:{asset.country_code}"
    )
    if link:
        lines.append(link)
    return "\n".join(lines)


def _render_watch(watch: List[TriagedAsset], kept: int) -> str:
    dropped = len(watch) - kept
    if kept == 0:
        return f"Watch: {dropped} not shown"
    names = ", ".join(_asset_label(asset) for asset in watch[:kept])
    suffix = f" (+{dropped} not shown)" if dropped else ""
    return f"Watch: {names}{suffix}"


def _asset_label(asset: TriagedAsset) -> str:
    return f"{asset.asset_description} ({asset.asset_code})"


def _by_rank(
    digest: AlertDigest, conviction: Conviction
) -> List[TriagedAsset]:
    return sorted(
        (a for a in digest.triaged_assets if a.conviction == conviction),
        key=lambda a: a.rank if a.rank is not None else float("inf"),
    )


def _number(value: Optional[Union[int, float]]) -> str:
    return "unknown" if value is None else f"{value:.10g}"
