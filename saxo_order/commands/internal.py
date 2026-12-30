# flake8: noqa: W291

import asyncio
import json
import re

import click
from click.core import Context
from slack_sdk import WebClient

from api.services.backtest.cache_migration import CacheMigration
from client.aws_client import S3Client
from client.client_helper import map_data_to_candles
from client.saxo_client import SaxoClient
from client.telegram_client import TelegramClient
from engines.workflow_loader import load_workflows
from model import AssetType, TradeLevel, UnitTime
from saxo_order.async_utils import create_dynamodb_client, run_async
from saxo_order.commands import catch_exception
from utils.configuration import Configuration
from utils.exception import SaxoException, TelegramException
from utils.json_util import dumps_indicator
from utils.logger import Logger

logger = Logger.get_logger("internal")

WEBHOOK_URL_PATTERN = re.compile(r"https://\S+/telegram")
WEBHOOK_SECRET_PATTERN = re.compile(r"[A-Za-z0-9_-]{32,256}")


@click.command
@click.pass_context
@catch_exception(handle=SaxoException)
@run_async
async def refresh_stocks_list(ctx: Context):
    configuration = Configuration(ctx.obj["config"])

    stocks = [
        "Accor",
        "Air liquide",
        "Airbus",
        "Arcelormittal",
        "Axa",
        "BNP",
        "Bouygues",
        "Capgemini",
        "Carrefour",
        "Crédit Agricole",
        "Danone",
        "Dassault Systemes",
        "Edenred",
        "Engie",
        "Essilor",
        "Eurofins",
        "Hermes",
        "Kering",
        "Legrand",
        "Loreal",
        "LVMH",
        "Michelin",
        "Orange",
        "Pernod-Ricard",
        "Publicis",
        "Renault",
        "Safran",
        "Saint gobain",
        "Sanofi",
        "Schneider",
        "Societe Generale",
        "Stellantis",
        "STMicroelectronics",
        "Teleperformance",
        "Thales",
        "Total",
        "Unibail",
        "Veolia",
        "Vinci",
        "Vivendi",
        "Air france klm",
        "Alstom",
        "Arkema",
        "Biomerieux",
        "Bureau veritas",
        "Eiffage",
        "Euronext",
        "Forvia",
        "Gecina",
        "Getlink",
        "Klepierre",
        "Pluxee",
        "Rexel",
        "Sartorius stedim biotech",
        "Scor se",
        "Sodexo",
        "Soitec",
        "Solvay",
        "Valeo",
        "Worldline",
        "Alten",
        "Amundi",
        "Aperam",
        "Argan",
        "Atos",
        "Ald",
        "Beneteau",
        "Bic",
        "Bollore",
        "Carmila",
        #        "Cgg",
        "Coface",
        "Covivio",
        "Dassault aviation",
        "Derichebourg",
        "Elior",
        "Elis",
        "Eramet",
        "Eurazeo",
        "Euroapi",
        "Eutelsat",
        "Fdj",
        "Groupe adp",
        "Gtt",
        "Icade",
        "Id logistics",
        "Imerys",
        "Interparfums",
        "Ipsen",
        "Ipsos",
        "Jcdecaux",
        "Lectra",
        "Metropole TV",
        "Maurel & prom",
        "Mercialys",
        "Mersen",
        "Neoen",
        "Nexans",
        "Nexity",
        "Orpea",
        "Plastic omnium",
        "Remy cointreau",
        "Rubis",
        "Seb",
        "Solutions 30",
        "Sopra steria group",
        "Spie",
        "Technip energies",
        "Tf1",
        "Trigano",
        "Ubisoft",
        "Vallourec",
        "Valneva se",
        "Verallia",
        "Vicat",
        "Virbac",
        "Vusiongroup",
        "Wendel",
        "X-fab",
    ]
    async with SaxoClient(configuration) as client:
        records = []
        for stock in stocks:
            results = await client.search(stock, AssetType.STOCK)
            if len(results) > 1:
                results = list(
                    filter(
                        lambda x: "xpar" in x.symbol
                        or "xams" in x.symbol
                        or "xnas" in x.symbol,
                        results,
                    )
                )
            if len(results) >= 1:
                records.append(
                    {
                        "name": results[0].description,
                        "code": results[0].symbol,
                        "saxo_uic": results[0].identifier,
                    }
                )
            else:
                records.append({"name": stock})
                print(f"Doesn't find {stock}")
    print(json.dumps(records))


@click.command()
@click.pass_context
@catch_exception(handle=SaxoException)
@click.option(
    "--code",
    type=str,
    required=True,
    help="Stock code",
    prompt="What is the stock code ?",
)
@run_async
async def get_gpt_prompt(ctx: Context, code: str):
    configuration = Configuration(ctx.obj["config"])
    async with SaxoClient(configuration) as saxo_client:
        asset = await saxo_client.get_asset(code, "xpar")
        candles = await saxo_client.get_historical_data(
            asset_type=asset["AssetType"],
            saxo_uic=asset["Identifier"],
            horizon=1440,
            count=150,
        )
    candles = map_data_to_candles(candles, ut=UnitTime.D)
    prompt = f"""
You are an expert in swing and short-term trading.

I will give you a list of daily candlesticks with the following format for the stock {asset["Description"]}:

{{
    "lower": float, 
    "higher": float, 
    "open": float, 
    "close": float, 
    "ut": str,
    "date": datetime.datetime
}}
Each candle includes date, open, high, low, close and unit time.

I want you to analyze the entire series and deliver a clear, structured swing long scenario as if you were a professional market technician.

Please provide:
- A global market structure/context analysis
- A bullish swing trade scenario based on the support
- Suggested entry, stop, and target levels (T1, T2, T3) and when to set the break-even
- A summary table with key levels
- A psychological interpretation of the price/volume behavior

Be concise, sharp, and professional. No fluff or unnecessary explanations.

Here is the data:
{dumps_indicator(candles)}
"""
    print(prompt)


@click.command()
@click.pass_context
@catch_exception(handle=SaxoException)
@run_async
async def technical(ctx: Context):
    configuration = Configuration(ctx.obj["config"])
    # from services.candles_service import CandlesService

    # candles_service = CandlesService(SaxoClient(configuration))
    # candles = candles_service.build_hour_candles(
    #     "DAX.I", "CAC.I", UnitTime.H4, 7, 15, 1000, 0)
    # print(candles)
    # DAX.I, CAC40.I, US500.I

    # from client.client_helper import map_data_to_candles
    # candles = candles_service.build_hour_candles(
    #     "US500.I",
    #     "US500.I",
    #     UnitTime.H1,
    #     13,
    #     20,
    #     750,
    #     30,
    #     datetime.datetime(2024, 7, 29, 14),
    # )
    # print(candles)
    async with SaxoClient(configuration) as saxo_client:
        asset = await saxo_client.get_asset("nke", "xnys")
        candles = await saxo_client.get_historical_data(
            asset_type=asset["AssetType"],
            saxo_uic=asset["Identifier"],
            horizon=30,
            count=40,
        )
    print(candles)
    # print(dumps_indicator(candles))
    # with open("tests/services/files/candles_viridien.obj", "w") as f:
    #     f.write(str(candles))
    # should return 03/03 and 06/03

    # print(candles)

    from client.client_helper import map_data_to_candles
    from model import UnitTime
    from services.congestion_indicator import calculate_congestion_indicator

    candles = map_data_to_candles(candles, ut=UnitTime.D)
    # with open("tests/services/files/candles_beneteau.obj", "w") as f:
    #     f.write(str(candles))

    # with open("tests/services/files/candles_viridien.obj", "w") as f:
    #     f.write(str(candles))
    congestion = calculate_congestion_indicator(candles)
    print(f"Congestion indicator: {congestion}")

    # asset = saxo_client.get_asset("gle", "xpar")
    # candles = saxo_client.get_historical_data(
    #     asset_type=asset["AssetType"],
    #     saxo_uic=asset["Identifier"],
    #     horizon=1440,
    #     count=100,
    #     date=datetime.datetime(2025, 3, 5),
    # )
    # # candles = candles[:-3]    # print(candles)
    # candles = map_data_to_candles(candles, ut=UnitTime.D)
    # congestion = calculate_congestion_indicator(candles)
    # print(f"Congestion indicator: {congestion}")

    # from client.client_helper import map_data_to_candles

    # candles = map_data_to_candles(candles, ut=UnitTime.D)
    # print(candles)
    # print(len(candles))
    # macd0lag(candles)
    # from services.indicator_service import slope_percentage
    # print(slope_percentage(0, 29.65260, 10, 29.53320))


@click.command()
@click.pass_context
@click.option(
    "--direction",
    type=click.Choice(["from", "to"]),
    required=True,
    default="from",
    help="Sync workflows.yml between aws and local",
    prompt="What is the sync direction ? (from aws, to aws)",
)
@catch_exception(handle=SaxoException)
def sync_workflows(ctx: Context, direction: str):
    if S3Client.is_aws_context() is False:
        print("Configure aws token first")
        raise click.Abort()
    aws_client = S3Client()
    if direction == "from":
        workflows_yml = aws_client.get_workflows()
        with open("workflows.yml", "w") as file:
            file.write(workflows_yml)
    else:
        with open("workflows.yml", "r") as file:
            aws_client.save_workflows(file.read())

    configuration = Configuration(ctx.obj["config"])
    workflows = asyncio.run(load_workflows())
    slack_client = WebClient(token=configuration.slack_token)
    slack_message = "Workflows currently active:\n```"
    for workflow in workflows:
        if workflow.enable is True:
            slack_message += (
                f"{workflow.name} {workflow.conditions[0].indicator}\n"
            )
    slack_client.chat_postMessage(
        channel="#current-workflows",
        text=f"{slack_message}```",
    )
    print("Workflows file is synchronized")


@click.command()
@click.option(
    "--dry-run",
    is_flag=True,
    default=False,
    help="Show what would be migrated without writing anything",
)
@catch_exception(handle=SaxoException)
@run_async
async def migrate_backtest_cache(dry_run: bool):
    """Re-key the backtest raw-candle cache from the per-definition v1 key
    onto the v2 (instrument, session) key, collapsing the duplicate copies
    the definitions used to keep of the same candles. Idempotent: a second
    run finds nothing left on v1."""
    async with create_dynamodb_client() as dynamodb_client:
        migration = CacheMigration(dynamodb_client, logger)
        plan = await migration.build_plan()

        print(f"v1 entries found:      {plan.v1_entries}")
        print(f"  of those, mappable:  {len(plan.deletes)}")
        print(f"v2 entries to write:   {len(plan.writes)}")
        print(f"duplicates collapsed:  {plan.duplicates_removed}")
        print(f"already covered by v2: {len(plan.already_present)}")
        print(f"rows left untouched:   {plan.skipped}")
        if plan.orphans:
            print(
                f"orphans left in place: {len(plan.orphans)} "
                f"(unknown definition: {sorted(set(plan.orphans))})"
            )

        if dry_run:
            print("\nDry run, nothing written.")
            return
        if not plan.writes and not plan.deletes:
            print("\nNothing to migrate.")
            return

        result = await migration.apply(plan)
        print(
            f"\nWritten: {result.written}, deleted: {result.deleted}, "
            f"write failures: {result.write_failures}, "
            f"delete failures: {result.delete_failures}"
        )
        if result.write_failures:
            print(
                "Some days were not migrated; their v1 entries were kept. "
                "Re-run to finish."
            )
        elif result.delete_failures:
            print(
                "Every day was migrated, but some v1 entries could not be "
                "removed. Re-run to clean them up."
            )


@click.command()
@click.option(
    "--full-trading",
    is_flag=True,
    default=False,
    help="Request the FullTradingAndChat trade level for this session",
)
@click.pass_context
@catch_exception(handle=SaxoException)
@run_async
async def session_capabilities(ctx: Context, full_trading: bool):
    """Show the Saxo session capabilities (trade level) of the current
    token, and optionally request full trading rights."""
    configuration = Configuration(ctx.obj["config"])
    async with SaxoClient(configuration) as client:
        capabilities = await client.get_session_capabilities()
        print(f"Session capabilities: {json.dumps(capabilities)}")
        if not full_trading:
            return
        if capabilities.get("TradeLevel") == TradeLevel.FULL_TRADING_AND_CHAT:
            print("Session already has full trading rights")
            return
        await client.set_trade_level(TradeLevel.FULL_TRADING_AND_CHAT)
        capabilities = await client.get_session_capabilities()
        print(f"Session capabilities after update: {json.dumps(capabilities)}")


@click.command()
@click.option(
    "--url",
    type=str,
    required=True,
    help="URL of the bot, given by the telegram_webhook_url Pulumi output",
    prompt="What is the webhook URL ?",
)
@click.pass_context
@catch_exception(handle=TelegramException)
def register_telegram_webhook(ctx: Context, url: str):
    """Make Telegram send the bot's messages to the deployed Lambda. The
    secret is only prompted for, so that it never lands in the shell
    history."""
    if WEBHOOK_URL_PATTERN.fullmatch(url) is None:
        raise click.BadParameter("must be https and end with /telegram")
    secret = click.prompt("What is the webhook secret ?", hide_input=True)
    if WEBHOOK_SECRET_PATTERN.fullmatch(secret) is None:
        raise click.BadParameter(
            "the secret must have 32 to 256 characters among A-Z a-z 0-9 _ -"
        )
    bot_token = Configuration(ctx.obj["config"]).telegram_bot_token
    if bot_token is None:
        raise TelegramException("telegram_bot_token is missing in secrets.yml")
    TelegramClient(bot_token).set_webhook(url, secret)
    print("Webhook registered")
