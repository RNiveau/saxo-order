# Create a Workflow from Telegram

**Created**: 2026-12-31 | **Status**: Validated | **Track**: Standard (single page)

## Need

The trader reads charts on the phone, but can only create a workflow on the PC, and forgets in between. The Telegram bot (spec 032) must be able to create one, with the PC off.

**Out of scope**: editing, disabling or deleting a workflow, or undoing a creation (UI only), and placing orders. The engine only records and notifies a signal, so a wrong workflow gives a false or a missed alert, never an order.

## Conversation

| Step | Trader | Notes |
|---|---|---|
| 1. Asset | `/create ITP:xpar` or `/create DAX.I GER40.I` | Index, then CFD. One code is used for both. Any asset is accepted |
| 2. Market | Button, only if the CFD code has no country code | Paris (`:xpar`), Nasdaq (`:xnas`), NYSE (`:xnys`), no country code Europe, no country code US. With two codes, only the last two |
| 3. Indicator | Button | All of `IndicatorType`, inclined line included |
| 4. Unit | Button | 15m, H1, H4, daily, weekly, as in the UI |
| 5. Direction | Button | Buy or sell |
| 6. Numbers | Reply to the bot's message | See below |
| 7. Summary | Create or cancel | Shows every stored value, deduced ones included |

| Indicator | Numbers to type | Example |
|---|---|---|
| MM7, MM50, MM200, BBB, BBH | spread, quantity | `20 0.1` |
| Combo | quantity | `0.1` |
| Polarity | price, spread, quantity | `24100 20 0.1` |
| Zone | two different bounds, quantity | `24100 24150 0.1` |
| Inclined | date and price, twice, spread, quantity | `05/10/2026 102.5 10/12/2026 98 1 10` |

- **Deduced**: buy gives `above`, `higher`, `buy`; sell gives `below`, `lower`, `sell`. Close and trigger units are H1. US market is set for `:xnys`, `:xnas` and `:xase`, or by the button. The name follows the UI's suggestion (`BUY ZONE H1 GER40.I`).
- **Defaults**: enabled, dry run off (unlike the UI, where it is on; it only adds a mark to the alert), no end date, no element. The engine ignores the spread for combo and zone, but the API requires one: 1 is stored.
- **Country code**: never guessed. Any other one can be typed (`SAP:xetr`). A missing one means neither Binance nor an error.
- **Language**: English, like the rest of the application. The commands of spec 032 are renamed `/today` and `/alerts`, and its answers translated. The old names only show the help.
- **Numbers**: comma or point as decimal separator, all strictly positive. Dates are `DD/MM/YYYY`, not in the future, at most 365 days back (the engine makes two Saxo calls per weekday of the line at every run), and with at least one weekday between them; the two points are put in chronological order. Invalid input gets the reason and the expected format, and can be corrected by replying again.

## Decisions

1. **No new storage**: the current choices are written in the bot's messages and read back from the click or the reply, then validated again in full. A click on an unusable or too old message asks to start over with `/create`.
2. **No duplicate**: the workflow id is derived from the chat and the summary message, and the write is refused if the id exists. A double click or a Telegram retry gives one workflow and the same answer.
3. **Asset check by the engine**: the bot has no Saxo access, so it stores `asset_check_pending: true` and says that the asset is not checked yet. The next scheduled run (every 30 minutes, Monday to Friday, 06:01 to 00:31 Paris time in winter) looks up index and CFD, even if their market is closed, before evaluating workflows:
   - both found: the flag is removed and Telegram shows both asset names, silently;
   - one not found or ambiguous: the workflow is disabled, the flag is removed and Telegram says which code is wrong, with sound (silent at night, as in spec 032);
   - any other error, such as an expired token or Saxo unreachable: nothing changes, the next run tries again.

   These updates touch only those two fields and only if the flag is still there, so an edit made in the UI meanwhile is kept. An edit made in the UI before the check cancels it. A failed check never stops the run.
4. **Strict validation**: the loader reads all workflows at once, so a single malformed item would stop every workflow. The bot refuses anything the loader could not read.

## Security (changes to spec 032)

- **Permissions**: the bot role gains `PutItem` on `workflows`, nothing else: no read, update or delete on this table, still no S3, so no Saxo token.
- **Clicks**: `callback_query` updates go through the same secret and sender checks as messages. The webhook must be registered again for `message` and `callback_query`.
- **Unchanged**: no bot token in the Lambda, the answer is the webhook's HTTP response, message content is never logged, files are copied one by one into the image (`model/workflow.py` is added).
- **Accepted risk**: if every barrier falls, an attacker can also add workflows, overwrite one whose id is known, or store a malformed one that stops them all. Still no order and no Saxo token.

## Constitution

**Principle I** (DynamoDB access through `client/`): covered by the "Internet-Exposed Bot" exception, added in version 1.4.0 with this spec. The bot's new writer only creates workflows. Criterion 3 guards against format drift.

## Acceptance criteria

1. With the PC off, each of the nine indicators can be created from the phone, and the workflow appears in the UI.
2. `ITP:xpar`, `ITP` then Paris, `AAPL:xnas`, and `DAX.I GER40.I` give the right index, CFD and US flag.
3. A test per indicator creates the same workflow with the bot and with `WorkflowService`: the stored items are identical except for id, dates and the pending flag, and `load_workflows` reads the bot's.
4. Clicking "Create" twice gives one workflow. "Cancel" gives none.
5. An unknown code is reported on Telegram at the next run and the workflow is disabled. An expired Saxo token disables nothing.
6. Every invalid input (missing number, zero, unreadable or future date, twice the same date) is refused with the expected format, and nothing is stored.
7. A click from another user, or with a wrong secret, is refused. The bot role is denied reading, updating and deleting workflows.
8. Every text of the bot is in English. `/today`, `/workflows` and `/alerts` (named `/jour`, `/workflows` and `/alertes` in spec 032) work as before, and the help lists `/create`.
