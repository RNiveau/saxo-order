# Data Model: Derivatives Positions & Break-Even

All entities are in-memory, built from live Saxo data. Nothing is persisted.

## Enums (`model/enum.py`)

| Enum | Values | Use |
|---|---|---|
| `Direction` (existing) | `Buy`, `Sell` | position direction (Buy = long) and stop side |
| `BreakEvenStatus` (new) | `protected`, `eligible`, `not_eligible` | derived per position |
| `BreakEvenOutcome` (new) | `success`, `partial`, `rejected` | result of an action |
| `OpenOrderType` (new) | `Stop`, `StopIfTraded`, `StopLimit` | Saxo open-order types considered protective |

## `Quote` (`model/position.py`)

| Field | Type | Notes |
|---|---|---|
| `bid` | float | |
| `ask` | float | |
| `market_state` | str | as returned by Saxo; informative only |

## `OpenOrder`

Any working order of the account, as returned by the client (`get_open_orders_for_account`); the service selects protective stops from these.

| Field | Type | Notes |
|---|---|---|
| `order_id` | str | |
| `uic` | int | |
| `asset_type` | str | Saxo asset type, passed through |
| `direction` | `Direction` | `BuySell` |
| `open_order_type` | str | `OpenOrderType` value for stops; any other Saxo type (e.g. `Limit`) otherwise |
| `price` | float | `Price` |
| `amount` | float | |
| `limit_price` | float \| None | `StopLimitPrice`, only for `StopLimit` |

## `ProtectiveStop`

| Field | Type | Notes |
|---|---|---|
| `order_id` | str | Saxo OrderId |
| `order_type` | `OpenOrderType` | |
| `price` | float | stop trigger price |
| `limit_price` | float \| None | only for `StopLimit` |
| `amount` | float | absolute size |

## `DerivativePosition`

| Field | Type | Notes |
|---|---|---|
| `net_position_id` | str | Saxo NetPositionId — the action key |
| `uic` | int | |
| `asset_type` | str | Saxo value passed through (`CfdOnIndex`, `CfdOnFutures`, `CfdOnStock`, …) — a str because `AssetType` drives asset search and does not list every CFD type |
| `symbol` | str | `DisplayAndFormat.Symbol`, used for the asset link |
| `description` | str | instrument name |
| `exchange` | str | always `saxo` |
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

## `BreakEvenResult`

| Field | Type | Notes |
|---|---|---|
| `net_position_id` | str | |
| `outcome` | `BreakEvenOutcome` | |
| `break_even_price` | float | |
| `updated_stops` | list[`StopChange`] | `order_id`, `previous_price` (None if created), `new_price`, `ok`, `error` |
| `message` | str \| None | first broker reason on failure |

## Rules (`services/break_even_service.py`)

- `break_even_price(position, offset, tick)`: entry ± offset, rounded to tick away from entry.
- `status(position, be, quote)`:
  - `protected` if `stops` non-empty and every stop is at/beyond `be` in the profitable direction;
  - `eligible` if long and `quote.bid > be`, or short and `quote.ask < be`;
  - otherwise `not_eligible` with reason `price not beyond break-even (<be>)`.
- Stop selection: stops behind `be` are patched; stops at/beyond are untouched; no stop → create related stops.

## State transitions (per position, per action)

```
not_eligible ──(price moves beyond BE)──▶ eligible ──(BE click, success)──▶ protected
eligible ──(BE click, rejected / price moved back)──▶ eligible | not_eligible (unchanged stops)
eligible ──(BE click, partial)──▶ eligible (remaining stops behind BE, retry allowed)
```
