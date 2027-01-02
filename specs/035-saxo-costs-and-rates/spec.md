# Saxo Costs, Taxes and Exchange Rates

**Created**: 2027-01-01 | **Status**: Awaiting validation | **Track**: Standard (single page)

## Need

Costs and exchange rates are fixed in the code and the configuration. Reports and the Google Sheets journal therefore contain wrong amounts:

1. `calculate_taxes` applies one commission formula, and a 0.4% tax on every stock order, foreign stocks and sales included. The French tax only applies to purchases of eligible French stocks.
2. `calculate_currency` converts prices to EUR but not fees. A JPY 500,000 stock order is journaled with 2,400 of fees instead of about EUR 14.64.
3. The Binance and Ouinex clients read the real commission, then their report services replace it with the Saxo formula.
4. USD/EUR and JPY/EUR are fixed values, whatever the order date. `config.yml` has no JPY rate, so a JPY order crashes there.

All four are fixed in a single delivery.

**Out of scope**: correcting rows already in Google Sheets, currencies other than EUR, USD and JPY, overnight financing and custody fees, and Trade Republic imports, which carry their own rate.

## Check before any code

The Saxo documentation does not say whether the French tax is returned, nor under what name. The user runs a read-only script on the live account, which shows:

- the cost estimate of a French and a US stock;
- the trades and bookings of recent orders, and whether they match the order activities;
- the Uic, quote and daily candles of EURUSD and EURJPY.

Its results are added to this page: the field or booking type of the commission and of the tax, and the Uics. Data that Saxo does not return uses the fallback below. If a decision has to change, the user validates it again.

## Decisions

### Costs

Costs are always in EUR, in the report summary and in the journal.

| Order | Source | Fallback |
|---|---|---|
| Saxo, filled, in a report | Amounts booked by Saxo: order activity, then trade (`OrderId`), then bookings (`RelatedTradeId`) | Estimate, then formula |
| Saxo, just placed | Saxo cost estimate for the order's side | Formula |
| Binance, Ouinex | Real commission read by the client | 0 and a warning naming the order |

- **Cost** is the commission, exchange fees and currency conversion cost. **Tax** is transaction taxes and stamp duties. The spread is excluded, since it is already in the price.
- Bookings are not available on the day of the trade: a report then shows the estimate.
- An order filled in several trades gets the sum of their bookings.
- **Formula**: the current one, applied to the EUR amount, with two changes. The minimum is EUR 2, and the 0.4% tax only applies to purchases of Paris stocks (`:xpar`). It is approximate: not every Paris stock is taxed.
- CFDs follow the same sources. Their formula stays at 0.
- The estimate is requested after the order is placed, so it can neither delay nor block it.
- A report reads trades and bookings once for its whole period, not once per order.

### Exchange rates

| Order date | Rate used |
|---|---|
| Today, or an order being placed | Current Saxo quote, middle of bid and ask |
| Past day | Saxo daily close of that day, or the latest earlier one (weekend, holiday) |
| Saxo unavailable, no token, or no data | Rate in the configuration, with a warning in the logs |

- Saxo quotes EURUSD and EURJPY, so the rate to EUR is the inverse of the price.
- The quote comes from `SaxoClient.get_quote()`, not `get_price()`, which returns 1 when the market is closed.
- The same order uses the same rate for its price, stop, objective and underlying. Costs that Saxo gives in EUR are not converted again.
- Binance and Ouinex orders use the rate of their own date, commission included. Their reports still work without a Saxo token.
- `currencies_rate` stays in the configuration as the fallback, and `config.yml` gains `jpyeur`.

### Common rules

- A failure to read a cost or a rate never blocks an order or a report. Only a currency with no rate anywhere gives an error, which names it.
- Costs and rates are cached for 5 minutes, like the reports.
- One service handles rates and one handles costs. Both receive the Saxo client and serve the API and the CLI.

**Visible effect**: EUR amounts and fees of past orders change in the reports. A row journaled on the day of the order keeps its estimate and that moment's rate, so it can differ slightly from the report shown later.

## Acceptance criteria

1. A past Saxo order shows the commission and tax booked by Saxo, in EUR. An order filled in two trades shows their sum.
2. An order from today, or just placed, shows Saxo's estimate for its side.
3. With no data from Saxo, a JPY 500,000 purchase of a Tokyo stock at 0.0061 costs EUR 2.44 with no tax, and a EUR 2,000 purchase of a Paris stock costs EUR 2.00 with EUR 8.00 of tax. Its sale has no tax.
4. A Binance or Ouinex order keeps its real commission in the summary and in the journal, when creating and when updating a row, from the UI and from the CLI. One that cannot be valued has a fee of 0 and a warning.
5. Two USD orders from different past days use the close of their own day. A Sunday crypto order uses the latest earlier close.
6. An order from today uses the current quote, even when the market is closed, as long as Saxo returns one.
7. When Saxo fails or no token exists, reports and orders still work with the fallbacks, and a warning is logged.
8. A report makes at most one chart and one quote request per currency, and reads trades and bookings once (all their pages).
9. No code reads `currencies_rate` except the rate service, and no code calls the formula except the cost service.
