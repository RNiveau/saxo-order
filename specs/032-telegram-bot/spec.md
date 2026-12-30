# Telegram Alerts and Read-Only Bot

**Created**: 2026-12-30 | **Status**: Draft | **Track**: Standard (single page)

## Need

Alerts and workflow triggers reach the trader through Slack, where they are lost among work notifications. The UI and API run on the PC only and must stay local. Away from the PC, the trader needs a separate channel, messages that can be understood without the UI, and a way to ask "what happened today?".

**Out of scope**: exposing the UI or the API, placing or changing orders from Telegram, mobile layout of the UI.

## Delivery 1: Notifications

Sent by the existing Lambdas, outbound calls only.

| Event | Telegram | Slack |
|---|---|---|
| Workflow triggered | With sound | Only if Telegram fails |
| Daily brief with at least one "high" asset | With sound | Only if Telegram fails |
| Daily brief without "high", "no alerts today" | Silent | Only if Telegram fails |
| Technical errors, snapshots, execution logs | No | Unchanged |

- **Workflow message**: name, direction, quantity, code, order price, last price, "dry run" when relevant, TradingView link if one is stored. It says "triggered", never "order placed": the engine records a signal and does not send an order.
- **Brief message**: for each "high" asset, by rank, its name, detected patterns, rationale and stored TradingView link; "watch" assets on one line; count of filtered assets; mention when the fallback ranking was used. No `app_url`.
- Messages are plain text (no Markdown or HTML parsing). Above Telegram's 4,096 characters, whole entries are dropped from the end and the number dropped is shown.
- `telegram_bot_token` and `telegram_chat_id` live in `secrets.yml`. If they are missing, Slack behaves as today.
- A Telegram failure never stops the scan, the workflows or the recording of a trigger.

## Delivery 2: Commands

| Command | Answer |
|---|---|
| `/jour` | Today's workflow triggers, then today's brief |
| `/workflows` | Today's triggers: time, name, direction, quantity, code, price |
| `/alertes` | Today's brief |

- "Today" is the Paris calendar day.
- The scan runs at 18:15, Monday to Friday. With no brief today, the latest one from the past 7 days is shown with its date, clearly marked as not today's.
- No trigger, or no brief at all, gives an explicit sentence, never an empty answer.
- Any other text from the trader, `/start` included, returns the list of commands.
- A manual single-asset scan also stores a digest and must not hide the full brief. Digests gain a `full_scan` flag; commands ignore those where it is false. Older digests without the flag count as full.
- Recorded triggers gain a `dry_run` flag so that commands can show it. Both flags are additive: no migration.

### Architecture and security

```text
Telegram --HTTPS--> API Gateway (REST) --> bot Lambda --> DynamoDB, read-only, 2 tables
```

1. **Network**: only `POST /telegram`, allowed by resource policy for Telegram's published ranges, `149.154.160.0/20` and `91.108.4.0/22`. A policy change must trigger a redeployment of the API, otherwise it has no effect.
2. **Secret**: the `X-Telegram-Bot-Api-Secret-Token` header is compared in constant time with a random secret of at least 32 characters. Missing or wrong: 403, and nothing else is processed.
3. **Sender**: private chat only, and both user id and chat id must match the trader's. Otherwise: empty 200, so that Telegram does not retry.
4. **Permissions**: a dedicated IAM role with `Scan` on `workflow_orders`, `Query` on `alert_digests` and its own logs. No S3 (Saxo tokens), no write, no other table.
5. **Isolation**: a small zip holding only the bot code. The existing image must not be reused: `Dockerfile` copies the whole folder, `secrets.yml` included.
6. **No bot token in this Lambda**: the answer is returned in the webhook's HTTP response.
7. **Limits**: throttling at 1 request per second (burst 5) and an AWS budget alert. Throttling is best effort, not a cost guarantee.
8. **Logs**: never the headers, the secret or the message text.

An internal error returns 200 with "service unavailable" to the trader, without details, since Telegram repeats non-2xx requests. The webhook secret is an encrypted Pulumi config value. The webhook is registered by a CLI command, accepting `message` updates only.

**Accepted risks**: message content goes through Telegram, without end-to-end encryption. If every barrier falls, an attacker can read triggers and briefs, and nothing more. A stolen bot token allows fake alerts: never trade on a message alone, and enable two-step verification on Telegram.

## Constitution deviation

Principle IV.2 requires Lambdas to be deployed as Docker images. The bot uses a zip, because isolation from `secrets.yml` matters more here and the bot needs no dependency beyond the AWS runtime. It is still managed by Pulumi and deployed by `./deploy.sh`.

## Acceptance criteria

1. With the PC off, a triggered workflow and the 18:15 brief arrive on Telegram, and not on Slack.
2. With an invalid Telegram token, the same messages arrive on Slack and the triggers are still recorded.
3. `/jour`, `/workflows` and `/alertes` answer within 5 seconds, with the same triggers and brief as the UI.
4. Before 18:15 or at the weekend, `/alertes` shows the last brief with its date.
5. After a manual single-asset scan, `/alertes` still shows the full brief.
6. A call from outside Telegram's ranges is refused before reaching the Lambda. A wrong secret gives 403. Another Telegram user gets no answer.
7. The deployed zip contains neither `secrets.yml` nor any token, and the bot role is denied access to S3 and to DynamoDB writes.
8. A test builds stored items with the existing DynamoDB client and reads them with the bot, so that the two formats cannot drift apart.
