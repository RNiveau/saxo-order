# Research: Derivatives Positions in Top Bar with One-Click Break-Even

All items resolved; none blocks planning. Items marked **verify on SIM** are Saxo payload details to confirm against the SIM gateway in the first implementation task (T002) before coding the parsers.

## 1. Net positions vs positions

- **Decision**: Read `GET port/v1/netpositions/?ClientKey=..&AccountKey=..&FieldGroups=NetPositionBase,NetPositionView,DisplayAndFormat` for the list, and `GET port/v1/positions/?ClientKey=..&AccountKey=..&FieldGroups=PositionBase` only when a stop must be created.
- **Rationale**: The spec shows one row per instrument with a size-weighted average entry (Assumptions). `NetPositionView.AverageOpenPrice` is exactly that, and `NetPositionView` also carries `CurrentPrice` and `ProfitLossOnTradeInBaseCurrency`. Creating a related stop needs a `PositionId`, which only the individual positions endpoint gives.
- **Alternatives**: Aggregate `positions` ourselves — duplicates broker logic and P&L conversion. The existing `get_positions()` (`positions/me?top=50`, no field groups, no account filter) is left untouched for its current callers.

## 2. Finding the protective stops of a position

- **Decision**: From `GET port/v1/orders/?ClientKey=..&AccountKey=..` keep orders with the same `Uic` and `AssetType` as the net position, `BuySell` opposite to the position direction, and an open order type in {`Stop`, `StopIfTraded`, `StopLimit`}. Trailing stops are excluded (moving them would change their nature). **Verify on SIM**: field name `OpenOrderType` vs `OrderType`, and `Price` as the order price.
- **Rationale**: This tool's `set_oco_order` / `set_stop_limit_order` place standalone stops that do not appear in the position's `RelatedOpenOrders`; filtering open orders catches both standalone and related stops.
- **Alternatives**: `RelatedOpenOrders` only — misses standalone stops, which would lead to a duplicate stop being created (Q3 behaviour) on a position that is already protected.

## 3. Moving a stop: modify in place

- **Decision**: `PATCH trade/v2/orders` with `{AccountKey, OrderId, AssetType, OrderType, OrderPrice, OrderDuration}` — for `StopLimit`, the limit is shifted by the same delta as the stop. Each stop is patched independently; results are aggregated into success / partial / rejected (spec Edge Cases).
- **Rationale**: Spec Assumptions require the position never to be unprotected; cancel + recreate opens a window without a stop.
- **Alternatives**: Cancel + re-place — rejected for the reason above.

## 4. Creating a stop when none exists (Q3 = A)

- **Decision**: `POST trade/v2/orders` with `{"PositionId": <id>, "Orders": [{AccountKey, Uic, AssetType, BuySell: opposite, Amount: |position amount|, OrderType: "StopIfTraded", OrderPrice: be_price, OrderDuration: GoodTillCancel, ManualOrder: true}]}` — one call per underlying position of the net position.
- **Rationale**: A related order is cancelled by Saxo when its position closes (spec Assumptions). When the net position has several underlying positions, each gets its own stop sized to its amount, so the sum equals the net size.
- **Alternatives**: One standalone stop for the full net size — would survive the position's closure and could open a reverse position.
- **Verify on SIM**: exact body shape for related orders on an existing position.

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
