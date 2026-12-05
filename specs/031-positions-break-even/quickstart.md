# Quickstart: Derivatives Positions & Break-Even

## Configure

`config.yml` (SIM) / `prod_config.yml` (live):

```yaml
derivatives_account_id: "<Saxo AccountId of the CFD account>"
break_even_offset_points: 2
```

## Run

```bash
poetry run python run_api.py        # backend on :8000
cd frontend && npm run dev          # frontend on :5173
```

Without an access token the API uses `MockSaxoClient`, which serves two CFD positions (one eligible long, one protected short) on the mock account `CFD-001`, so the UI can be exercised offline. Set `derivatives_account_id: "CFD-001"` in your local `config.yml` to see them (do not commit it).

## Automated checks

```bash
poetry run pytest tests/services/test_break_even_service.py tests/client/test_saxo_client.py tests/api/routers/test_positions.py
poetry run black . && poetry run isort . && poetry run mypy . && poetry run flake8
cd frontend && npm run lint && npm run build
```

## Manual validation on SIM

1. Open a long GER40 CFD of 1 lot with a stop 60 pts below entry.
2. Load any page: the top bar shows `● 1 position` with the P&L colour matching its sign.
3. Open the panel: entry, current price, stop and BE price (entry + 2, tick-rounded) match the Saxo platform.
4. While price < entry + 2: `BE` is disabled with "price not beyond break-even".
5. Once price > entry + 2: click `BE` → spinner, then `✓BE` badge; on the platform the stop is now at entry + 2, same order id.
6. Repeat with a short position. Position without stop but with a take-profit → TP and BE stop now form an OCO (TP fill cancels the stop). Position without stop nor TP → a standalone stop appears with `ExternalReference` `be:…`; close the position manually → the stop is cancelled at the next panel refresh (or within 5 minutes by the scheduled cleanup). An entry `StopIfTraded` order on an instrument without position is never cancelled.
7. Set `derivatives_account_id` to an unknown value → the badge shows a configuration error, index cards still load.
