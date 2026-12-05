# Feature Specification: Derivatives Positions in Top Bar with One-Click Break-Even

**Feature Branch**: `031-positions-break-even`
**Created**: 2026-12-05
**Status**: Draft
**Input**: User description: "Top navigation bar: list the open positions of the Saxo derivatives portfolio (CFD account) and allow moving each position's stop-loss to break-even (entry price) with a single click."

## Clarifications

### Session 2026-12-05

- **Q**: How is "the derivatives portfolio" identified? → **A**: By an explicit Saxo account identifier set in the application configuration. No inference from asset types.
- **Q**: What is the break-even price? → **A**: The (size-weighted average) entry price shifted by a configurable offset in points in the profitable direction, default **2 points** (entry + 2 for a long, entry − 2 for a short), to cover spread and costs.
- **Q**: What happens when the position has no protective stop? → **A**: A new stop order is created at the break-even price for the full position size, in the closing direction.

### Session 2026-12-06

- **Q**: Saxo forbids orders related to a position under real-time netting, so a created stop is standalone and survives the position's closure. How is that handled? → **A**: If the position has a working take-profit (limit) order, that order is replaced by an OCO pair (same take-profit + the break-even stop), so whichever fills cancels the other. Otherwise a standalone stop is created.
- **Q**: Should a "BE" click handle several stops, or stops not matching the position size? → **A**: No. Only positions with zero or one stop of the position's exact size are eligible; otherwise the action is disabled with the reason. This keeps one click = one stop change, success or rejection, never a partial outcome.
- **Q**: Should standalone stops left behind after a position is closed (orphans) be cleaned up automatically? → **A**: No (option A). The residual risk is accepted and made visible to the trader: the UI warns, before and after the action, that a standalone stop is not cancelled when the position is closed by another order.

## Context

The trader runs intraday and swing trades on index and futures CFDs held in a dedicated Saxo derivatives account. Once a trade has moved far enough in their favour, the trader's routine is to move the protective stop to the entry price ("break-even", BE) so the trade can no longer lose. Today this means leaving the application, opening the broker platform, finding the position, finding its stop order and editing the price by hand — slow at exactly the moment the market is moving.

This feature makes the open derivatives positions permanently visible from the application's top bar and turns "move my stop to break-even" into a single click.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - See open derivatives positions from anywhere (Priority: P1)

Whatever page the trader is on, the top bar shows a compact summary of the derivatives account: how many positions are open and their combined unrealised P&L. Opening the summary reveals one row per position with the instrument, direction, size, entry price, current price, unrealised P&L and the current protective stop (or the fact that there is none).

**Why this priority**: Visibility is the prerequisite for the break-even action and is valuable on its own — the trader no longer needs the broker platform open to monitor running trades.

**Independent Test**: With two CFD positions open in the derivatives account (one long, one short), load any page of the application and verify the top bar shows "2 positions" with the correct combined P&L, and that the expanded list matches the broker platform line by line.

**Acceptance Scenarios**:

1. **Given** the derivatives account holds open positions, **When** any page is displayed, **Then** the top bar shows the number of open positions and their combined unrealised P&L, coloured green when positive and red when negative.
2. **Given** the summary is displayed, **When** the trader opens it, **Then** each position is listed with instrument name, direction (Long/Short), size, entry price, current price, unrealised P&L (in points and in account currency) and current stop price (or "No stop").
3. **Given** the derivatives account holds no open position, **When** any page is displayed, **Then** the top bar shows a neutral "No position" state and opening it shows an empty-state message.
4. **Given** positions exist in other accounts (e.g. the long-term stock account), **When** the summary is displayed, **Then** only the derivatives account's positions are listed.
5. **Given** the page stays open, **When** prices move or positions are opened/closed on the broker side, **Then** the summary reflects it within one refresh cycle without a manual reload.

---

### User Story 2 - Move a position's stop to break-even in one click (Priority: P1)

On a position that is in profit, the trader clicks the "BE" button on its row. The position's protective stop is moved to the position's entry price. The row immediately shows the new stop and a "BE" badge confirming the position is now protected at entry.

**Why this priority**: This is the core value the trader asked for; it ships together with Story 1 as the MVP.

**Independent Test**: Open a long CFD position with a stop below entry, wait until price is above entry, click "BE", and verify on the broker platform that the stop order's price now equals entry + 2 points.

**Acceptance Scenarios**:

1. **Given** a long position in profit with a stop below entry, **When** the trader clicks "BE", **Then** the stop price is set to the break-even price (entry + offset) and the row shows the updated stop with a "BE" badge.
2. **Given** a short position in profit with a stop above entry, **When** the trader clicks "BE", **Then** the stop price is set to the break-even price (entry − offset).
3. **Given** a position whose stop is already at (or beyond, in the profitable direction) the break-even price, **When** the list is displayed, **Then** the "BE" button is replaced by a "BE" badge and no action is offered — the feature never moves a stop backwards.
4. **Given** a position currently at a loss (current price on the wrong side of the break-even price), **When** the list is displayed, **Then** the "BE" button is disabled with an explanation ("price not beyond break-even" with the break-even price), because such a stop would trigger immediately.
5. **Given** a position with no protective stop order, **When** the trader clicks "BE", **Then** a stop order is created at the break-even price for the full position size in the closing direction — paired as OCO with the position's take-profit order when one exists, otherwise standalone — and the row shows it with a "BE" badge. When the stop is standalone, the row also shows a warning that it must be cancelled manually if the position is closed by another order.
6. **Given** the trader clicks "BE", **When** the request is in progress, **Then** the button shows a pending state and cannot be clicked again until the outcome is known.
7. **Given** the broker rejects the change, **When** the outcome comes back, **Then** the row shows the broker's reason, the displayed stop is unchanged, and the trader can retry.

---

### User Story 3 - Jump from a position to its asset page (Priority: P3)

From a position row, the trader clicks the instrument name to open the existing asset detail page for that instrument.

**Why this priority**: Convenience; reuses an existing page.

**Independent Test**: Click an instrument name in the list and verify the asset detail page of that instrument opens.

**Acceptance Scenarios**:

1. **Given** the positions list is open, **When** the trader clicks an instrument name, **Then** the asset detail page for that instrument opens and the list closes.

---

### Edge Cases

- **Stop size different from the position size** (scaled in from 2 to 3 lots with the stop still for 2, or partially closed from 2 to 1 lot with the stop still for 2 — which would open a reverse position if triggered): the "BE" action is disabled with the reason "stop size (2) differs from position size (3)"; the trader fixes the stop manually.
- **Take-profit filled while the "BE" action replaces it**: if cancelling the take-profit fails, nothing is placed and the position is re-read; the outcome is a rejection with the broker reason.
- **Several stop orders on the same position** (e.g. scaled-out stops): the "BE" action is disabled with the reason "several stops: manage manually". One click is always a single stop change, so the outcome is either success or rejection — never partial.
- **Position scaled in several times** (multiple fills on the same instrument and direction): the break-even price is the size-weighted average entry price of the net position.
- **Price crosses back through entry between display and click**: the action is re-validated against the latest price at execution time and refused with "price no longer beyond entry" rather than placing a stop that triggers immediately.
- **Market closed** (outside the CFD session): positions are still listed with their last known price; the "BE" action remains available if the broker accepts order modifications while closed, otherwise the broker's rejection is shown (Story 2, scenario 7).
- **Broker session expired / authentication failure**: the summary shows an "unavailable" state with the reason instead of stale data presented as current; the rest of the top bar keeps working.
- **Position closed on the broker side between refresh and click**: the action is refused with "position no longer open" and the list refreshes.
- **More positions than fit**: the expanded list scrolls; the top-bar summary stays a fixed size regardless of the number of positions.
- **Derivatives account not configured, or configured identifier not found among the trader's accounts**: the summary shows a configuration error instead of guessing an account.
- **Price beyond entry but not beyond entry + offset** (e.g. long at 24 150, price 24 151, offset 2): the position is *not eligible*; the "BE" button is disabled with "price not beyond break-even (24 152)".

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The top bar MUST display, on every page, a summary of the derivatives account: number of open positions and combined unrealised P&L in the account currency.
- **FR-002**: The system MUST identify the derivatives account by an explicit account identifier set in the application configuration and MUST NOT include positions from any other account.
- **FR-003**: Opening the summary MUST list each open position with: instrument name, direction, size, entry price, current price, unrealised P&L in points and in account currency, current stop price or "No stop", and break-even status.
- **FR-004**: The summary and list MUST refresh automatically at least every 60 seconds while the page is visible, and immediately after a break-even action completes.
- **FR-005**: Each position row MUST offer a single-click "BE" action, with no confirmation dialog, when the position's current price is beyond its break-even price in the profitable direction and its stop is not already at or beyond break-even.
- **FR-006**: The break-even price MUST be the position's (size-weighted average) entry price shifted by a configurable offset in points in the profitable direction: entry + offset for a long, entry − offset for a short. The default offset MUST be 2 points; an offset of 0 MUST mean strict entry price.
- **FR-007**: The "BE" action MUST modify the position's single protective stop order to the break-even price, keeping its size and duration, and MUST NOT move a stop in the unfavourable direction. It is offered only when the position has zero or one protective stop and, if one, its size equals the position size; otherwise it is disabled with the reason ("several stops: manage manually" / "stop size (<s>) differs from position size (<p>)").
- **FR-007b**: When the position has no protective stop order, the "BE" action MUST create one at the break-even price, for the full position size, in the closing direction (sell for a long, buy for a short), valid until cancelled. If the position has exactly one working take-profit order (limit, closing direction, same size), the take-profit MUST be replaced by an OCO pair made of the same take-profit and the new stop. Otherwise the stop is standalone.
- **FR-007c**: When the "BE" action would create a standalone stop (no stop and no take-profit), the "BE" button tooltip MUST warn that the created stop is not cancelled automatically if the position is closed by another order, and the success message MUST repeat that warning. No automatic cleanup of such stops is performed.
- **FR-008**: The "BE" action MUST be disabled, with a visible reason, when the position is not beyond break-even in the profitable direction.
- **FR-009**: The system MUST re-validate the position on freshly read data at execution time (still open, at most one protective stop, stop size equal to the position size, price still beyond break-even) and refuse the action with a clear reason if validation fails.
- **FR-010**: While a "BE" action is pending, the row MUST show a pending state and MUST prevent a second submission for the same position.
- **FR-011**: The outcome of a "BE" action (success, or rejection with the reason) MUST be shown on the position row. A "BE" action changes exactly one stop (moved, or created), so there is no partial outcome.
- **FR-012**: A position whose stop is already at or beyond break-even MUST show a "BE" badge instead of the action.
- **FR-013**: Clicking an instrument name in the list MUST open that instrument's asset detail page.
- **FR-014**: When position data cannot be retrieved, the summary MUST show an "unavailable" state with the reason and MUST NOT present stale figures as current; the rest of the top bar MUST keep working.
- **FR-015**: Every executed "BE" action MUST be recorded in the application logs with instrument, account, previous stop price, new stop price and outcome.

### Key Entities

- **Derivatives Account**: The broker account holding CFD positions, designated by its identifier in the configuration; the only account in scope.
- **Break-Even Offset**: Configurable number of points added to the entry price in the profitable direction (default 2).
- **Open Position**: A net open exposure on one instrument in the derivatives account — instrument, direction, size, average entry price, current price, unrealised P&L, account currency.
- **Protective Stop**: One or more stop orders closing the position if price moves against it — price and size; linked to exactly one open position.
- **Break-Even Status**: Derived per position — *protected* (stop at or beyond break-even), *eligible* (price beyond break-even, stop not yet moved or absent), *not eligible* (price not beyond break-even).

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: The trader can move a profitable position's stop to break-even in at most 2 clicks from any page (open list + "BE"), in under 5 seconds end-to-end.
- **SC-002**: The positions listed and their figures (size, entry, stop) match the broker platform for 100% of positions in the derivatives account, and 0 positions from other accounts appear.
- **SC-003**: Displayed positions and P&L are never more than 60 seconds old while the page is visible.
- **SC-004**: 0 break-even actions result in a stop placed on the losing side of the current price or moved in the unfavourable direction.
- **SC-005**: 100% of rejected break-even actions show the reason to the trader on the affected row.

## Assumptions

- The derivatives account holds CFD positions only (index and futures CFDs); stocks held in other accounts are out of scope.
- The offset is a single value applied to all instruments (points, not percentage); per-instrument offsets are out of scope.
- A position is shown as a net position per instrument; when built from several fills, its entry price is the size-weighted average entry.
- The trader is the sole user; no permission model beyond the existing application access is needed.
- Moving a stop to break-even modifies the existing stop order rather than cancelling and re-creating it, so the position is never unprotected during the change. Under real-time netting Saxo cannot relate an order to a position: a created stop is either one leg of an OCO with the take-profit, or a standalone stop. A standalone stop is not cancelled when the position is closed by another order (manual close) and could then open a reverse position; this risk is accepted by the owner and surfaced in the UI (FR-007c).
- No confirmation dialog: the user explicitly asked for a single click; safety comes from FR-007/FR-008/FR-009 (never loosen a stop, never place a stop that triggers immediately).
- Take-profit / limit orders of the position are not modified, except in the no-stop case of FR-007b, where the single take-profit is replaced by an identical take-profit paired as OCO with the new stop.
- No new persistence is introduced: positions and orders are read live from the broker.

## Out of Scope

- Opening or closing positions from the top bar.
- Trailing stops or moving a stop to any price other than break-even.
- Positions from Binance, Ouinex or the long-term stock account.
- Push notifications when a position becomes eligible for break-even.
- Automatic cleanup of orphan standalone stops (owner decision 2026-12-06, option A).
