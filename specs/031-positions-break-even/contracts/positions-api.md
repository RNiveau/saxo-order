# Contract: Derivatives Positions API

Base path: `/api/positions/derivatives`. TypeScript interfaces in `frontend/src/services/api.ts` mirror these field names exactly.

## GET `/api/positions/derivatives`

Returns the open net positions of the configured derivatives account.

**200**
```json
{
  "account_id": "12345/CFDEUR",
  "account_name": "CFD",
  "currency": "EUR",
  "break_even_offset_points": 2,
  "total_pnl": 220.0,
  "positions": [
    {
      "net_position_id": "211_CfdOnIndex",
      "symbol": "GER40.I",
      "description": "Germany 40",
      "exchange": "saxo",
      "asset_type": "CfdOnIndex",
      "direction": "Buy",
      "amount": 2,
      "average_open_price": 24150.0,
      "current_price": 24238.0,
      "pnl_points": 88.0,
      "pnl_account_currency": 176.0,
      "decimals": 1,
      "stop_prices": [24090.0],
      "break_even_price": 24152.0,
      "status": "eligible",
      "status_reason": null,
      "creates_standalone_stop": false
    }
  ],
  "updated_at": "2026-12-05T10:15:02Z"
}
```

| Status | When | Body |
|---|---|---|
| 200 | OK (possibly `positions: []`) | above |
| 400 | Saxo error (auth, rate limit…) | `{"detail": "<reason>"}` |
| 503 | `derivatives_account_id` missing or not found | `{"detail": "Derivatives account not configured"}` / `"... not found"` |

## POST `/api/positions/derivatives/{net_position_id}/break-even`

`net_position_id` is Saxo's opaque `NetPositionId`, URL-encoded by the frontend.

No body. Re-reads the position, quote and stops, then moves or creates the single stop.

**200** — stop moved or created
```json
{
  "net_position_id": "211_CfdOnIndex",
  "break_even_price": 24152.0,
  "stop": {"order_id": "5001", "previous_price": 24090.0, "new_price": 24152.0},
  "standalone_stop_created": false
}
```
`creates_standalone_stop` (GET) is true when the position has no stop and no take-profit: the UI then shows the FR-007c warning. The POST result carries the actual outcome as `standalone_stop_created`.

| Status | When | `detail` |
|---|---|---|
| 200 | stop moved or created | result above |
| 404 | position no longer open | `position no longer open` |
| 409 | already protected | `already at break-even` |
| 409 | price not beyond BE at execution | `price not beyond break-even (<be>)` |
| 409 | several protective stops | `several stops: manage manually` |
| 409 | stop size differs from position size | `stop size (<s>) differs from position size (<p>)` |
| 409 | another action in progress for this position | `break-even already in progress` |
| 400 | Saxo rejected the change | broker reason (logged) |
| 400 | OCO failed ambiguously (timeout, 5xx) and a take-profit is still working | `OCO may have been placed, check orders: <reason>` — logged at error level |
| 400 | OCO failed and the orders could not be re-read | `take-profit state unknown (<price>), check orders: <reason>` — logged at error level |
| 400 | take-profit replacement failed and the original take-profit could not be re-placed | `take-profit lost (<price>): <broker reason>` — logged at error level |
| 503 | account not configured | as above |

Every call to this endpoint logs instrument, account, previous stop, new stop, outcome and, in the OCO path, the new take-profit order id (FR-015).
