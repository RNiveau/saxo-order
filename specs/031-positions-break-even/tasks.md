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

- [x] T003 [P] Add enums `BreakEvenStatus` (`PROTECTED="protected"`, `ELIGIBLE="eligible"`, `NOT_ELIGIBLE="not_eligible"`), `BreakEvenOutcome` (`SUCCESS="success"`, `PARTIAL="partial"`, `REJECTED="rejected"`) and `OpenOrderType` (`STOP="Stop"`, `STOP_IF_TRADED="StopIfTraded"`, `STOP_LIMIT="StopLimit"`) to `model/enum.py` using `EnumWithGetValue`, and export them from `model/__init__.py`
- [x] T004 [P] Create `model/position.py` with dataclasses `Quote`, `ProtectiveStop`, `DerivativePosition`, `StopChange`, `BreakEvenResult` exactly as described in `specs/031-positions-break-even/data-model.md`; export from `model/__init__.py`
- [x] T005 Add to `client/saxo_client.py` (returning models from `model/position.py`, never raw JSON): `get_net_positions(account: Account) -> List[DerivativePosition]` (stops left empty), `get_open_orders() -> List[OpenOrder]` — the existing method (also used by the available-funds validation) now returns models with `account_key`, `Status`, `Duration`, `ExternalReference`, skips orders without `Price` and follows `__next`; `saxo_order/service.py::get_account_open_orders` adapted, and `get_quote(uic: int, asset_type: str) -> Quote` from `trade/v1/infoprices` (bid, ask, market state; must NOT return 1.0 when closed, unlike `get_price`). Direction derived from the sign of `Amount`; `exchange="saxo"`
- [x] T006 [P] Add the same three methods to `client/mock_saxo_client.py` with fixtures: account `MOCK-CFD` holding one long `GER40.I` (entry 24150, current 24238, stop 24090 → eligible) and one short `US100.I` (entry 21020, stop 21018 → protected)
- [x] T007 [P] Tests for T005 in `tests/client/test_saxo_client.py`: parsing of `tests/services/files/saxo_netpositions_cfd.json` into `DerivativePosition` (long and short), query params include `AccountKey`/`ClientKey` and the field groups, `get_quote` returns bid/ask when `MarketState` is `Closed`

**Checkpoint**: domain models and read-side client methods exist and are tested.

---

## Phase 3: User Story 1 — See open derivatives positions from anywhere (P1) 🎯 MVP

**Goal**: The top bar shows count + total P&L; the dropdown lists each position with entry, current, P&L, stop(s), BE price and status.

**Independent Test**: With two CFD positions on SIM, every page shows `● 2 positions` and the list matches the Saxo platform; positions from other accounts are absent.

### Tests for User Story 1

- [ ] T008 [P] [US1] Unit tests for pure rules in `tests/services/test_break_even_service.py`: `compute_break_even_price` (long: entry+offset rounded up to tick; short: entry−offset rounded down; offset 0 = entry), `select_protective_stops` (status `OrderStatus.WORKING` only — the `NotWorking` child stop 5004 of the fixture is excluded —, same uic+asset type, opposite side, `OpenOrderType` in {Stop, StopIfTraded, StopLimit}, trailing stops excluded), `compute_status` (protected when all stops at/beyond BE; eligible when long bid > BE / short ask < BE; not_eligible with reason `price not beyond break-even (<be>)`; long at 24151 with entry 24150 and offset 2 is not_eligible)
- [ ] T009 [P] [US1] Router tests in `tests/api/routers/test_positions.py` for `GET /api/positions/derivatives` (override `get_saxo_client` with `MagicMock(spec=SaxoClient)` as in `tests/api/routers/test_fund.py`): 200 with positions and `total_pnl`; 200 with empty list; 503 when `derivatives_account_id` missing; 503 when the id matches no account; 400 on `SaxoException`; only positions from the configured account are queried

### Implementation for User Story 1

- [ ] T010 [US1] Create `services/break_even_service.py` with pure functions `compute_break_even_price(position, offset, tick_size)`, `select_protective_stops(position, open_orders) -> List[ProtectiveStop]`, `compute_status(position, break_even_price, quote) -> Tuple[BreakEvenStatus, Optional[str]]`, and class `BreakEvenService(client: SaxoClient, configuration: Configuration)` with `get_derivatives_account() -> Account` (resolves `derivatives_account_id` via `get_accounts()` + `get_account()`; raises a new `DerivativesAccountNotConfigured` exception from `utils/exception.py` when missing/not found) and `list_positions() -> Tuple[Account, List[PositionRow]]` (`PositionRow` per data-model.md) (net positions + stops from open orders + tick size via `get_asset_detail` + quote + status). Make T008 pass
- [ ] T011 [P] [US1] Create Pydantic models `DerivativePositionResponse`, `DerivativePositionsResponse` in `api/models/positions.py` with the exact fields of `contracts/positions-api.md` (GET section)
- [ ] T012 [US1] Create `api/routers/positions.py` (`APIRouter(prefix="/api/positions", tags=["positions"])`) with `GET /derivatives`; map `DerivativesAccountNotConfigured` → 503, `SaxoException` → 400, other → 500 (same style as `api/routers/fund.py`). Add `get_break_even_service` to `api/dependencies.py` and include the router in `api/main.py`. Make T009 pass
- [ ] T013 [P] [US1] Add TypeScript interfaces `DerivativePosition`, `DerivativePositionsResponse` (field names identical to T011) and `positionsService.getDerivativePositions()` to `frontend/src/services/api.ts`
- [ ] T014 [P] [US1] Create `frontend/src/components/PositionsPanel.tsx` + `.css`: props `positions`, `currency`, `onSelectAsset(position)`, `onBreakEven(position)`, `pendingIds`, `rowMessages`; table columns Instrument, Dir. (LONG/SHORT), Size, Entry, Last, P&L (pts + currency, green/red), Stop (prices or "No stop"), action cell (US2 fills it — render status badge only for now); empty state "No open position"; scrollable when long; dark theme colours from `Navigation.css`
- [ ] T015 [US1] Create `frontend/src/components/PositionsBadge.tsx` + `.css`: fixed-size pill `● N positions  ±P&L ▾` (grey "No position" when empty, "Positions unavailable" with the error as title when loading failed, never stale figures); toggles `PositionsPanel` in an absolutely positioned dropdown under the 60 px bar (z-index > 200); closes on outside click and Escape
- [ ] T016 [US1] Wire `PositionsBadge` into `frontend/src/components/Navigation.tsx` between `nav-indexes` and `nav-search`: fetch via `positionsService.getDerivativePositions()` on mount and every 60 s while the document is visible (NOT gated by `isMarketOpen`), with its own error state so index cards keep working when positions fail

**Checkpoint**: US1 fully usable read-only.

---

## Phase 4: User Story 2 — Move a position's stop to break-even in one click (P1) 🎯 MVP

> Decision 2026-12-06: "B + OCO" (spec Clarifications, research §4). Related orders are impossible under real-time netting, so a created stop is paired as OCO with the take-profit when there is one, otherwise standalone, tagged `be:{Uic}:{AssetType}:{side}` and covered by the orphan cleanup (T031–T034).

**Goal**: The `BE` button modifies existing stops (or creates a tagged or OCO stop) at the BE price, with re-validation, pending state and per-row outcome.

**Independent Test**: On SIM, long GER40 with a stop below entry, price above entry+2 → click `BE` → same order id now at entry+2 (tick-rounded) and the row shows `✓BE`.

### Tests for User Story 2

- [ ] T017 [P] [US2] Tests in `tests/services/test_break_even_service.py` for `BreakEvenService.apply_break_even`: modifies only stops behind BE (never loosens one already beyond); `StopLimit` limit shifted by the same delta; when no stop exists: with one working take-profit (Limit, closing side, same size) cancels it and places TP + stop as OCO, re-placing the original TP if the OCO fails; without take-profit places a standalone `StopIfTraded` for the full size, closing side; every created stop carries `ExternalReference` `be:{Uic}:{AssetType}:{side}`; refuses when position closed (`PositionNotFound`), already protected, or fresh quote not beyond BE; `partial` outcome when one PATCH fails and another succeeds; `rejected` when all fail; a second concurrent call for the same `net_position_id` raises `BreakEvenInProgress`; one log line per call with instrument, account, previous/new stops and outcome
- [ ] T018 [P] [US2] Tests in `tests/client/test_saxo_client.py` for `modify_order_price` (PATCH `trade/v2/orders` body per research §3), `set_stop_order` (POST, `ExternalReference`), `set_oco_stop_and_limit` (POST top-level `Orders: [limit, stop]`, both with `ExternalReference`) and `cancel_orders` (DELETE `trade/v2/orders/{id1,id2}?AccountKey=`; per-order `ErrorInfo` reported)
- [ ] T019 [P] [US2] Router tests in `tests/api/routers/test_positions.py` for `POST /api/positions/derivatives/{id}/break-even`: 200 success, 200 partial, 404 closed, 409 already protected, 409 price not beyond BE, 409 in progress, 400 all rejected, 503 not configured

### Implementation for User Story 2

- [ ] T020 [US2] Add to `client/saxo_client.py`: `modify_order_price(account, position: DerivativePosition, stop: ProtectiveStop, new_price, new_limit_price=None)` (PATCH with all relevant fields per research §3; `OrderDuration` copied from `stop.duration_type`/`stop.expiration`, never forced; use `_check_order_response`), `set_stop_order(account, uic, asset_type, direction: Direction, amount, price, external_reference)` (standalone `OpenOrderType.STOP_IF_TRADED`, GoodTillCancel), `set_oco_stop_and_limit(account, uic, asset_type, direction, amount, stop_price, limit_price, limit_duration, external_reference)` and `cancel_orders(account, order_ids) -> Dict[str, Optional[str]]` (order id → error or None). The existing `set_oco_order` (stock `Order`-based) is left untouched. Mirror them in `client/mock_saxo_client.py`. Make T018 pass
- [ ] T021 [US2] Implement `BreakEvenService.apply_break_even(net_position_id) -> BreakEvenResult` in `services/break_even_service.py`: per-id `asyncio.Lock` registry (module-level dict), re-read net position + stops + tick + fresh quote, validate (FR-009), patch stops behind BE or create the stop per research §4 (OCO with take-profit / standalone tagged), aggregate outcome, log via `Logger` (FR-015). New exceptions `PositionNotFound`, `BreakEvenNotAllowed(reason)`, `BreakEvenInProgress` in `utils/exception.py`. Make T017 pass
- [ ] T022 [US2] Add `BreakEvenResultResponse` / `StopChangeResponse` to `api/models/positions.py` and the `POST /derivatives/{net_position_id}/break-even` route to `api/routers/positions.py` with the status mapping of `contracts/positions-api.md`. Make T019 pass
- [ ] T023 [P] [US2] Add `BreakEvenResult`/`StopChange` interfaces and `positionsService.moveToBreakEven(netPositionId)` to `frontend/src/services/api.ts`
- [ ] T024 [US2] In `frontend/src/components/PositionsPanel.tsx` render the action cell: `BE` button when `status === 'eligible'`; disabled button with `status_reason` as tooltip when `not_eligible`; `✓BE` badge when `protected`; spinner and disabled while the id is in `pendingIds`; row message (green on success, amber on partial with failed order ids, red with broker reason on error) from `rowMessages`
- [ ] T025 [US2] In `frontend/src/components/Navigation.tsx` (or `PositionsBadge.tsx` if state lives there) implement `onBreakEven`: add id to pending set, call `moveToBreakEven`, store the outcome/`detail` message per row, remove from pending, refetch positions immediately. No confirmation dialog

### Orphan stop cleanup (FR-016)

- [ ] T031 [P] [US2] Tests in `tests/services/test_break_even_service.py` for `cleanup_orphan_stops(account)`: cancels working `be:`-tagged orders whose instrument has no open net position or whose net position is now on the same side as the stop; never cancels untagged orders (entry `StopIfTraded` included) nor orders of other accounts; returns the cancelled ids; logs one line per cancellation; a `cancel_orders` error is logged and does not raise
- [ ] T032 [US2] Implement `BreakEvenService.cleanup_orphan_stops(account) -> List[str]` in `services/break_even_service.py` (tag prefix and format as module constants), and call it at the start of `list_positions()`; add `cancelled_orphan_stops` to `DerivativePositionsResponse` in `api/models/positions.py` (contract GET). Make T031 pass
- [ ] T033 [US2] Create `saxo_order/commands/orphan_stops.py` with `async def execute_orphan_stops(config_file: str)` (builds `SaxoClient` + `BreakEvenService`, no-op with a log when `derivatives_account_id` is not configured) and add the `"orphan_stops"` case to `lambda_function.py`; test in `tests/saxo_order/commands/test_orphan_stops.py`
- [ ] T034 [US2] Declare the `orphan_stops` Lambda and its schedule `cron(0/5 2-21 ? * 2-6 *)` (Europe/Paris) in `pulumi/scheduler.py` / `pulumi/__main__.py`, following `workflows_schedule`, and add it to the scheduler role policy

**Checkpoint**: MVP complete — US1 + US2 usable end-to-end.

---

## Phase 5: User Story 3 — Jump from a position to its asset page (P3)

**Goal**: Clicking the instrument name opens the asset detail page.

**Independent Test**: Click "Germany 40" in the panel → `/asset/GER40.I?exchange=saxo` opens and the panel closes.

- [ ] T026 [US3] In `frontend/src/components/PositionsBadge.tsx`, implement `onSelectAsset`: `navigate(\`/asset/${encodeURIComponent(position.symbol)}?exchange=${position.exchange}\`, { state: { description: position.description } })` (same pattern as `IndexCard.tsx`) and close the dropdown; render the instrument name as a link-styled button in `PositionsPanel.tsx`

---

## Phase 6: Polish & Cross-Cutting

- [ ] T027 Run `poetry run black . && poetry run isort . && poetry run mypy . && poetry run flake8` and `poetry run pytest`; fix findings
- [ ] T028 [P] Run `cd frontend && npm run lint && npm run build`; fix findings
- [ ] T029 Execute the manual SIM validation in `specs/031-positions-break-even/quickstart.md` (steps 1–7) and tick the spec's success criteria SC-001..SC-005
- [ ] T030 [P] Document the two new config keys in `README.md` (configuration section)

---

## Dependencies & Execution Order

- **Setup (T001–T002)** → **Foundational (T003–T007)** → **US1 (T008–T016)** → **US2 (T017–T025, T031–T034)** → **US3 (T026)** → **Polish (T027–T030)**
- US2 depends on US1's service (`list_positions`, stop selection, status) and on the panel component.
- US3 depends only on US1's panel; it can be done in parallel with US2.
- Within each story: tests first (they fail), then models → service → router → frontend service → components.

### Parallel Opportunities

- T003, T004, T006 in parallel (different files); T007 once T005 is done.
- US1: T008 ∥ T009 ∥ T011 ∥ T013 ∥ T014; then T010 → T012; T015 → T016.
- US2: T017 ∥ T018 ∥ T019 ∥ T023 ∥ T031; then T020 → T021 → T022; T020 → T032 → T033 → T034; T024 → T025.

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
- Use enums (`Direction`, `AssetType`, `OpenOrderType`, `BreakEvenStatus`, `BreakEvenOutcome`) — no string literals.
- No inline comments explaining obvious code.
- Commit after each phase with conventional commits (`feat:`, `test:`).
