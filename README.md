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

Workflow triggers and the daily brief are sent to Telegram, and to Slack only when Telegram fails. Everything is silent between 22:00 and 07:00 Paris time. Scheduled workflows only run from the first candle of the day until the last one is complete, and stop within an hour on holidays and half days (an index CFD still runs on a holiday if it is quoted that day); `k-order workflow run` works at any time. Configure it in `secrets.yml`:

| Key | Meaning |
|---|---|
| `telegram_bot_token` | token of the bot |
| `telegram_chat_id` | chat that receives the messages |

Leave either one empty to keep these messages on Slack. Technical errors always go to Slack.

## Telegram bot

The bot answers `/today`, `/workflows` and `/alerts`, and creates workflows with `/create`, for the trader only. Its only write access is adding workflows. It runs in its own Lambda and image (`Dockerfile.bot`). See `specs/032-telegram-bot/spec.md` and `specs/033-telegram-create-workflow/spec.md`.

The webhook must be registered again (step 5) after deploying `/create` for the first time, otherwise Telegram does not send the button clicks.

### Set up

1. In Telegram, send `/newbot` to [@BotFather](https://t.me/BotFather) and put the token in `secrets.yml` (`telegram_bot_token`).
2. Send any message to the new bot, then read your user id (`message.from.id`). It is also the `telegram_chat_id` of the notifications. This only works while no webhook is registered:

   ```bash
   read -rs TOKEN && curl -s "https://api.telegram.org/bot${TOKEN}/getUpdates"; unset TOKEN
   ```
3. Generate a webhook secret with `openssl rand -hex 32` and keep it in a password manager.
4. Set the Pulumi config. `Pulumi.prd.yaml` is public: always use `--secret` here, and let Pulumi prompt for the values.

   ```bash
   (
     cd pulumi
     pulumi config set --secret telegram-webhook-secret
     pulumi config set --secret telegram-trader-id
     pulumi config set --secret budget-email
     pulumi config set budget-amount-usd 10
   )
   ```

   Without the first two values the bot is not deployed, and without the last two the budget alert is not. The rest of the stack still is.
5. Run `./deploy.sh`, then register the webhook. The secret is prompted for:

   ```bash
   poetry run k-order internal register-telegram-webhook --url "$(cd pulumi && pulumi stack output telegram_webhook_url)"
   ```

If the token leaks, revoke it in BotFather. If the commands stop answering, first check that [Telegram's IP ranges](https://core.telegram.org/bots/webhooks) still match `pulumi/bot.py`.

### Local test

The image runs locally, reads the real tables with the `default` AWS profile, really creates the workflows you confirm, and sends nothing to Telegram. Use a throwaway secret.

```bash
TELEGRAM_WEBHOOK_SECRET=local-secret TELEGRAM_TRADER_ID=42 docker compose --profile bot up --build bot

curl -s http://127.0.0.1:9000/2015-03-31/functions/function/invocations -d '{
  "headers": {"X-Telegram-Bot-Api-Secret-Token": "local-secret"},
  "body": "{\"message\": {\"text\": \"/today\", \"from\": {\"id\": 42}, \"chat\": {\"id\": 42, \"type\": \"private\"}}}"
}'
```

A wrong secret gives a 403, another id an empty 200.

## Reading the Lambda logs with Claude Code

On the PC, Claude Code can query the logs of the workflows, alerting, snapshot and bot Lambdas through the [CloudWatch MCP server](https://awslabs.github.io/mcp/servers/cloudwatch-mcp-server), declared in `.mcp.json`. The logs of `refresh_token` are left out, since it handles the Saxo tokens.

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then download the server once with `uvx awslabs.cloudwatch-mcp-server@0.3.2 </dev/null` (about 400 MB).
2. Run `./deploy.sh`, which creates the read-only role `k-order-logs-reader`, then print its ARN with `(cd pulumi && pulumi stack output logs_reader_role_arn)`.
3. Add this profile to `~/.aws/config`. `source_profile` is the profile used to deploy, which must be allowed to assume roles:

   ```ini
   [profile saxo-logs]
   role_arn = <the ARN of step 2>
   source_profile = default
   region = eu-west-1
   ```
4. Check it with `aws sts get-caller-identity --profile saxo-logs`: the ARN must contain `k-order-logs-reader`.
5. Open Claude Code in the project and approve the `cloudwatch-logs` server.

Only the log query tools work: the role has no access to metrics or alarms. **Almost every tool accepts another AWS profile, which would bypass this role: refuse any call with `profile_name`, and do not choose "don't ask again" for these tools.** Each query is billed by the amount of logs scanned.

### From a cloud session

The same server works in a Claude Code cloud session, with the PC off. The session never holds the AWS key: it signs its requests with a placeholder, and the proxy of the session signs them again with the key saved in the cloud environment. That key belongs to the IAM user `k-order-logs-cloud`, which has the same rights as the role above.

1. Run `./deploy.sh` on the PC, then print the key. Do it in a terminal, not through Claude Code, which would read it:

   ```bash
   cd pulumi
   pulumi stack output logs_cloud_access_key_id
   pulumi stack output logs_cloud_secret_access_key --show-secrets
   ```
2. On [claude.ai/code](https://claude.ai/code), create a cloud environment for this repository only, with this setup script:

   ```bash
   mkdir -p ~/.aws
   if ! grep -qs '^\[saxo-logs\]' ~/.aws/credentials; then
     printf '\n[saxo-logs]\naws_access_key_id = proxy-injected\naws_secret_access_key = proxy-injected\n' >> ~/.aws/credentials
   fi
   ```
3. Add a network secret to this environment: type AWS SigV4, the two values of step 1, and `logs.eu-west-1.amazonaws.com` as the only allowed website. Never save the key as an environment variable, which the session could read.
4. Start a new session on this environment and ask for the last logs of the alerting Lambda.

To replace the key, run `pulumi up --target-replace '**::logs-cloud-user-accesskey'` in `pulumi/` and check that the preview only replaces this key. Then delete the network secret and add it again with the new values.

To revoke the access, remove the call to `iam.logs_cloud_user` and the `logs_cloud_*` outputs from `pulumi/__main__.py`, then deploy: this deletes the user and its key. Then delete the network secret. In an emergency, first deactivate the key in the AWS console.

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
