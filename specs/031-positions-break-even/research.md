# Research: Derivatives Positions in Top Bar with One-Click Break-Even

All items resolved; none blocks planning. Items marked **verify on SIM** are Saxo payload details to confirm against the SIM gateway in the first implementation task (T002) before coding the parsers.

## 1. Net positions vs positions

- **Decision**: Read `GET port/v1/netpositions/?ClientKey=..&AccountKey=..&FieldGroups=NetPositionBase,NetPositionView,DisplayAndFormat` for the list. P&L in account currency is taken from `NetPositionView.ProfitLossOnTradeInBaseCurrency` when present; otherwise `GET port/v1/positions/` is called and `PositionView.ProfitLossOnTradeInBaseCurrency` is summed per `NetPositionId` (see "SIM verification"). All list calls follow `__next` pagination.
- **Rationale**: The spec shows one row per instrument with a size-weighted average entry (Assumptions). `NetPositionView.AverageOpenPrice` is exactly that, and `NetPositionView` also carries `CurrentPrice`. The documented example does not show the base-currency P&L on net positions, hence the fallback.
- **`NetPositionId`**: treated as an opaque string (documented example: `GBPUSD_FxSpot`); fixtures use `211_CfdOnIndex`. It is URL-encoded when used as a path segment.
- **Alternatives**: Aggregate `positions` ourselves — duplicates broker logic and P&L conversion. The existing `get_positions()` (`positions/me?top=50`, no field groups, no account filter) is left untouched for its current callers.

## 2. Finding the protective stops of a position

- **Decision**: Use the existing `SaxoClient.get_open_orders()` (`port/v1/orders/me`, all accounts — the same call that already feeds the available-funds validation), now returning `OpenOrder` models with pagination. The service keeps orders of the derivatives account (`account_key`) with `Status == Working` (`OrderStatus.WORKING`), the same `Uic` and `AssetType` as the net position, `BuySell` opposite to the position direction, and an open order type in {`Stop`, `StopIfTraded`, `StopLimit`}. Trailing stops are excluded (moving them would change their nature). The `Working` filter excludes child stops of an entry order that has not filled yet, which would otherwise be mistaken for protection of the current position. Orders without `Price` (e.g. queued market orders) are skipped by the client. The order's `Duration` is kept so a PATCH sends it back unchanged.
- **Rationale**: This tool's `set_oco_order` / `set_stop_limit_order` place standalone stops that do not appear in the position's `RelatedOpenOrders`; filtering open orders catches both standalone and related stops.
- **Alternatives**: `RelatedOpenOrders` only — misses standalone stops, which would lead to a duplicate stop being created (Q3 behaviour) on a position that is already protected.

## 3. Moving a stop: modify in place

- **Decision**: `PATCH trade/v2/orders` with `{AccountKey, OrderId, AssetType, OrderType, OrderPrice, OrderDuration}` (duration copied from the existing order, never forced to GoodTillCancel) — for `StopLimit`, the limit is shifted by the same delta as the stop. Each stop is patched independently; results are aggregated into success / partial / rejected (spec Edge Cases).
- **Rationale**: Spec Assumptions require the position never to be unprotected; cancel + recreate opens a window without a stop.
- **Alternatives**: Cancel + re-place — rejected for the reason above.

## 4. Creating a stop when none exists (Q3 = A, revised 2026-12-06 to "B + OCO")

Saxo forbids orders related to a position under real-time netting (see "SIM verification"), so a stop cannot be attached to the position.

- **Take-profit present** — exactly one working `Limit` order on the same instrument, closing direction, same size: cancel it (`DELETE trade/v2/orders/{id}?AccountKey=..`), then place an OCO pair with top-level `Orders: [take_profit_limit, be_stop]` (no parent), both GoodTillCancel (or the take-profit's original duration), both with `ExternalReference`. When one leg fills, Saxo cancels the other: no orphan. The position is without take-profit for the duration of two calls; it is never without stop protection, since it had none before. If the OCO placement fails after the cancel, the original take-profit is re-placed and the error is returned.
- **No take-profit**: place a standalone `StopIfTraded` with `ExternalReference`.
- **Tag**: `ExternalReference = "be:{Uic}:{AssetType}:{Sell|Buy}"` (≤ 50 chars, confirmed accepted on POST and returned on `port/v1/orders`). Using Uic/AssetType rather than `NetPositionId` keeps the tag valid if the id format changes.
- **Orphan cleanup** (`cleanup_orphan_stops`): working orders whose `ExternalReference` starts with `be:` and whose instrument has no non-zero net position in the derivatives account, or whose net position is in the same direction as the stop (position reversed). Cancelled with one `DELETE trade/v2/orders/{id1,id2}?AccountKey=..` (Saxo stops at the first error; each result is logged). Only tagged orders are ever cancelled: the application places **entry** orders as `StopIfTraded` too (`OrderType.OPEN_STOP`), so an untagged stop without a position is not necessarily an orphan.
- **When**: at the start of every `GET /api/positions/derivatives` (the panel polls every 60 s) and through a new Lambda command `orphan_stops` scheduled `cron(0/5 2-21 ? * 2-6 *)` Europe/Paris, so the risk window after a manual close is ≤ 5 minutes even with the UI closed.
- **Alternatives rejected**: standalone stop without cleanup (option A — unbounded reverse-position risk); refusing (option C — the owner wants one-click protection).

## 5. Quote for eligibility and re-validation

- **Decision**: New `get_quote(uic, asset_type) -> Quote(bid, ask, market_state)` from `trade/v1/infoprices`. Long eligible iff `bid > be_price`; short eligible iff `ask < be_price`. Re-validated at execution time (FR-009).
- **Rationale**: A long's stop is a sell stop triggered on the bid; checking the ask would allow a stop that triggers immediately. `get_price()` returns `1.0` when the market is closed, which would make every long look ineligible and every short eligible.
- **Market closed**: the last bid/ask is still returned; the action is attempted and any broker rejection surfaces on the row (spec Edge Cases).

## 6. Break-even price and tick size

- **Decision**: `be = avg_entry + offset` (long) / `avg_entry − offset` (short), then rounded to the instrument tick size **away from the entry** (ceil for long, floor for short), so the rounded stop still covers at least the offset. Tick size from `get_asset_detail(uic, asset_type)["TickSize"]` (already exposed by the client); **verify on SIM** for `TickSizeScheme` on CFD indices — if present, use the scheme element matching the price.
- **Rationale**: Saxo rejects prices off the tick grid.

## 7. "Already protected" test

- **Decision**: Status `PROTECTED` when every protective stop is at or beyond `be` in the profitable direction (long: `stop >= be`; short: `stop <= be`). Stops already beyond BE are left unchanged; only those behind BE are patched (FR-007 never loosens).

## 8. Identifying the account (Q1 = A)

- **Decision**: `derivatives_account_id` in `config.yml` (Saxo `AccountId`, the human-visible id), resolved to `AccountKey`/`ClientKey` via `get_accounts()` + `get_account()`. Missing key or no match → configuration error (HTTP 503, spec Edge Cases).

## 9. Frontend placement and refresh

- **Decision**: `PositionsBadge` placed between the index cards and the search form in `Navigation`; dropdown panel absolutely positioned below the 60 px bar (z-index above the bar's 200). Polling every 60 s while `document.visibilityState === 'visible'`, **not** gated by `isMarketOpen()` (CFD sessions run 02:00–22:00, longer than the cash-market hours that helper encodes). Immediate refetch after each BE action.
- **Alternatives**: one card per position in the bar — overflows the bar beyond 3–4 positions.

## 10. Concurrency guard

- **Decision**: Frontend disables the row while pending (FR-010). Backend additionally keeps a per-process `asyncio.Lock` keyed by net position id so two tabs cannot double-submit; a second request while locked returns 409.

## SIM verification (T002)

No SIM token was available in the implementation environment, so the shapes below were verified against the official Saxo OpenAPI reference and "learn" pages (developer.saxo), not against live SIM responses. Fixtures in `tests/services/files/saxo_*_cfd.json` are built from those documented shapes. A SIM smoke test remains part of T029.

| Item | Result | Source |
|---|---|---|
| `port/v1/netpositions` wrapper | `{"Data": [...]}`; items carry `NetPositionId`, `NetPositionBase` (`Amount`, `AssetType`, `Uic`), `NetPositionView` (`AverageOpenPrice`, `CurrentPrice`, `ProfitLossOnTrade`) | confirmed (reference example) |
| `NetPositionView.ProfitLossOnTradeInBaseCurrency` | **absent** from the documented example | ⇒ P&L in account currency is summed from `port/v1/positions` `PositionView.ProfitLossOnTradeInBaseCurrency` (confirmed there), grouped by `NetPositionId` |
| `DisplayAndFormat` on netpositions | accepted as a field group; response shape documented on infoprices (`Symbol`, `Description`, `Decimals`, `Currency`) | partially confirmed — parser falls back to `NetPositionId` / 2 decimals when absent |
| `port/v1/orders` order type field | `OpenOrderType` (request side uses `OrderType`) | confirmed (reference example) |
| `port/v1/orders` price | `Price`; duration is `Duration` | confirmed; `StopLimitPrice` not in the example → read as optional |
| `RelatedPositionId` / `RelatedOpenOrders` | not in documented examples | not used |
| `trade/v1/infoprices` | `Quote.Bid`, `Quote.Ask`; `MarketState` already read by the existing `get_price` | Bid/Ask presence when closed not documented → `get_quote` raises `SaxoException` when missing |
| `PATCH trade/v2/orders` | id in body; "all fields relevant for that order must be provided" — send `AccountKey`, `OrderId`, `AssetType`, `OrderType`, `OrderPrice`, `Amount`, `BuySell`, `Uic`, `OrderDuration` (+ `StopLimitPrice` for StopLimit) | confirmed (learn page example) |
| Placeable order types | include `Stop`, `StopIfTraded`, `StopLimit`, `TrailingStop`, `TrailingStopIfTraded` | confirmed (enum schema) |
| Tick size | `TickSize`, `TickSizeStopOrder`, `TickSizeScheme {DefaultTickSize, Elements[{HighPrice, TickSize}]}` (scheme relevant for stocks / CFDs on stocks) | confirmed (schema) — use `TickSizeStopOrder` when present, else the scheme element for the price, else `TickSize` |
| **Related order on an existing position** | **only on End-of-Day netting.** With real-time (intraday) netting: "It is not possible to place orders related to an individual position." | confirmed (learn pages) |

### Impact on §4 — resolved

Decision recorded on 2026-12-06: "B + OCO" (spec Clarifications). §4 above is the resulting design.
