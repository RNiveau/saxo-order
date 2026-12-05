# Data Model: Derivatives Positions & Break-Even

All entities are in-memory, built from live Saxo data. Nothing is persisted.

## Enums (`model/enum.py`)

| Enum | Values | Use |
|---|---|---|
| `Direction` (existing) | `Buy`, `Sell` | position direction (Buy = long) and stop side |
| `BreakEvenStatus` (new) | `protected`, `eligible`, `not_eligible` | derived per position |
| `BreakEvenOutcome` (new) | `success`, `partial`, `rejected` | result of an action |
| `OpenOrderType` (new) | `Limit`, `Stop`, `StopIfTraded`, `StopLimit` | Saxo open-order types the feature reasons about; protective stops are the explicit set {`Stop`, `StopIfTraded`, `StopLimit`} |
| `OrderStatus` (new) | `Working` | only working orders can protect a position |

## `Quote` (`model/position.py`)

| Field | Type | Notes |
|---|---|---|
| `bid` | float | |
| `ask` | float | |
| `market_state` | str | as returned by Saxo; informative only |

## `OpenOrder`

Any open order, as returned by `SaxoClient.get_open_orders()` (all accounts); the service keeps the derivatives account's working orders and selects protective stops and take-profits from these.

| Field | Type | Notes |
|---|---|---|
| `order_id` | str | |
| `account_key` | str | the service keeps the derivatives account's orders |
| `uic` | int | |
| `asset_type` | str | Saxo asset type, passed through |
| `direction` | `Direction` | `BuySell` |
| `open_order_type` | `OpenOrderType` \| str | enum member for stop types; raw Saxo value (e.g. `Limit`) otherwise |
| `price` | float | `Price`; orders without a price are not returned |
| `amount` | float | |
| `status` | `OrderStatus` \| str | `Status`; enum member when known, raw Saxo value otherwise |
| `duration_type` | str | `Duration.DurationType`, sent back unchanged on PATCH |
| `expiration` | str \| None | `Duration.ExpirationDateTime` |
| `limit_price` | float \| None | `StopLimitPrice`, only for `StopLimit` |

`OpenOrder` is also what `get_open_orders()` returns to the existing available-funds validation (`saxo_order/service.py::get_account_open_orders`).

## `ProtectiveStop`

| Field | Type | Notes |
|---|---|---|
| `order_id` | str | Saxo OrderId |
| `order_type` | `OpenOrderType` | |
| `price` | float | stop trigger price |
| `limit_price` | float \| None | only for `StopLimit` |
| `amount` | float | absolute size |
| `duration_type` | str | copied from the order |
| `expiration` | str \| None | copied from the order |

## `DerivativePosition`

| Field | Type | Notes |
|---|---|---|
| `net_position_id` | str | Saxo NetPositionId — the action key |
| `uic` | int | |
| `asset_type` | str | Saxo value passed through (`CfdOnIndex`, `CfdOnFutures`, `CfdOnStock`, …) — a str because `AssetType` drives asset search and does not list every CFD type |
| `symbol` | str | `DisplayAndFormat.Symbol`, used for the asset link |
| `description` | str | instrument name |
| `exchange` | `Exchange` | always `Exchange.SAXO` |
| `direction` | `Direction` | from the sign of `Amount` |
| `amount` | float | absolute size |
| `average_open_price` | float | |
| `current_price` | float | |
| `pnl_points` | float | property: `(current − entry) × sign` |
| `pnl_account_currency` | float | sum of `ProfitLossOnTradeInBaseCurrency` of the underlying positions |
| `decimals` | int | display precision |
| `stops` | list[`ProtectiveStop`] | may be empty |

The account currency is carried once at response level (from the account), not per position.

Derived (service, not stored): `break_even_price`, `status: BreakEvenStatus`, `status_reason: str | None`.

## `PositionRow` (service output, US1)

A `DerivativePosition` (with its `stops` filled) plus the derived `break_even_price: float`, `status: BreakEvenStatus`, `status_reason: str | None` and `creates_standalone_stop: bool` (the "BE" action would create a standalone stop: no stop and no take-profit, or stops covering less than the position). Mapped 1:1 to `DerivativePositionResponse`.

## `BreakEvenResult`

| Field | Type | Notes |
|---|---|---|
| `net_position_id` | str | |
| `outcome` | `BreakEvenOutcome` | |
| `break_even_price` | float | |
| `updated_stops` | list[`StopChange`] | `order_id`, `previous_price` (None if created), `new_price`, `ok`, `error` |
| `message` | str \| None | first broker reason on failure; on the take-profit double failure, states that the take-profit was lost and its price |
| `standalone_stop_created` | bool | a standalone stop was placed (FR-007c warning shown from this flag, not from the GET one) |

## Rules (`services/break_even_service.py`)

- `break_even_price(position, offset, tick)`: entry ± offset, rounded to tick away from entry.
- Protective stops: open orders of the derivatives account with `status == OrderStatus.WORKING`, same `uic` and `asset_type`, closing side, `open_order_type` in the explicit set {`STOP`, `STOP_IF_TRADED`, `STOP_LIMIT`} (module constant `PROTECTIVE_STOP_TYPES`; `LIMIT` is excluded).
- Take-profit: exactly one open order of the account with `status == OrderStatus.WORKING`, `open_order_type == OpenOrderType.LIMIT`, same `uic` and `asset_type`, closing side, `amount == position.amount`. Zero or several matches → no take-profit.
- `status(position, be, quote)` — evaluated in this order:
  - `not_eligible` with reason `stop size (<s>) exceeds position size (<p>)` if the stops' total amount > position amount;
  - `protected` if the stops' total amount == position amount and every stop is at/beyond `be` in the profitable direction;
  - `eligible` if long and `quote.bid > be`, or short and `quote.ask < be`;
  - otherwise `not_eligible` with reason `price not beyond break-even (<be>)`;
  - when stops cover less than the position, the reason (or a note when eligible) states `stop covers <s> of <p>`.
- Action: stops behind `be` are patched; stops at/beyond are untouched; uncovered size → one standalone stop for it; no stop at all → OCO with the take-profit if there is one, otherwise a standalone stop.
- Take-profit replacement (inside the per-position lock): cancel TP → if the cancel fails, stop, place nothing, re-read and return `rejected`; place OCO (TP + stop) → if it fails, re-place the original TP; if that also fails, return `rejected` with a message stating the take-profit was lost (price included) and log at error level.

## State transitions (per position, per action)

```
not_eligible ──(price moves beyond BE)──▶ eligible ──(BE click, success)──▶ protected
eligible ──(BE click, rejected / price moved back)──▶ eligible | not_eligible (unchanged stops)
eligible ──(BE click, partial)──▶ eligible (remaining stops behind BE, retry allowed)
```
