# Tasks: Derivatives Positions in Top Bar with One-Click Break-Even

**Input**: Design documents from `/specs/031-positions-break-even/`
**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/positions-api.md, quickstart.md

**Tests**: Included — the project's testing guidelines (CLAUDE.md) require pytest coverage for new services, clients and routers. Mock external calls with `unittest.mock`; do not test mocks. Test data files go in `tests/services/files/`.

**Organization**: Tasks are grouped by user story. US1 (list) and US2 (break-even) are both P1 and together form the MVP; US2 depends on US1's read path.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: US1, US2, US3 — maps to spec.md user stories

---

## Phase 1: Setup

- [x] T001 Add `derivatives_account_id` (string, Saxo AccountId) and `break_even_offset_points: 2` to `config.yml` and `prod_config.yml`; add properties `derivatives_account_id -> Optional[str]` (None when absent) and `break_even_offset_points -> float` (default `2.0`) to `utils/configuration.py`, following the existing `triage_slope_threshold` property pattern
- [x] T002 Verify Saxo payload shapes (done against the official OpenAPI docs — no SIM token available; live SIM check deferred to T029) and record the confirmed field names at the bottom of `specs/031-positions-break-even/research.md` (section "SIM verification"): `port/v1/netpositions` with `FieldGroups=NetPositionBase,NetPositionView,DisplayAndFormat` (`NetPositionId`, `AverageOpenPrice`, `CurrentPrice`, `ProfitLossOnTradeInBaseCurrency`, `Amount`, `DisplayAndFormat.Symbol/Description/Decimals`), `port/v1/orders` (`OpenOrderType` vs `OrderType`, `Price`, `StopLimitPrice`, `RelatedPositionId`), `ref/v1/instruments/details` (`TickSize` / `TickSizeScheme` for `CfdOnIndex`), the `PATCH trade/v2/orders` body and the related-order `POST trade/v2/orders` body with `PositionId`. Save one anonymised sample of each response as JSON in `tests/services/files/saxo_netpositions_cfd.json`, `saxo_open_orders_cfd.json`, `saxo_positions_cfd.json`

---

## Phase 2: Foundational (blocking all stories)

- [x] T003 [P] Add enums `BreakEvenStatus` (`PROTECTED="protected"`, `ELIGIBLE="eligible"`, `NOT_ELIGIBLE="not_eligible"`), `OpenOrderType` (`STOP="Stop"`, `STOP_IF_TRADED="StopIfTraded"`, `STOP_LIMIT="StopLimit"`) to `model/enum.py` using `EnumWithGetValue`, and export them from `model/__init__.py`
- [x] T004 [P] Create `model/position.py` with dataclasses `Quote`, `ProtectiveStop`, `DerivativePosition`, `StopChange`, `BreakEvenResult` exactly as described in `specs/031-positions-break-even/data-model.md`; export from `model/__init__.py`
- [x] T005 Add to `client/saxo_client.py` (returning models from `model/position.py`, never raw JSON): `get_net_positions(account: Account) -> List[DerivativePosition]` (stops left empty), `get_open_orders() -> List[OpenOrder]` — the existing method (also used by the available-funds validation) now returns models with `account_key`, `Status`, `Duration`, skips orders without `Price` and follows `__next`; `saxo_order/service.py::get_account_open_orders` adapted, and `get_quote(uic: int, asset_type: str) -> Quote` from `trade/v1/infoprices` (bid, ask, market state; must NOT return 1.0 when closed, unlike `get_price`). Direction derived from the sign of `Amount`; `exchange="saxo"`
- [x] T006 [P] Add `get_net_positions`, `get_open_orders` (models) and `get_quote` to `client/mock_saxo_client.py` with fixtures: account `MOCK-CFD` holding one long `GER40.I` (entry 24150, current 24238, stop 24090 → eligible) and one short `US100.I` (entry 21020, stop 21018 → protected)
- [x] T007 [P] Tests for T005 in `tests/client/test_saxo_client.py`: parsing of `tests/services/files/saxo_netpositions_cfd.json` into `DerivativePosition` (long and short), net-position and position queries include `AccountKey`/`ClientKey` and the field groups (open orders use the account-wide `orders/me`, filtered by `account_key` in the service), malformed open orders are skipped, `get_quote` returns bid/ask when `MarketState` is `Closed`

**Checkpoint**: domain models and read-side client methods exist and are tested.

---

## Phase 3: User Story 1 — See open derivatives positions from anywhere (P1) 🎯 MVP

**Goal**: The top bar shows count + total P&L; the dropdown lists each position with entry, current, P&L, stop(s), BE price and status.

**Independent Test**: With two CFD positions on SIM, every page shows `● 2 positions` and the list matches the Saxo platform; positions from other accounts are absent.

### Tests for User Story 1

- [x] T008 [P] [US1] Unit tests for pure rules in `tests/services/test_break_even_service.py`: `compute_break_even_price` (long: entry+offset rounded up to tick; short: entry−offset rounded down; offset 0 = entry), `select_protective_stops` (status `OrderStatus.WORKING` only — the `NotWorking` child stop 5004 of the fixture is excluded —, same uic+asset type, opposite side, `OpenOrderType` in {Stop, StopIfTraded, StopLimit}, trailing stops excluded), `select_take_profit` (exactly one working Limit, closing side, same size; none when zero or several), `compute_status` (not_eligible "several stops: manage manually" when more than one stop; not_eligible "stop size (2) differs from position size (3)" when the single stop's size differs — both directions; protected when the single stop is at/beyond BE; eligible when long bid > BE / short ask < BE; not_eligible with reason `price not beyond break-even (<be>)`; long at 24151 with entry 24150 and offset 2 is not_eligible)
- [x] T009 [P] [US1] Router tests in `tests/api/routers/test_positions.py` for `GET /api/positions/derivatives` (override `get_saxo_client` with `MagicMock(spec=SaxoClient)` as in `tests/api/routers/test_fund.py`): 200 with positions and `total_pnl`; 200 with empty list; 503 when `derivatives_account_id` missing; 503 when the id matches no account; 400 on `SaxoException`; only positions from the configured account are queried

### Implementation for User Story 1

- [x] T010 [US1] Create `services/break_even_service.py` with pure functions `compute_break_even_price(position, offset, tick_size)`, `select_protective_stops(position, open_orders) -> List[ProtectiveStop]`, `compute_status(position, break_even_price, closing_price) -> Tuple[BreakEvenStatus, Optional[str]]`, and class `BreakEvenService(client: SaxoClient, configuration: Configuration)` with `get_derivatives_account() -> Tuple[str, Account, str]` (account id, account, currency) (resolves `derivatives_account_id` via `get_accounts()` + `get_account()`; raises a new `DerivativesAccountNotConfigured` exception from `utils/exception.py` when missing/not found) and `list_positions() -> Tuple[str, Account, str, List[PositionRow]]` (`PositionRow` per data-model.md) (net positions + stops from open orders + tick size via `get_asset_detail` + status from the position's closing-side `CurrentPrice`). Make T008 pass
- [x] T011 [P] [US1] Create Pydantic models `DerivativePositionResponse`, `DerivativePositionsResponse` in `api/models/positions.py` with the exact fields of `contracts/positions-api.md` (GET section; `creates_standalone_stop` computed by the service: no protective stop and no take-profit)
- [x] T012 [US1] Create `api/routers/positions.py` (`APIRouter(prefix="/api/positions", tags=["positions"])`) with `GET /derivatives`; map `DerivativesAccountNotConfigured` → 503, `SaxoException` → 400, other → 500 (same style as `api/routers/fund.py`). Add `get_break_even_service` to `api/dependencies.py` and include the router in `api/main.py`. Make T009 pass
- [x] T013 [P] [US1] Add TypeScript interfaces `DerivativePosition`, `DerivativePositionsResponse` (field names identical to T011) and `positionsService.getDerivativePositions()` to `frontend/src/services/api.ts`
- [x] T014 [P] [US1] Create `frontend/src/components/PositionsPanel.tsx` + `.css`: props `positions`, `currency`, `onSelectAsset(position)`, `onBreakEven(position)`, `pendingIds`, `rowMessages`; table columns Instrument, Dir. (LONG/SHORT), Size, Entry, Last, P&L (pts + currency, green/red), Stop (prices or "No stop"), action cell (US2 fills it — render status badge only for now); empty state "No open position"; scrollable when long; dark theme colours from `Navigation.css`
- [x] T015 [US1] Create `frontend/src/components/PositionsBadge.tsx` + `.css`: fixed-size pill `● N positions  ±P&L ▾` (grey "No position" when empty, "Positions unavailable" with the error as title when loading failed, never stale figures); toggles `PositionsPanel` in an absolutely positioned dropdown under the 60 px bar (z-index > 200); closes on outside click and Escape
- [x] T016 [US1] Wire `PositionsBadge` into `frontend/src/components/Navigation.tsx` between `nav-indexes` and `nav-search`: fetch via `positionsService.getDerivativePositions()` on mount and every 60 s while the document is visible (NOT gated by `isMarketOpen`), with its own error state so index cards keep working when positions fail

**Checkpoint**: US1 fully usable read-only.

> Implementation notes (US1):
> - The list computes the status from `NetPositionView.CurrentPrice`, which Saxo reports on the closing side (Bid for a long, Ask for a short), instead of one quote call per position on every refresh. `get_quote` is reserved for the re-validation at click time (US2, FR-009).
> - `SaxoClient.get_asset_detail` is now cached per (Uic, AssetType) for the process lifetime (instrument details are static), since each refresh needs the tick size of every position. This also benefits its existing callers.
> - `PositionsPanel` only takes the props US1 needs (`positions`, `currency`, `updatedAt`); `onBreakEven`/`pendingIds`/`rowMessages` (US2) and `onSelectAsset` (US3) are added with their stories. The BE column shows the status as a badge (`BE ready`, `✓BE`, `—` with the reason as tooltip) until US2 turns `BE ready` into the button.

---

## Phase 4: User Story 2 — Move a position's stop to break-even in one click (P1) 🎯 MVP

> Decisions 2026-12-06 (spec Clarifications, research §4): related orders are impossible under real-time netting, so a created stop is paired as OCO with the take-profit when there is one, otherwise standalone. Orphan standalone stops: option A — no cleanup, UI warning (FR-007c).

**Goal**: The `BE` button modifies the single stop (or creates an OCO or standalone stop) at the BE price, with re-validation, pending state and per-row outcome.

**Independent Test**: On SIM, long GER40 with a stop below entry, price above entry+2 → click `BE` → same order id now at entry+2 (tick-rounded) and the row shows `✓BE`.

### Tests for User Story 2

- [x] T017 [P] [US2] Tests in `tests/services/test_break_even_service.py` for `BreakEvenService.apply_break_even`: moves the single stop to BE (never loosens one already beyond; keeps its size and duration); `StopLimit` limit shifted by the same delta; when no stop exists: with one working take-profit (Limit, closing side, same size) cancels it and places TP + stop as OCO, re-placing the original TP if the OCO fails; TP cancel failure → nothing placed, `BreakEvenRejected`; OCO and TP re-place both fail → `BreakEvenRejected` with a message naming the lost take-profit and its price, logged at error level; without take-profit places a standalone `StopIfTraded` for the full size, closing side, and the result has `standalone_stop_created = True`; refuses (`BreakEvenNotAllowed`) when already protected, several stops, stop size ≠ position size, or fresh quote not beyond BE; `PositionNotFound` when closed; broker rejection of the PATCH/POST → `BreakEvenRejected(reason)`; a second concurrent call for the same `net_position_id` raises `BreakEvenInProgress`; one log line per call with instrument, account, previous/new stop and outcome, plus the new take-profit order id in the OCO path; the eligibility checks (stop count, stop size, price) are re-run on freshly read orders, not on the GET data
- [x] T018 [P] [US2] Tests in `tests/client/test_saxo_client.py` for `modify_order_price` (PATCH `trade/v2/orders` body per research §3), `set_stop_order` (POST standalone stop), `set_oco_stop_and_limit` (POST top-level `Orders: [limit, stop]`) and `cancel_orders` (DELETE `trade/v2/orders/{id1,id2}?AccountKey=`; per-order `ErrorInfo` reported)
- [x] T019 [P] [US2] Router tests in `tests/api/routers/test_positions.py` for `POST /api/positions/derivatives/{id}/break-even`: 200 success (moved / created), 404 closed, 409 already protected, 409 price not beyond BE, 409 several stops, 409 stop size differs, 409 in progress, 400 broker rejection, 400 take-profit lost (detail names the price), 503 not configured

### Implementation for User Story 2

- [x] T020 [US2] Add to `client/saxo_client.py`: `modify_order_price(account, position: DerivativePosition, stop: ProtectiveStop, new_price, new_limit_price=None)` (PATCH with all relevant fields per research §3; `OrderDuration` copied from `stop.duration_type`/`stop.expiration`, never forced; use `_check_order_response`), `set_stop_order(account, uic, asset_type, direction: Direction, amount, price)` (standalone `OpenOrderType.STOP_IF_TRADED`, GoodTillCancel), `set_oco_stop_and_limit(account, uic, asset_type, direction, amount, stop_price, limit_price, limit_duration)` and `cancel_orders(account, order_ids) -> Dict[str, Optional[str]]` (order id → error or None). The existing `set_oco_order` (stock `Order`-based) is left untouched. Mirror them in `client/mock_saxo_client.py`. Make T018 pass
- [x] T021 [US2] Implement `BreakEvenService.apply_break_even(net_position_id) -> BreakEvenResult` in `services/break_even_service.py`: per-id `asyncio.Lock` registry (module-level dict; the TP cancel and the OCO placement run inside the same lock), re-read net position + open orders + tick + fresh quote, re-validate everything on the fresh data (FR-009: still open, stop count ≤ 1, stop size = position size, price beyond BE), patch the single stop or create it per research §4 (OCO with take-profit / standalone), log via `Logger` (FR-015). New exceptions `PositionNotFound`, `BreakEvenNotAllowed(reason)`, `BreakEvenInProgress`, `BreakEvenRejected(reason)` in `utils/exception.py`. Make T017 pass
- [x] T022 [US2] Add `BreakEvenResultResponse` (with nested `stop`) to `api/models/positions.py` and the `POST /derivatives/{net_position_id}/break-even` route to `api/routers/positions.py` with the status mapping of `contracts/positions-api.md`. Make T019 pass
- [x] T023 [P] [US2] Add `BreakEvenResult`/`StopChange` interfaces and `positionsService.moveToBreakEven(netPositionId)` to `frontend/src/services/api.ts`
- [x] T024 [US2] In `frontend/src/components/PositionsPanel.tsx` render the action cell: `BE` button when `status === 'eligible'`; disabled button with `status_reason` as tooltip when `not_eligible`; when `creates_standalone_stop` is true, the `BE` tooltip warns "Creates a standalone stop: cancel it manually if you close the position by another order" (FR-007c) and the success message repeats it; `✓BE` badge when `protected`; spinner and disabled while the id is in `pendingIds`; row message (green on success, red with the reason on error) from `rowMessages`
- [x] T025 [US2] In `frontend/src/components/Navigation.tsx` (or `PositionsBadge.tsx` if state lives there) implement `onBreakEven`: add id to pending set, call `moveToBreakEven`, store the success or `detail` message per row (the FR-007c warning is driven by the POST result's `standalone_stop_created`, never by the GET flag, which may be stale), remove from pending, refetch positions immediately. No confirmation dialog

**Checkpoint**: MVP complete — US1 + US2 usable end-to-end.

> Implementation notes (US2/US3):
> - The client adds `set_limit_order` (used to re-place the original take-profit when the OCO fails) next to `set_stop_order`; both share one order builder with `set_oco_stop_and_limit`. `modify_order_price` sends `ManualOrder: true`, required by Saxo on every order change.
> - The per-position lock registry is module-level because the service is built per request. The lock check and acquisition happen without an `await` in between, so a second click is refused immediately with 409. The lock is per process: the API must run as a single uvicorn worker for it to hold (the current deployment); the frontend also ignores a second click while a call is in flight.
> - After an OCO failure the original take-profit is re-placed only on a definite Saxo rejection (4xx/401 with an error body). An ambiguous failure re-places nothing and asks to check the orders: a timeout or transport error, an empty body, and `OrderOutcomeUnknown`, which `_check_order_response` raises for any 5xx (even with `ErrorInfo`) and for a 2xx whose body cannot be read. This way two take-profits cannot coexist because of a misread failure.
> - The PATCH sends every field of the order (`Uic`, `BuySell`, `Amount` included), as Saxo requires; `ProtectiveStop` carries the order's `direction` for that.
> - Every call logs the refusal or failure at warning level, the change at info level, and a lost take-profit at error level.
> - The pending set and row messages live in `PositionsBadge`; `Navigation` exposes its `loadPositions` (stale-response guard kept) as `onRefresh`, called after every BE call. The dropdown receives focus when it opens (dialog semantics).
> - An eligible `BE` button that would create a standalone stop is amber, with the FR-007c warning in its tooltip.

---

## Phase 5: User Story 3 — Jump from a position to its asset page (P3)

**Goal**: Clicking the instrument name opens the asset detail page.

**Independent Test**: Click "Germany 40" in the panel → `/asset/GER40.I?exchange=saxo` opens and the panel closes.

- [x] T026 [US3] In `frontend/src/components/PositionsBadge.tsx`, implement `onSelectAsset`: `navigate(\`/asset/${encodeURIComponent(position.symbol)}?exchange=${position.exchange}\`, { state: { description: position.description } })` (same pattern as `IndexCard.tsx`) and close the dropdown; render the instrument name as a link-styled button in `PositionsPanel.tsx`

---

## Phase 6: Polish & Cross-Cutting

- [x] T027 Run `poetry run black . && poetry run isort . && poetry run mypy . && poetry run flake8` and `poetry run pytest`; fix findings
- [x] T028 [P] Run `cd frontend && npm run lint && npm run build`; fix findings
- [ ] T029 Execute the manual SIM validation in `specs/031-positions-break-even/quickstart.md` (steps 1–7) and tick the spec's success criteria SC-001..SC-005
- [x] T030 [P] Document the two new config keys in `README.md` (configuration section)

---

## Dependencies & Execution Order

- **Setup (T001–T002)** → **Foundational (T003–T007)** → **US1 (T008–T016)** → **US2 (T017–T025)** → **US3 (T026)** → **Polish (T027–T030)**
- US2 depends on US1's service (`list_positions`, stop selection, status) and on the panel component.
- US3 depends only on US1's panel; it can be done in parallel with US2.
- Within each story: tests first (they fail), then models → service → router → frontend service → components.

### Parallel Opportunities

- T003, T004, T006 in parallel (different files); T007 once T005 is done.
- US1: T008 ∥ T009 ∥ T011 ∥ T013 ∥ T014; then T010 → T012; T015 → T016.
- US2: T017 ∥ T018 ∥ T019 ∥ T023; then T020 → T021 → T022; T024 → T025.

## Parallel Example: User Story 1

```text
T008 tests/services/test_break_even_service.py   (pure rules)
T009 tests/api/routers/test_positions.py          (GET contract)
T011 api/models/positions.py
T013 frontend/src/services/api.ts
T014 frontend/src/components/PositionsPanel.tsx
```

## Implementation Strategy

1. **MVP = US1 + US2** (both P1): ship read-only list first (deployable on its own after T016), then the BE action.
2. US3 is a small follow-up.
3. Validate on SIM (T029) before setting `derivatives_account_id` in `prod_config.yml`.

## Notes

- Never use `assert` in production code; raise explicit exceptions.
- Use enums (`Direction`, `AssetType`, `OpenOrderType`, `BreakEvenStatus`, `OrderStatus`) — no string literals.
- No inline comments explaining obvious code.
- Commit after each phase with conventional commits (`feat:`, `test:`).
