import asyncio
import os

from slack_sdk import WebClient

from client.saxo_auth_client import SaxoAuthClient
from model.enum import SlackChannel
from saxo_order.commands.alerting import run_alerting
from saxo_order.commands.snapshot import execute_snapshot
from saxo_order.commands.workflow import execute_workflow
from utils.configuration import Configuration
from utils.exception import SaxoException


def handler(event, _):
    try:
        match event.get("command"):
            case "refresh_token":
                configuration = Configuration(os.getenv("SAXO_CONFIG"))
                auth_client = SaxoAuthClient(configuration)
                access_token, refresh_token = asyncio.run(
                    auth_client.refresh_token()
                )
                configuration.save_tokens(access_token, refresh_token)
                return {"result": "ok", "message": "token has been refreshed"}
            case "alerting":
                asyncio.run(run_alerting(os.getenv("SAXO_CONFIG")))
            case "workflows":
                asyncio.run(
                    execute_workflow(
                        os.getenv("SAXO_CONFIG"), only_open_markets=True
                    )
                )
            case "snapshot":
                asyncio.run(execute_snapshot(os.getenv("SAXO_CONFIG")))
            case _:
                raise SaxoException(
                    f"Command {event.get('command')} not found"
                )
    except Exception as e:
        configuration = Configuration(os.getenv("SAXO_CONFIG"))
        slack_client = WebClient(token=configuration.slack_token)
        slack_client.chat_postMessage(
            channel=SlackChannel.ERRORS.value,
            text=f"Command {event.get('command')} fails:\n```{e}```",
        )
        return {"result": "ko", "message": "can't refresh the token"}
    return {"result": "ok"}
