# saxo-order

The main goal of this project is to ease the setup of asset orders and to ease the reporting
I currently support saxo bank and binance (only for the report)

The reporting is sent to a private google sheet

## Saxo

### Available commands

**auth**: Authentification workflow with saxo api. We need to call it first before to use saxo commands

**available-funds**: Select one account and show how many funds are available to set up an order. It takes in account current opened orders.

**get-report**: From the date to now for a specific account, list all orders. It updates the gsheet according to these orders

**search**: Search assets in the saxo database according to a keywork. List stocks, cfd and turbos

**set**: Set an order and write the report in the gsheet. See the subcommand to have more details

**shortcut**: Shortcut for cfd on indexes. It's the same commands than *set* but it allows to go faster and bypass the validation

Available indexes are:
* SP500
* DAX
* CAC40
* Russel2000
* Nasdaq
* Nikkei

## Derivatives positions (web app)

The top bar of the web app lists the open positions of the Saxo derivatives (CFD) account and moves a position's stop to break-even in one click. Configure it in `config.yml`:

| Key | Default | Meaning |
|---|---|---|
| `derivatives_account_id` | empty (feature off) | Saxo `AccountId` of the derivatives account |
| `break_even_offset_points` | `2` | break-even price = average entry ± this offset, rounded to the stop tick away from the entry |

Without a stop, the break-even creates one: paired as OCO with the single take-profit when there is one, otherwise standalone. A standalone stop is not cancelled when the position is closed by another order: cancel it manually.

## Notifications

Workflow triggers and the daily brief are sent to Telegram, and to Slack only when Telegram fails. Everything is silent between 22:00 and 07:00 Paris time. Configure it in `secrets.yml`:

| Key | Meaning |
|---|---|
| `telegram_bot_token` | token of the bot |
| `telegram_chat_id` | chat that receives the messages |

Leave either one empty to keep these messages on Slack. Technical errors always go to Slack.

## Binance

### Available commands

**get-report**: From the date to now, list all orders related to crypto currencies (hardcoded list for now)

## Miscellaneous

**get-score**: Based on zone bourse, scan financial data to calculate a score. The score is helpful to understand if a stock is interesting for a long term vision or not.

## Enable autocompletion

In ```.zshrc``` or ```.zprofile```, add the following line:

```zsh
eval "$(_K_ORDER_COMPLETE=zsh_source k-order)"
```

If this error appears:

```
zsh: command not found: compdef
```

Add the following line:

```zsh
autoload -U compinit && compinit
```

Then restart the terminal.
