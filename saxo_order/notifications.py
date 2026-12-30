from slack_sdk import WebClient

from client.telegram_client import TelegramClient
from services.notification_service import NotificationService
from utils.configuration import Configuration


def create_notification_service(
    configuration: Configuration,
) -> NotificationService:
    bot_token = configuration.telegram_bot_token
    return NotificationService(
        slack_client=WebClient(token=configuration.slack_token),
        telegram_client=TelegramClient(bot_token) if bot_token else None,
        telegram_chat_id=configuration.telegram_chat_id,
        app_url=configuration.app_url,
    )
