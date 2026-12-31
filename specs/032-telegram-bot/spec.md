# Telegram Alerts and Read-Only Bot

**Created**: 2026-12-30 | **Status**: Decisions settled, awaiting merge | **Track**: Standard (single page)

> Since spec 033, the bot answers in English: `/jour` is now `/today` and `/alertes` is now `/alerts`.

## Need

Alerts and workflow triggers reach the trader through Slack, where they are lost among work notifications. The UI and API run on the PC only and must stay local. Away from the PC, the trader needs a separate channel, messages that can be understood without the UI, and a way to ask "what happened today?".

**Out of scope**: exposing the UI or the API, placing or changing orders from Telegram, mobile layout of the UI.

## Delivery 1: Notifications

Sent by the existing Lambdas, outbound calls only.

| Event | Telegram | Slack |
|---|---|---|
| Workflow triggered, first time since 07:00 Paris that day | With sound | Only if Telegram fails |
| Same workflow triggered again since 07:00 | Silent | Only if Telegram fails |
| Daily brief with at least one "high" asset | With sound | Only if Telegram fails |
| Daily brief without "high", "no alerts today" | Silent | Only if Telegram fails |
| Full scan produced no brief: triage failed or the scan crashed | With sound | Only if Telegram fails |
| Technical errors, snapshots, execution logs | No | Unchanged |

- **Workflow message**: name, direction, quantity, code, order price, last price, "dry run" when relevant, TradingView link if one is stored for the workflow's `index` without its country suffix (`ITP:xpar` gives `ITP`), not for its CFD code. It says "triggered", never "order placed": the engine records a signal and does not send an order.
- **Brief message**: for each "high" asset, by rank, its name, detected patterns, rationale and stored TradingView link; "watch" assets on one line; count of filtered assets; mention when the fallback ranking was used. No `app_url`.
- Messages are plain text (no Markdown or HTML parsing). Notifications and command answers fit in one message of 4,096 characters: "watch" assets are dropped first, then the lowest-ranked "high" assets, then the oldest triggers. The number dropped is shown; header, counts and fallback mention are always kept.
- `telegram_bot_token` and `telegram_chat_id` live in `secrets.yml`. If they are missing, Slack behaves as today.
- Each trigger is recorded before it is notified (today it is the reverse). If it cannot be recorded (DynamoDB error, missing id, direction or type), it is still notified. First or repeat is decided from the triggers recorded before this one; if they cannot be read, the message has sound. A failure of Telegram, Slack or both is logged and never stops the scan, the remaining workflows or the recording. The Telegram call times out after 5 seconds.

- Everything is silent between 22:00 and 07:00 Paris time, and a trigger in that window does not count as the first of the day. Workflows run every 30 minutes from 05:01 to 23:31 UTC, so until 00:31 (winter) or 01:31 (summer) in Paris.
- A crashed scan is also reported in `#errors`, as today. A Lambda timeout is not detected.
- A manual single-asset scan prints its brief in the terminal and notifies neither Telegram nor Slack (today it posts to Slack when it finds something).

## Delivery 2: Commands

| Command | Answer |
|---|---|
| `/jour` | Today's workflow triggers, then today's brief |
| `/workflows` | Every trigger of the day, one line per workflow and direction: name, direction, quantity, code, latest order price, count, first and last time |
| `/alertes` | Today's brief, without TradingView links (the bot cannot read `asset_details`) |

- "Today" is the Paris calendar day.
- The scan runs at 18:15, Monday to Friday. With no brief today, the latest one from the past 7 days is shown with its date, clearly marked as not today's.
- No trigger, or no brief at all, gives an explicit sentence, never an empty answer.
- Any other message from the trader, `/start` or a photo included, returns the list of commands.
- A manual single-asset scan also stores a digest and must not hide the full brief. Digests gain a `full_scan` flag; commands use the most recent digest of the day and ignore those where it is false. Older digests without the flag count as full.
- Recorded triggers gain a `dry_run` flag so that commands can show it. Both flags are additive: no migration.

### Architecture and security

```text
Telegram --HTTPS--> API Gateway (REST) --> bot Lambda --> DynamoDB, read-only, 2 tables
```

1. **Network**: only `POST /telegram`, allowed by resource policy for Telegram's published ranges, `149.154.160.0/20` and `91.108.4.0/22`. A policy change must trigger a redeployment of the API, otherwise it has no effect. This filter reduces noise but does not authenticate the bot, since anyone can point their own bot at this URL: the secret does. Telegram may change its ranges, so check them first if commands stop answering.
2. **Secret**: the `X-Telegram-Bot-Api-Secret-Token` header is compared in constant time with a random secret of at least 32 characters. Missing or wrong: 403, and nothing else is processed.
3. **Sender**: private chat only, and both user id and chat id must match the trader's. Otherwise: empty 200, so that Telegram does not retry.
4. **Permissions**: a dedicated IAM role with `Scan` on `workflow_orders`, `Query` on `alert_digests` and its own logs. No S3 (Saxo tokens), no write, no other table.
5. **Isolation**: a dedicated Docker image whose Dockerfile copies the bot's files one by one, never `COPY . .`. The existing image must not be reused: its `Dockerfile` copies the whole folder, `secrets.yml` included. `./deploy.sh` builds and pushes both images to the existing `k-order` repository, tagged `<date>` and `bot-<date>`, both driven by the single `image-tag` Pulumi value.
6. **No bot token in this Lambda**: the answer is returned in the webhook's HTTP response.
7. **Limits**: throttling at 1 request per second (burst 5) and an AWS budget alert. Throttling is best effort, not a cost guarantee.
8. **Logs**: never the headers, the secret or the message text.

After the sender check, a caught error returns 200 with "service unavailable" and no details, since Telegram repeats non-2xx requests.

**Configuration**: the webhook secret and the trader's id are both encrypted Pulumi config values, because `Pulumi.prd.yaml` is in a public repository. They are passed to the Lambda as environment variables; they are readable by anyone with AWS access to its configuration. A CLI command registers the webhook for `message` updates only: it takes the API URL and the secret as input, and the bot token from `secrets.yml`.

**Accepted risks**: message content goes through Telegram, without end-to-end encryption. If every barrier falls, an attacker can read triggers, briefs, the webhook secret and the trader's id, but cannot write data, reach the Saxo tokens or place an order. A stolen bot token allows fake alerts, webhook hijacking and possibly reading this chat's messages: revoke it in BotFather at the first doubt, never trade on a message alone, and enable two-step verification on Telegram.

### Local test

The image is based on the AWS Lambda Python image, which includes a local runtime emulator. The bot can be run on the PC, bound to `127.0.0.1`, and called with sample API Gateway events wrapping Telegram updates, without deploying or registering a webhook. Like the local API, it reads the real tables through a `docker-compose.yml` service that mounts `~/.aws` read-only and sets `AWS_PROFILE`. Neither the credentials nor the test secret are built into the image. The local profile has more rights than the bot's role, but the bot code only reads. This covers the secret, the sender check and the answers, but not API Gateway (IP filter, throttling) nor the IAM role.

## Constitution deviation (approved 2026-12-30)

**Principle I** (DynamoDB access through `client/`): the bot has its own minimal reader, so that the exposed image carries neither the full client, which can write to every table, nor its dependencies. Criterion 8 guards against drift. Enum values come from `model/enum.py` and `model/enum_with_get_value.py`, copied without `model/__init__.py`, which imports the whole package.

## Acceptance criteria

1. With the PC off, a triggered workflow and the 18:15 brief arrive on Telegram, and not on Slack.
2. With an invalid Telegram token, the same messages arrive on Slack and the triggers are still recorded, even when Slack fails too.
3. `/jour`, `/workflows` and `/alertes` answer within 5 seconds. `/workflows` covers every `workflow_orders` item placed in the current Paris day, or shows how many were dropped to fit.
4. Until today's full brief is stored (normally by 18:35), or at the weekend, `/alertes` shows the last brief with its date.
5. After a manual single-asset scan, `/alertes` still shows the full brief.
6. A call from outside Telegram's ranges is refused before reaching the Lambda. A wrong secret gives 403. Another Telegram user gets no answer.
7. The bot image contains neither `secrets.yml` nor any token, and the bot role is denied access to S3 and to DynamoDB writes.
8. A test builds stored items with the existing DynamoDB client and reads them with the bot, so that the two formats cannot drift apart.
9. The image runs on the PC and answers the three commands with the real data, and handles sample events with a wrong secret and another user.
10. Tests cover: sound on the first trigger after 07:00, including after a night trigger; silence at night and on a repeat; a trigger that cannot be recorded but is still notified; an oversized brief cut in the stated order; a dry-run trigger marked as such; a manual single-asset scan that notifies nobody.
