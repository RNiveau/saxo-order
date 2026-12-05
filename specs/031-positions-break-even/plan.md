# Implementation Plan: Derivatives Positions in Top Bar with One-Click Break-Even

**Branch**: `claude/epic-gates-inqpra` | **Date**: 2026-12-05 | **Spec**: [spec.md](./spec.md)
**Input**: Feature specification from `/specs/031-positions-break-even/spec.md`

> **Branch note**: the speckit scripts expect a `NNN-` branch name. Work stays on
> `claude/epic-gates-inqpra`; run the scripts with
> `SPECIFY_FEATURE=031-positions-break-even` so they resolve the feature directory without
> switching branches.

## Summary

Show the open positions of the Saxo derivatives (CFD) account in the top navigation bar and let the trader move each position's protective stop to break-even (average entry ± a configurable offset, default 2 points) in one click.

Backend: two new endpoints under `/api/positions/derivatives` — a read endpoint that returns net positions of the configured account enriched with their protective stops and a derived break-even status, and an action endpoint that re-validates the position against a fresh quote, then **modifies** existing stop orders in place (never cancel + recreate) or, when none exists, **creates** a stop order related to the position. The break-even arithmetic and eligibility rules are pure functions in `services/`, fully unit-tested; Saxo specifics stay in `client/saxo_client.py` and return domain models.

Frontend: a fixed-size `PositionsBadge` in `Navigation`, opening a `PositionsPanel` dropdown with one row per position and a `BE` button. Polls every 60 s while the tab is visible and right after an action.

Key findings from Phase 0 (details in [research.md](./research.md)):

1. **Net positions, not positions.** `port/v1/netpositions` gives the size-weighted `AverageOpenPrice` the spec requires; individual `positions` are still needed to attach a new stop (`PositionId`).
2. **Stops are found among open orders**, not only via `RelatedOpenOrders`, because stops placed by this tool's OCO/stop commands are standalone orders.
3. **`SaxoClient.get_price()` must not be reused**: it returns `1.0` when the market is closed and only the Ask side. A new `get_quote()` returns bid/ask/market state; eligibility uses Bid for longs, Ask for shorts.
4. **The BE price is rounded to the instrument tick size** in the protective direction, otherwise Saxo rejects the order.

## Technical Context

**Language/Version**: Python 3.12 (backend), TypeScript 5+ / React 19+ (frontend)
**Primary Dependencies**: existing only — FastAPI + Pydantic v2, `httpx` Saxo client, React Router DOM v7+, Axios, Vite. **No new dependency.**
**Storage**: N/A — positions and orders are read live from Saxo; nothing persisted.
**Testing**: `pytest` + `pytest-asyncio` + `unittest.mock` (`tests/services/`, `tests/client/`, `tests/api/routers/`). Frontend: `npm run build` + `npm run lint` (no frontend test runner in the repo) and a manual check on SIM per [quickstart.md](./quickstart.md).
**Target Platform**: Existing FastAPI app + Vite frontend (local and deployed).
**Project Type**: Web application (backend `api/` + `services/` + `client/`, frontend `frontend/src/`).
**Performance Goals**: BE action end-to-end < 5 s (SC-001) — at most 5 Saxo calls (net positions, positions, open orders, quote, PATCH/POST). Positions list refresh ≤ 60 s old (SC-003).
**Constraints**: Never move a stop in the unfavourable direction; never place a stop on the losing side of the current quote (SC-004). One in-flight action per position (FR-010).
**Scale/Scope**: Single user, one account, typically < 10 positions. Saxo `$top=50` page sizes are sufficient.

## Constitution Check

*Constitution v1.3.0. GATE: evaluated before Phase 0 and re-checked after Phase 1.*

| Principle | Assessment | Verdict |
|---|---|---|
| **I. Layered Architecture** | Router `api/routers/positions.py` is thin. Business rules (BE price, eligibility, stop selection, orchestration) live in `services/break_even_service.py`, which receives `SaxoClient` by injection. New client methods (`get_net_positions`, `get_positions_for_account`, `get_quote`, `modify_order_price`, `set_related_stop_order`) return domain models from `model/position.py`, not raw JSON. Frontend: API calls only through `positionsService` in `frontend/src/services/api.ts`; `PositionsPanel` is props in / events out. Data fetching sits in `Navigation`, matching how it already loads indexes. | ✅ PASS |
| **II. Clean Code First** | Existing enums reused (`Direction`, `AssetType`); new enums `BreakEvenStatus`, `BreakEvenOutcome`, `SaxoOrderType`-like values for open-order types instead of string literals. No `assert` in production code — invariant violations raise `SaxoException`. | ✅ PASS |
| **III. Configuration-Driven** | Two new `config.yml` keys: `derivatives_account_id` (required for the feature) and `break_even_offset_points` (default `2`). Exposed as `Configuration` properties. No secret added. | ✅ PASS |
| **IV. Safe Deployment** | One new scheduled Lambda command (`orphan_stops`) declared in Pulumi like the existing ones (`scheduler.py`), deployed with `./deploy.sh`. No DynamoDB change. `prod_config.yml` gets the two keys. | ✅ PASS |
| **V. Domain Model Integrity** | No candles involved. Positions carry `exchange = saxo` explicitly so the asset link uses `?exchange=saxo` and never infers the venue from `country_code`. | ✅ PASS |
| **Planning Requirement** | Spec clarified by the owner (3 answers). Implementation awaits approval of this plan. | ✅ PASS |

**Result: PASS, no violations.** Complexity Tracking omitted.

*Post-design re-check (after Phase 1)*: still PASS. The only judgement call is that `Navigation` (a component) owns the polling call, which mirrors its existing index polling; moving both into a page-level container is out of scope.

## Project Structure

### Documentation (this feature)

```text
specs/031-positions-break-even/
├── spec.md
├── plan.md              # This file
├── research.md          # Phase 0
├── data-model.md        # Phase 1
├── quickstart.md        # Phase 1
├── contracts/
│   └── positions-api.md # Phase 1 - HTTP contracts
├── checklists/
│   └── requirements.md
└── tasks.md             # Phase 2 (/speckit.tasks)
```

### Source Code (repository root)

```text
model/
├── enum.py                      # + BreakEvenStatus, BreakEvenOutcome, OpenOrderType
└── position.py                  # NEW - DerivativePosition, ProtectiveStop, Quote, BreakEvenResult

client/
├── saxo_client.py               # + get_net_positions, get_quote, modify_order_price, cancel_orders,
│                                #   set_stop_order / OCO with ExternalReference;
│                                #   get_open_orders() now returns OpenOrder models (paginated)
└── mock_saxo_client.py          # + same methods with CFD fixtures (local dev without token)

services/
└── break_even_service.py        # NEW - pure BE rules + BreakEvenService orchestration

saxo_order/
├── service.py                   # get_account_open_orders works on OpenOrder
└── commands/orphan_stops.py     # NEW - Lambda entry for the scheduled orphan cleanup

lambda_function.py               # + "orphan_stops" command
pulumi/                          # + orphan_stops Lambda + schedule cron(0/5 2-21 ? * 2-6 *)

utils/
└── configuration.py             # + derivatives_account_id, break_even_offset_points

api/
├── models/positions.py          # NEW - Pydantic response models
├── routers/positions.py         # NEW - GET list, POST break-even
├── dependencies.py              # + get_break_even_service
└── main.py                      # include positions router

frontend/src/
├── services/api.ts              # + types & positionsService
├── components/PositionsBadge.tsx/.css   # NEW - top-bar pill + dropdown container
├── components/PositionsPanel.tsx/.css   # NEW - rows + BE button
└── components/Navigation.tsx    # host badge, 60 s polling

tests/
├── services/test_break_even_service.py
├── client/test_saxo_client.py   # + new methods (payloads & parsing)
└── api/routers/test_positions.py

config.yml, prod_config.yml      # + derivatives_account_id, break_even_offset_points
```

**Structure Decision**: existing web-application layout; no new top-level package.

## Complexity Tracking

Not applicable — no constitution violation.
