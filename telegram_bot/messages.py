from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from model.enum import Conviction, Direction
from telegram_bot.reader import DIGEST_LOOKBACK_DAYS, PARIS, Item

MAX_MESSAGE_LENGTH = 4096
DATE_FORMAT = "%d/%m/%Y"


@dataclass
class TriggerGroup:
    """Triggers of one workflow in one direction, oldest first."""

    orders: list[Item]

    @property
    def latest(self) -> Item:
        return self.orders[-1]


def workflows(orders: list[Item], today: date) -> str:
    groups = _group_triggers(orders)
    return _fit(
        lambda kept: _workflows_section(groups, today, kept), [len(groups)]
    )


def brief(digest: Item | None, today: date) -> str:
    high = _assets(digest, Conviction.HIGH)
    watch = _assets(digest, Conviction.WATCH)
    return _fit(
        lambda kept_watch, kept_high: _brief_section(
            digest, today, high, watch, kept_high, kept_watch
        ),
        [len(watch), len(high)],
    )


def day(orders: list[Item], digest: Item | None, today: date) -> str:
    groups = _group_triggers(orders)
    high = _assets(digest, Conviction.HIGH)
    watch = _assets(digest, Conviction.WATCH)
    return _fit(
        lambda kept_watch, kept_high, kept_groups: "\n\n".join(
            [
                _workflows_section(groups, today, kept_groups),
                _brief_section(
                    digest, today, high, watch, kept_high, kept_watch
                ),
            ]
        ),
        [len(watch), len(high), len(groups)],
    )


def telegram_length(text: str) -> int:
    """Telegram counts UTF-16 code units, so most emojis count for two."""
    return len(text.encode("utf-16-le")) // 2


def _fit(render: Callable[..., str], kept: list[int]) -> str:
    """Drop entries until the message fits, emptying each list in turn."""
    text = render(*kept)
    for index in range(len(kept)):
        while kept[index] > 0 and telegram_length(text) > MAX_MESSAGE_LENGTH:
            kept[index] -= 1
            text = render(*kept)
    return text


def _group_triggers(orders: list[Item]) -> list[TriggerGroup]:
    grouped: dict[tuple[Any, str], list[Item]] = defaultdict(list)
    for order in sorted(orders, key=lambda o: o["placed_at"]):
        key = (order.get("workflow_id"), _direction(order))
        grouped[key].append(order)
    return sorted(
        (TriggerGroup(group) for group in grouped.values()),
        key=lambda group: group.latest["placed_at"],
        reverse=True,
    )


def _workflows_section(
    groups: list[TriggerGroup], today: date, kept: int
) -> str:
    if not groups:
        return f"No workflow triggered today ({_date(today)})."

    total = sum(len(group.orders) for group in groups)
    lines = [
        f"⚙️ Workflows triggered on {_date(today)} "
        f"({_plural(total, 'trigger')})"
    ]
    lines.extend(_trigger_line(group) for group in groups[:kept])
    dropped = groups[kept:]
    if dropped:
        dropped_triggers = sum(len(group.orders) for group in dropped)
        lines.append(
            f"… {_plural(len(dropped), 'older line')} not shown "
            f"({_plural(dropped_triggers, 'trigger')})"
        )
    return "\n".join(lines)


def _trigger_line(group: TriggerGroup) -> str:
    latest = group.latest
    count = len(group.orders)
    first_time = _time(group.orders[0])
    when = (
        f"once at {first_time}"
        if count == 1
        else f"{count} times, from {first_time} to {_time(latest)}"
    )
    return (
        f"• {_text(latest.get('workflow_name'))}: {_direction(latest)} "
        f"{_number(latest.get('order_quantity'))} x "
        f"{_text(latest.get('order_code'))} "
        f"at {_number(latest.get('order_price'))}, {when}"
        f"{_dry_run_mark(group)}"
    )


def _dry_run_mark(group: TriggerGroup) -> str:
    count = len(group.orders)
    dry_runs = sum(1 for o in group.orders if o.get("dry_run", False))
    if dry_runs == 0:
        return ""
    if dry_runs == count:
        return " [dry run]"
    return f" [dry run: {dry_runs} of {count}]"


def _brief_section(
    digest: Item | None,
    today: date,
    high: list[Item],
    watch: list[Item],
    kept_high: int,
    kept_watch: int,
) -> str:
    if digest is None:
        return (
            "No brief available today or in the last "
            f"{DIGEST_LOOKBACK_DAYS} days."
        )

    lines = []
    run_date = date.fromisoformat(digest["run_date"])
    if run_date != today:
        lines.append(
            f"⚠️ No brief today ({_date(today)}). "
            f"Latest brief, from {_date(run_date)}:"
        )

    filtered = len(_assets(digest, Conviction.NOISE))
    lines.append(
        f"📊 Daily brief ({_date(run_date)}): "
        f"{len(high)} high, "
        f"{len(watch)} watch, {filtered} filtered"
    )
    if digest.get("fallback_used", False):
        lines.append("⚠️ Fallback ranking: the AI triage failed")
    if not digest["triaged_assets"]:
        lines.append("No alert detected.")

    for asset in high[:kept_high]:
        lines.append(_high_line(asset))
    if kept_high < len(high):
        lines.append(f"… {len(high) - kept_high} high not shown")

    if watch:
        names = ", ".join(_name(asset) for asset in watch[:kept_watch])
        dropped = len(watch) - kept_watch
        hidden = f"… {dropped} not shown" if dropped else ""
        lines.append("👀 Watch: " + " ".join(filter(None, [names, hidden])))
    return "\n".join(lines)


def _high_line(asset: Item) -> str:
    patterns = ", ".join(str(p) for p in asset.get("patterns", []))
    line = f"🔥 {_name(asset)}"
    if patterns:
        line += f" ({patterns})"
    if asset.get("rationale"):
        line += f": {_text(asset['rationale'])}"
    return line


def _assets(digest: Item | None, conviction: Conviction) -> list[Item]:
    if digest is None:
        return []
    return sorted(
        (
            asset
            for asset in digest["triaged_assets"]
            if asset.get("conviction") == conviction
        ),
        key=_rank,
    )


def _rank(asset: Item) -> Decimal:
    rank = asset.get("rank")
    return Decimal("Infinity") if rank is None else rank


def _name(asset: Item) -> str:
    return _text(asset.get("asset_description") or asset.get("asset_code"))


def _direction(order: Item) -> str:
    raw = str(order.get("order_direction") or "?")
    try:
        return Direction.get_value(raw).value
    except ValueError:
        return raw


def _text(value: Any) -> str:
    return " ".join(str(value or "?").split())


def _number(value: Decimal | None) -> str:
    return "?" if value is None else f"{value.normalize():f}"


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}{'s' if count > 1 else ''}"


def _date(day: date) -> str:
    return day.strftime(DATE_FORMAT)


def _time(order: Item) -> str:
    return datetime.fromtimestamp(int(order["placed_at"]), PARIS).strftime(
        "%H:%M"
    )
