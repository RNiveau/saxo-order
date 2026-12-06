# Feature Specification: Saxo Order Reporting

**Feature Branch**: `020-saxo-reporting`
**Created**: 2026-05-31 (retroactive documentation)
**Updated**: 2026-05-31 (added US5 — auto-suggest signal from selected strategy); 2026-12-05 (added US7 — long-term investment checkbox mirroring the entry into the "Portefeuille investissement" tab)
**Status**: Implemented (US1–US4, US6); US5 pending; US7 pending
**Input**: User description: "we need a retro spec about the saxo reporting feature, (backend + UI)"; update: "auto-select the canonical signal when the user picks a strategy in the create-journal form (Bougie de 9h → Breakout 5m, Intraday → Breakout h1, Congestion → Breakout daily)"; update: "ajoute dans la pop up de report une checkbox pour investissement long terme. Quand elle est cochée, tu remplis également l'onglet 'Portefeuille investissement'. La valeur se rapporte à l'onglet de base, ne duplique pas les valeurs."

## Overview

The Saxo reporting feature lets a trader review the orders that were executed on a Saxo Bank account over a chosen period and selectively persist the resulting positions to a Google Sheets trading journal with risk-management metadata (stop loss, objective, strategy, signal). It is exposed both as an interactive CLI (`k-order get-report`) and as a web UI backed by an HTTP API, and is the original implementation later generalized to support Binance (see `specs/471-binance-reporting/spec.md`).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Review executed Saxo orders for a period (Priority: P1)

As a trader, I want to list every order that was filled on one of my Saxo accounts since a chosen start date so I can audit my recent trading activity in a single view, with prices expressed in both the original currency and EUR.

**Why this priority**: Without this list, the trader has no consolidated view of what was filled on Saxo and cannot reconcile the broker's activity with the trading journal. Every downstream action (journaling, P&L analysis, position management) depends on it.

**Independent Test**: Pick a Saxo account, enter a start date, and verify that all orders filled since that date are listed with date, asset, direction, quantity, price, and EUR conversion. Aggregated counters (total orders, buy/sell volume, fees) match the row-level data.

**Acceptance Scenarios**:

1. **Given** a Saxo account with executed orders since 2025-01-01, **When** the trader requests the report from 2025-01-01, **Then** every executed order is listed in chronological order with date, name, direction, quantity, and execution price.
2. **Given** an order executed in a non-EUR currency (e.g. USD, JPY), **When** the report is displayed, **Then** the price and total are shown both in original currency and converted to EUR using the configured exchange rate.
3. **Given** a warrant/turbo order with an underlying asset, **When** the report is displayed, **Then** the underlying asset's price at execution is also shown.
4. **Given** an account with no executed orders in the period, **When** the trader requests the report, **Then** an explicit "no orders" message is shown instead of an empty table.
5. **Given** multiple Saxo accounts on the user's profile, **When** the trader opens the report, **Then** they can choose which account to report on before fetching the orders.

---

### User Story 2 - Journal a new position to Google Sheets (Priority: P1)

As a trader, after reviewing an opening order in the report, I want to save it as a new position in my Google Sheets trading journal with my stop loss, objective, strategy, and signal so my journal stays in sync with what I actually traded and my risk management is captured at the moment of entry.

**Why this priority**: Capturing entries with stop and objective is the core of the trader's journaling discipline. Without it the report is read-only and the journal must be updated by hand, which is error-prone and skipped under pressure.

**Independent Test**: From a populated report, pick an opening order, enter stop / objective / strategy / signal (and optional comment), confirm; verify a new row appears in the configured Google Sheets with the order data and the risk-management fields populated, prices shown in both original currency and EUR, and computed risk/reward.

**Acceptance Scenarios**:

1. **Given** an opening order in the report, **When** the trader opens the "create" flow and enters stop, objective, strategy, and signal, **Then** a new row is appended to the Google Sheets journal with the order's date, asset, direction, quantity, prices (original + EUR), strategy, signal, stop, objective, and the computed risk/reward.
2. **Given** the create flow, **When** the trader omits strategy or signal, **Then** the journal entry is rejected with a validation error and no row is written.
3. **Given** an order in a currency other than EUR, **When** the journal entry is created, **Then** both the original currency price and the EUR-converted price are persisted on the row.
4. **Given** the order belongs to a stock (not a derivative/crypto), **When** the journal entry is created, **Then** the row includes the regulatory taxes computed from the order's total amount.

---

### User Story 3 - Update an existing journaled position (Priority: P2)

As a trader, I want to update a position that is already in my Google Sheets journal — either to adjust the stop/objective while the position is still open, or to mark it as closed (and indicate whether it was stopped or break-even-stopped) — so the journal reflects the lifecycle of each trade without manual sheet editing.

**Why this priority**: Tracking lifecycle events is essential for accurate P&L and post-trade analysis, but it is less critical than the initial journaling: a missed update degrades historical analytics, while a missed entry loses the trade entirely.

**Independent Test**: From the report, select an order corresponding to an already-journaled position, point at the row in the sheet, choose "adjust" or "close"; verify the targeted row is updated with the new stop/objective or with the closure flags and computed taxes, and that no other row is affected.

**Acceptance Scenarios**:

1. **Given** an open position already in the journal, **When** the trader adjusts the stop and/or objective for a given row, **Then** only that row's stop, objective, and dependent computed fields (e.g. risk/reward) are updated.
2. **Given** a closing order in the report, **When** the trader marks the corresponding journal row as closed, **Then** the row is updated with the closing price, closing date, the "stopped" / "BE-stopped" flags, and the computed taxes.
3. **Given** a closing update on a stock, **When** it is persisted, **Then** the regulatory taxes for the closing leg are computed and written to the journal.
4. **Given** the trader targets a wrong row number, **When** the update is submitted, **Then** the system updates only the targeted row (no implicit row search) — selecting the correct row remains the trader's responsibility.

---

### User Story 4 - Aggregated summary of the period (Priority: P3)

As a trader, while reviewing the report I want to see aggregated statistics for the period (total number of orders, buy vs sell breakdown, total volume in EUR, total fees) so I can get a quick sense of activity without scanning every row.

**Why this priority**: The summary is decision-support: useful but not blocking. The detailed list already covers the audit need.

**Independent Test**: Load a report with a known mix of buys and sells in mixed currencies; verify the summary shows the correct counts, the buy/sell volume split, and a total EUR amount consistent with the per-row EUR conversions.

**Acceptance Scenarios**:

1. **Given** a non-empty report, **When** it is displayed in the UI, **Then** summary cards show total orders, total volume in EUR, total fees, and a buy/sell breakdown.
2. **Given** orders in multiple currencies, **When** the summary is computed, **Then** all monetary aggregates are expressed in EUR using the configured conversion rates.

---

### User Story 5 - Auto-suggest the default signal for a chosen strategy (Priority: P2)

As a trader filling in the "create journal entry" form, when I pick a strategy that has a canonical entry signal, I want the signal field to be pre-filled with that canonical signal so I don't have to re-select it every time, while still being free to override it if my actual entry differed.

**Why this priority**: Several strategies in the trader's playbook have a one-to-one canonical signal (e.g. the 9h-candle strategy is by definition entered on a 5-minute breakout). Auto-filling the matching signal removes a redundant manual step on the most common case, reduces mis-clicks on the long signal list, and keeps the journal more consistent across entries; it is a quality-of-life improvement on top of the already-working create flow (US2), not a correctness requirement.

**Independent Test**: Open the create-journal form, pick each of the three strategies below, and verify the signal dropdown is pre-selected to the mapped value; pick any other strategy and verify the signal field stays at its current value (or empty). For each auto-filled case, change the signal manually and confirm the form keeps the manual choice and submits it.

**Acceptance Scenarios**:

1. **Given** the create-journal form is open with no signal yet chosen, **When** the trader selects strategy "Bougie de 9h", **Then** the signal field is automatically set to "Breakout 5m".
2. **Given** the create-journal form is open with no signal yet chosen, **When** the trader selects strategy "Intraday", **Then** the signal field is automatically set to "Breakout h1".
3. **Given** the create-journal form is open with no signal yet chosen, **When** the trader selects strategy "Congestion", **Then** the signal field is automatically set to "Breakout daily".
4. **Given** a strategy with an auto-filled signal has been selected, **When** the trader manually changes the signal to a different value, **Then** the manual choice is preserved and submitted as the journal entry's signal.
5. **Given** the trader selects a strategy that has no canonical signal mapping (any strategy other than the three above), **When** the strategy changes, **Then** the signal field is not modified by the system.
6. **Given** a strategy with an auto-filled signal has been selected, **When** the trader switches to another strategy that also has an auto-filled signal, **Then** the signal field is updated to the new strategy's canonical signal.

---

### User Story 7 - Flag a new position as a long-term investment (Priority: P2)

As a trader, when I journal a new position that is a long-term investment (e.g. a buy on a monthly zone, a first position on the weekly MM20), I want to tick an "Investissement long terme" checkbox in the create-journal pop-up so that the position also appears in the "Portefeuille investissement" tab of my Google Sheet, without me having to copy the values by hand and without the two tabs ever drifting apart. This option only exists for Saxo accounts.

**Why this priority**: The "Portefeuille investissement" tab is the trader's consolidated view of the long-term portfolio (invested amount vs objective, gains per line). Today it is maintained by hand, which duplicates data already written to the "Liste d’ordre" journal and lets the two tabs diverge. It is an extension of the create flow (US2), not a prerequisite for it.

**Independent Test**: From the report, open the create-journal pop-up on an opening order, tick "Investissement long terme", submit. Verify that (a) the "Liste d’ordre" row is created exactly as in US2, and (b) one new row appears in "Portefeuille investissement" whose cells are all formulas pointing to that "Liste d’ordre" row (no literal value copied). Then close the position through the update flow (US3) on the "Liste d’ordre" row and verify that the exit columns of the "Portefeuille investissement" row fill in by themselves, with no write to that tab. Repeat with the checkbox unticked and verify nothing is written to "Portefeuille investissement".

**Acceptance Scenarios**:

1. **Given** the create-journal pop-up is open on a Saxo account, **When** it is displayed, **Then** an "Investissement long terme" checkbox is shown, unticked by default; on a Binance or Ouinex account the checkbox is not shown.
2. **Given** the checkbox is ticked, **When** the pop-up is displayed, **Then** a "Commentaire long terme" free-text field is shown, distinct from the journal comment.
3. **Given** the checkbox is ticked, **When** the trader submits the create flow, **Then** the "Liste d’ordre" row is created exactly as in US2 **and** one new row is appended to the "Portefeuille investissement" tab.
4. **Given** a "Portefeuille investissement" row was created, **When** it is inspected in the sheet, **Then** cells C→L are formulas referencing the corresponding "Liste d’ordre" row (title, entry date, entry price EUR, entry price in original currency, entry total, exit date, exit price EUR, exit price in original currency, exit total, gain) — no value is duplicated — and cell M holds the long-term comment typed by the trader (own data of this tab, not a copy).
5. **Given** the position is still open, **When** the "Portefeuille investissement" row is displayed, **Then** the exit columns (date de sortie, prix de sortie €/$, total sortie, gain) are empty — not `0`, not an error.
6. **Given** the order is in EUR, **When** the row is displayed, **Then** the "$" price columns are empty.
7. **Given** a long-term position whose "Liste d’ordre" row is later closed through the update flow (US3), **When** the close is persisted, **Then** the "Portefeuille investissement" row shows the exit date, exit prices, exit total and gain automatically, because its formulas read the closing columns of the base row; the update flow does not write to "Portefeuille investissement".
8. **Given** a correction is made later on the "Liste d’ordre" row (by hand or through US3), **When** the "Portefeuille investissement" tab is displayed, **Then** it reflects the corrected values without any action.
9. **Given** the checkbox is unticked, **When** the trader submits the create flow, **Then** nothing is written to "Portefeuille investissement" (US2 behaviour unchanged).
10. **Given** the checkbox is ticked and the "Liste d’ordre" write fails, **When** the error is surfaced, **Then** no row is written to "Portefeuille investissement".

---

### User Story 6 - CLI parity for power users (Priority: P3)

As a power user / script author, I want the same reporting and journaling capabilities available from a CLI command so I can run the workflow from a terminal and keep my pre-existing scripts working.

**Why this priority**: The CLI predates the UI and remains the source of truth for the underlying behavior; preserving it keeps existing workflows intact, but day-to-day use is shifting to the UI.

**Independent Test**: Run the CLI command with a start date, select an account interactively, view the printed orders, optionally answer the interactive prompts to create or update Google Sheets rows; verify the resulting sheet matches what the UI would produce.

**Acceptance Scenarios**:

1. **Given** the CLI command is invoked with a start date, **When** the user selects a Saxo account, **Then** the executed orders since that date are printed with the same fields and EUR conversion as the UI.
2. **Given** the CLI is run with the gsheet-update flag, **When** the user picks an order row and chooses "create", **Then** a new journal row is appended exactly as it would be from the UI flow.
3. **Given** the CLI is run with the gsheet-update flag, **When** the user picks an order row and chooses "update", **Then** they can either adjust the stop/objective or mark the position closed (with stopped / BE-stopped flags), with the same outcome as the UI.

---

### Edge Cases

- **Empty period**: No order matches the date range → the system shows an explicit empty-state message instead of an empty table or an error.
- **Missing currency rate**: An order is in a currency for which no conversion rate is configured → the report still displays the order, falling back to a default rate or omitting the EUR column for that row rather than failing the whole report.
- **Underlying-less derivative**: A derivative order has no underlying price returned → the row is still shown; the underlying line is omitted.
- **Single-account user**: A user with a single Saxo account is not forced through an extra selection step.
- **Google Sheets write failure**: A network or permission error during create/update surfaces a clear error to the user; no partial row is left in the sheet, and the in-memory report is not corrupted.
- **Wrong row update**: The user targets a non-existent or wrong row → the update is rejected with a clear message; existing rows are not silently overwritten.
- **Non-stock asset taxation**: Regulatory taxes are only computed for stocks; derivatives and crypto journal entries do not include a tax line.
- **Stale conversion rates**: Conversion rates come from configuration and are not real-time → the report reflects journaling-time accuracy, not mark-to-market, and this is acceptable for journal use.
- **Long-term tab missing / write failure**: The "Portefeuille investissement" tab does not exist (renamed/deleted) or the write fails while the checkbox is ticked → the "Liste d’ordre" row is still created (it is the source of truth); the API answers with a `warning` status (not an error) whose message gives the created base line, the UI shows it and marks the order as saved so that a retry does not duplicate the base row; the user adds the long-term row by hand.
- **Long-term row placement**: The row is written into cells C→M of the row right after the last non-empty cell of column C (exact-range write: no table detection, no row insertion, no shift of the A–B summary block or other content). If that row is beyond the tab's grid, one row is added at the end of the tab first. Content located below the data in column C (e.g. a totals row) would make the row land after it — the tab is assumed to hold nothing below its data in column C.
- **Long-term row on an open position**: The exit formulas MUST render empty while the base row has no closing data (no `0`, no `#VALUE!`), so the tab's own totals ("Montant actuel investi", etc.) are not polluted.
- **Rows inserted/deleted in "Liste d’ordre"**: Google Sheets rewrites cross-tab references when rows are inserted or deleted, so the long-term row keeps pointing at the right base row. **Sorting** "Liste d’ordre" moves the data but not the references from another tab: after a sort, long-term rows would point at the wrong orders. The base tab MUST therefore not be sorted (known limitation).
- **Long-term row deleted by hand**: Deleting the "Portefeuille investissement" row has no effect on the "Liste d’ordre" journal; the system does not try to recreate it.
- **Date format mismatch**: The user enters a start date in an unexpected format → the system rejects it with an explicit error rather than silently returning no orders.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: System MUST allow the user to fetch the list of executed orders on a chosen Saxo account from a chosen start date up to today.
- **FR-002**: System MUST let the user select the target Saxo account when several accounts exist on their profile.
- **FR-003**: System MUST display, for each order, at minimum: execution date, asset name/code, direction (buy/sell), quantity, execution price, and total amount.
- **FR-004**: System MUST display prices and totals in EUR using configured conversion rates whenever the order's currency is not EUR, in addition to the original-currency values.
- **FR-005**: System MUST display the underlying asset's price for derivative orders (e.g. warrants/turbos) when the broker provides one.
- **FR-006**: System MUST provide an aggregated summary of the period including total order count, buy/sell breakdown, total EUR volume, and total fees.
- **FR-007**: System MUST allow the user to create a new journal entry in Google Sheets from any executed order in the report, capturing at least: order data, stop loss, objective, strategy, signal, and an optional free-text comment.
- **FR-008**: System MUST reject creation of a journal entry that does not specify both a strategy and a signal.
- **FR-009**: System MUST allow the user to update an existing journal row in Google Sheets, either by adjusting the stop/objective (position still open) or by marking the position as closed.
- **FR-010**: System MUST capture closure flags "stopped" and "break-even-stopped" on a closing update so post-trade analysis can distinguish those outcomes.
- **FR-011**: System MUST compute regulatory taxes for stock orders when persisting to Google Sheets, and MUST NOT add a tax line for non-stock assets (derivatives, crypto).
- **FR-012**: System MUST expose the reporting and journaling capabilities via two surfaces with equivalent behavior: an interactive CLI command and a web UI backed by an HTTP API.
- **FR-013**: System MUST provide the list of valid strategies and signals to the UI so the user picks them from controlled vocabularies rather than typing free text.
- **FR-014**: System MUST route reporting requests to the Saxo backend for Saxo account identifiers and to the Binance backend for Binance account identifiers (shared report surface, see `specs/471-binance-reporting/spec.md`).
- **FR-015**: System MUST clearly surface failures from the broker API or Google Sheets to the user without corrupting the journal or the in-memory report.
- **FR-016**: System MUST require the user to confirm the journal row number to update; it MUST NOT try to auto-detect which journal row corresponds to which order.
- **FR-017**: System MUST, in the web UI create-journal form, pre-fill the signal field when the user selects a strategy that has a canonical entry signal, using the following mappings: "Bougie de 9h" → "Breakout 5m"; "Intraday" → "Breakout h1"; "Congestion" → "Breakout daily".
- **FR-018**: System MUST treat the auto-filled signal as a default only: the user MUST be able to override it manually before submitting, and the manually chosen value MUST be the one persisted to the journal.
- **FR-019**: System MUST NOT modify the signal field when the user selects a strategy that is not in the canonical mapping; the existing signal value (chosen or empty) is preserved.
- **FR-020**: System MUST show, in the web UI create-journal pop-up only (not in the update pop-up), an "Investissement long terme" checkbox, unticked by default.
- **FR-021**: When the checkbox is ticked, the system MUST, after successfully creating the "Liste d’ordre" row, append exactly one row to the "Portefeuille investissement" tab of the same spreadsheet.
- **FR-022**: Every cell C→L written to the "Portefeuille investissement" row MUST be a formula referencing the newly created "Liste d’ordre" row; the system MUST NOT copy any literal value (price, quantity, date, name, comment) into that tab. Column mapping ("Portefeuille investissement" ← "Liste d’ordre"): C Titre ← A (name); D Date entrée ← U (entry date); E Prix entrée € ← C (EUR price); F Prix entrée $ ← D (original-currency price, empty when EUR); G Total entrée ← F (EUR total); H Date sortie ← AB (exit date); I Prix de sortie € ← W (exit EUR price); J Prix de sortie $ ← X (exit original-currency price); K Total sortie ← Z (exit EUR total); L Gain ← AG (gain). Column M Commentaire holds the dedicated long-term comment entered in the pop-up (a literal value, distinct from the "Liste d’ordre" comment AP; empty if not provided). Columns A and B (the tab's summary block) MUST NOT be written.
- **FR-023**: Formulas referencing a cell that is empty on the base row (exit columns of an open position, "$" columns of a EUR order) MUST render as an empty cell. This relies on Google Sheets rendering a plain reference to an empty cell as empty: formulas MUST be plain references (`='Liste d’ordre'!D57`), with no function call, because user-entered formulas are parsed with the spreadsheet locale and an argument separator (`,` vs `;`) would make them locale-dependent (a `,` raised a parse error on the French sheet).
- **FR-024**: Closing or adjusting a position through the update flow (US3) MUST NOT write to "Portefeuille investissement": the long-term row is updated by its formulas only.
- **FR-025**: The "Portefeuille investissement" tab name MUST be configurable, defaulting to "Portefeuille investissement" (same pattern as the Trade Republic "ETF / DCA" tab).
- **FR-026**: The long-term option MUST be limited to Saxo accounts: the checkbox is hidden for Binance/Ouinex accounts and the API MUST reject `long_term=true` for a non-Saxo account with a 400. The Saxo CLI create flow MUST offer the same option (yes/no prompt, default "no", then the long-term comment), to keep FR-012 parity.
- **FR-027**: When the checkbox is ticked, the pop-up MUST offer a "Commentaire long terme" field, distinct from the journal comment, written as-is in column M of the "Portefeuille investissement" row.

### Key Entities

- **ReportOrder**: An order that was actually executed on a broker account. Carries asset identity (code, name), direction, quantity, execution price, currency, execution date, asset type (stock / derivative / crypto), and, for derivatives, an optional underlying price. Extended with journaling metadata when persisted: stop, objective, strategy, signal, comment, and lifecycle flags (`open_position`, `stopped`, `be_stopped`).
- **Account**: A trading account on a broker. Identified by an account id whose prefix determines which backend serves the report (Saxo vs Binance).
- **Strategy / Signal**: Controlled vocabularies (enums) describing the trader's reason for entering the trade. Required at journal creation time.
- **Taxes**: Per-order fee/tax structure (broker cost + regulatory tax) computed for stocks only and persisted to the journal alongside the order.
- **Journal Row (Google Sheets)**: The persisted representation of a position in the trader's external journal. Holds order data (in original currency and EUR), risk-management fields (stop, objective, strategy, signal, comment), computed taxes, and lifecycle status (open / closed / stopped / BE-stopped).
- **Long-term Portfolio Row (Google Sheets, "Portefeuille investissement")**: A view of a "Liste d’ordre" row restricted to entry/exit/gain, made of formulas pointing to that base row, plus its own long-term comment. Apart from that comment it holds no data of its own; the base row is the single source of truth.
- **Period Summary**: Aggregate over the reported orders — total count, buy/sell breakdown, EUR volume, total fees — recomputed from the displayed orders.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A trader can list all executed orders for a chosen Saxo account and date in under 3 seconds for a typical month of activity.
- **SC-002**: Currency conversions match the configured rates within ±0.01 EUR for every displayed row.
- **SC-003**: Creating a journal entry from the report writes exactly one new row to the Google Sheet, with all mandatory fields (order data, stop, objective, strategy, signal) populated, in 100% of successful runs.
- **SC-004**: Updating a journal entry modifies only the targeted row; no other rows are altered, in 100% of runs.
- **SC-005**: The aggregated summary (counts, EUR volumes, fees) is consistent with the per-row data within ±0.01 EUR.
- **SC-006**: The CLI and the UI produce equivalent results for the same input (same account, same start date) — same orders, same EUR conversions, same journal rows.
- **SC-007**: An empty result set and a broker/Sheets failure are each surfaced with a clear, distinct user-facing message (no silent failures).
- **SC-008**: For each of the three strategies "Bougie de 9h", "Intraday", and "Congestion", selecting the strategy in the create-journal form pre-fills the signal with its canonical value ("Breakout 5m", "Breakout h1", "Breakout daily" respectively) in 100% of attempts, and the manually overridden signal is the one persisted when the user changes it before submitting.
- **SC-009**: Creating a journal entry with "Investissement long terme" ticked writes exactly one row to "Liste d’ordre" and exactly one row to "Portefeuille investissement", and 100% of the cells C→L written to the latter are formulas referencing the former.
- **SC-010**: After closing a long-term position through the update flow, the "Portefeuille investissement" row shows the exit data and gain with zero write to that tab.

## Assumptions

- The trader's Google Sheets journal already exists and has the expected column layout; the feature writes into it, it does not create it.
- Currency conversion rates are maintained in configuration and refreshed out-of-band; the feature does not fetch live FX rates.
- The CLI is run by a single user on a trusted workstation with valid Saxo and Google credentials; multi-tenant authentication is out of scope for the CLI.
- Account selection in the UI uses the same authenticated user profile as the rest of the app; no separate login flow is part of this feature.
- The trader is responsible for selecting the correct journal row when updating; the feature does not auto-match orders to existing journal rows.
- The "Portefeuille investissement" tab already exists with the layout: A–B summary block (managed by the trader), C Titre, D Date entrée, E Prix entrée €, F Prix entrée $, G Total entrée, H Date sortie, I Prix de sortie €, J Prix de sortie $, K Total sortie, L Gain, M Commentaire. New long-term rows are appended at the end of the tab (validated 2026-12-05); ordering (e.g. alphabetical by title) is left to the trader.
- Gain on the long-term tab is the base row's gain column (AG), i.e. exit total minus entry total, fees excluded — consistent with the values already present in the tab.
- Regulatory taxes only apply to stocks under the current French-resident assumption baked into the tax formula; other tax regimes are out of scope.

## Out of Scope

- Real-time / streaming order updates — the report is a pull on demand for a chosen period.
- Live FX rates — conversions use configured rates.
- Automated reconciliation between Saxo orders and existing journal rows.
- Flagging an already-journaled position as long-term after the fact (the checkbox exists only at creation; an existing row can be added to "Portefeuille investissement" by hand).
- Writing or maintaining the summary block (columns A–B) of "Portefeuille investissement".
- P&L computation, performance analytics, or charting based on journaled positions (the journal is the data source for those, but they are separate features).
- Multi-user / role-based access to the journal — single-trader use is assumed.
- Mobile-specific UI — the web UI is the only graphical surface.

## Dependencies

- **Saxo Bank API**: source of executed order activity for a Saxo account over a period.
- **Google Sheets API**: target of journal create/update operations.
- **Application configuration**: currency conversion rates, Google Sheets spreadsheet id and credentials, list of valid strategies and signals.
- **Binance reporting feature** (`specs/471-binance-reporting`): shares the same report UI/API surface; this Saxo feature is the original implementation that the Binance one generalized.
