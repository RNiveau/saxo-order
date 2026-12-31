from typing import Any, Dict

import requests

from utils.exception import TelegramException
from utils.logger import Logger

API_URL = "https://api.telegram.org"
MAX_MESSAGE_LENGTH = 4096
CONNECT_AND_READ_TIMEOUT_SECONDS = (2, 3)


class TelegramClient:
    def __init__(self, bot_token: str) -> None:
        self.logger = Logger.get_logger("telegram_client")
        self._bot_token = bot_token

    def send_message(
        self, chat_id: str, text: str, silent: bool = False
    ) -> None:
        self._call(
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": text,
                "disable_notification": silent,
                "link_preview_options": {"is_disabled": True},
            },
        )

    def set_webhook(self, url: str, secret_token: str) -> None:
        self._call(
            "setWebhook",
            {
                "url": url,
                "secret_token": secret_token,
                "allowed_updates": ["message", "callback_query"],
            },
        )

    def _call(self, method: str, payload: Dict[str, Any]) -> None:
        """The URL holds the bot token, and requests puts the URL in its
        error messages: the original exception must never be exposed."""
        try:
            response = requests.post(
                f"{API_URL}/bot{self._bot_token}/{method}",
                json=payload,
                timeout=CONNECT_AND_READ_TIMEOUT_SECONDS,
            )
        except requests.RequestException as e:
            raise TelegramException(
                f"Telegram {method} failed: {type(e).__name__}"
            ) from None

        if not response.ok:
            raise TelegramException(
                f"Telegram {method} failed with HTTP "
                f"{response.status_code}: {self._description(response)}"
            )

    def _description(self, response: requests.Response) -> str:
        try:
            return str(response.json().get("description", ""))
        except (ValueError, AttributeError):
            return ""
