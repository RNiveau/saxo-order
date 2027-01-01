# Correct Fees and Saxo Exchange Rates

**Created**: 2027-01-01 | **Status**: Awaiting validation | **Track**: Standard (single page)

## Need

Reports and the Google Sheets journal contain wrong amounts for orders that are not in euros, and for crypto orders:

1. `calculate_currency` converts prices to EUR but not fees. A JPY 500,000 stock order is journaled with 2,400 of fees instead of about EUR 14.64; a USD 2,000 one with 10 instead of EUR 8.88.
2. The Binance and Ouinex clients read the real commission, then their report services replace it with the Saxo formula and its minimum of 2 per order.
3. USD/EUR and JPY/EUR are fixed values in the configuration, applied to every order whatever its date. `config.yml` has no JPY rate, so a JPY order crashes there.

**Out of scope**:
- Reading commissions and taxes from Saxo. This is the next delivery, after a read-only test on the live account. Until then the formula keeps its rates, including the 0.4% tax on every stock order, foreign stocks and sales included, which is too broad.
- Correcting rows already in Google Sheets.
- Currencies other than EUR, USD and JPY.
- Trade Republic imports, which carry their own rate.

## Decisions

### Fees

- Fees are always in EUR, in the report summary and in the journal.
- **Saxo**: the formula applies to the EUR amount, so its minimum is EUR 2. This covers orders placed from the CLI or the API as well as reports.
- **Binance and Ouinex**: the real commission is kept everywhere. The Saxo formula never applies to a crypto order.
- When a crypto commission cannot be valued (for example, paid in BNB), the fee is 0 and a warning names the order. Today the Saxo formula fills it with an unrelated amount.

### Exchange rates

| Order date | Rate used |
|---|---|
| Today, or an order being placed | Current Saxo quote, middle of bid and ask |
| Past day | Saxo daily close of that day |
| Past day without a close (weekend, holiday) | Latest earlier close |
| Saxo unavailable, no token, or no data for that date | Rate in the configuration, with a warning in the logs |

- Saxo quotes EURUSD and EURJPY, so the rate to EUR is the inverse of the price.
- `SaxoClient.get_quote()` gives the current rate. `get_price()` must not be used: it returns 1 when the market is closed.
- The daily closes of a period come from one chart request per currency, not one per order. Rates are cached for 5 minutes, like the reports.
- The same order uses the same rate for its price, stop, objective, underlying and fees.
- A failure to get a rate never blocks an order or a report. If the configuration has no rate for the currency either, the error names that currency.
- Binance and Ouinex reports use the same rates, each order with the rate of its own date, commission included. They still work without a Saxo token, with the configuration rates.
- `currencies_rate` stays in the configuration as the fallback, and `config.yml` gains `jpyeur`.
- The rate logic lives in one service that receives the Saxo client, used by both the API and the CLI.

**Visible effect**: EUR amounts of past orders change in the reports. An order journaled on its own day uses the quote of that moment, so it can differ slightly from the close shown the next day.

## To check during implementation

The documentation leaves these points open, and the development environment has no Saxo access. The user runs a read-only check on the live account before the merge:

- EURUSD is Uic 21 (documented). The Uic of EURJPY must be looked up.
- The account can read `FxSpot` quotes and daily charts.

If the account cannot read them, the configuration rates still apply and the fee corrections remain valid.

## Acceptance criteria

1. With a JPY/EUR rate of 0.0061, a JPY 500,000 stock order gives EUR 2.44 of cost and EUR 12.20 of tax.
2. With a USD/EUR rate of 0.86, a USD 2,000 stock order gives EUR 2.00 of cost and EUR 6.88 of tax.
3. Fees of an order in EUR do not change, and CFD fees stay at 0.
4. A Binance or Ouinex order keeps its real commission in the summary and in the journal, when creating and when updating a row, from the UI and from the CLI.
5. A crypto order whose commission cannot be valued has a fee of 0 and a warning.
6. Two USD orders from different past days use the close of their own day. A Sunday crypto order uses the latest earlier close.
7. An order from today uses the current quote, including when the market is closed but a quote is returned.
8. When Saxo fails or no token exists, reports and orders still work with the configuration rates, and a warning is logged.
9. A report with many orders in one currency makes at most one chart request and one quote request for that currency.
10. No remaining code reads `currencies_rate` except the rate service.
