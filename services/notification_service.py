import datetime
from typing import Dict, List, Optional

from slack_sdk import WebClient

from client.telegram_client import TelegramClient
from model import AlertDigest, Order, Workflow
from model.enum import AssetType, SlackChannel
from services.alert_triage_service import format_slack_digest
from services.notification_formatter import (
    format_brief_message,
    format_workflow_message,
    format_workflow_slack,
    high_assets,
    truncate,
)
from services.workflow_trigger_service import PARIS
from utils.exception import TelegramException
from utils.logger import Logger

DAY_START = datetime.time(7)
NIGHT_START = datetime.time(22)


def _now_paris() -> datetime.datetime:
    return datetime.datetime.now(PARIS)


class NotificationService:
    """Sends the trader's notifications to Telegram, or to Slack.

    Without Telegram configuration Slack gets its historical messages. With
    it, Slack only gets the Telegram text when Telegram fails. No method
    raises when a message cannot be delivered.
    """

    def __init__(
        self,
        slack_client: WebClient,
        telegram_client: Optional[TelegramClient] = None,
        telegram_chat_id: Optional[str] = None,
        app_url: str = "",
    ) -> None:
        self.logger = Logger.get_logger("notification_service")
        self.slack_client = slack_client
        self.telegram_client = telegram_client
        self.telegram_chat_id = telegram_chat_id
        self.app_url = app_url

    def notify_workflow(
        self,
        workflow: Workflow,
        order: Order,
        last_price: float,
        asset_type: Optional[str] = None,
        tradingview_url: Optional[str] = None,
        previous_triggers: Optional[List[int]] = None,
    ) -> None:
        """previous_triggers: timestamps of the triggers of this workflow
        recorded before this one, empty when they cannot be read."""
        self._notify(
            text=format_workflow_message(
                workflow, order, last_price, tradingview_url
            ),
            channel=(
                SlackChannel.WORKFLOWS_STOCK
                if asset_type == AssetType.STOCK
                else SlackChannel.WORKFLOWS
            ),
            silent=self._already_triggered_today(previous_triggers or []),
            slack_text=format_workflow_slack(workflow, order, last_price),
        )

    def notify_brief(
        self, digest: AlertDigest, tradingview_links: Dict[str, str]
    ) -> None:
        self._notify(
            text=format_brief_message(digest, tradingview_links),
            channel=SlackChannel.STOCK,
            silent=not high_assets(digest),
            slack_text=format_slack_digest(digest, self.app_url),
        )

    def notify_no_alerts(self, text: str) -> None:
        self._notify(
            text=text,
            channel=SlackChannel.STOCK,
            silent=True,
            slack_text=text,
        )

    def notify_no_brief(self, reason: str) -> None:
        """Slack was never told about a missing brief, so without Telegram
        configuration it still is not."""
        self._notify(
            text=f"⚠️ No daily brief today: {reason}",
            channel=SlackChannel.STOCK,
            silent=False,
            slack_text=None,
        )

    def notify_asset_check(self, text: str, asset_found: bool) -> None:
        self._notify(
            text=text,
            channel=SlackChannel.WORKFLOWS,
            silent=asset_found,
            slack_text=text,
        )

    def report_error(self, text: str) -> None:
        self._post_to_slack(SlackChannel.ERRORS, text)

    def _notify(
        self,
        text: str,
        channel: SlackChannel,
        silent: bool,
        slack_text: Optional[str],
    ) -> None:
        if self.telegram_client is None or self.telegram_chat_id is None:
            if slack_text is not None:
                self._post_to_slack(channel, slack_text)
            return

        text = truncate(text)
        try:
            self.telegram_client.send_message(
                self.telegram_chat_id,
                text,
                silent=silent or self._is_night(_now_paris()),
            )
        except TelegramException as e:
            self.logger.error(f"Falling back to Slack: {e}")
            self._post_to_slack(channel, text)
        except Exception as e:
            # The message may hold the request URL, hence the bot token
            self.logger.error(f"Falling back to Slack: {type(e).__name__}")
            self._post_to_slack(channel, text)

    def _post_to_slack(self, channel: SlackChannel, text: str) -> None:
        try:
            self.slack_client.chat_postMessage(
                channel=channel.value, text=text
            )
        except Exception as e:
            self.logger.error(f"Slack message to {channel} failed: {e}")
            if channel != SlackChannel.ERRORS:
                self.report_error(
                    f"Slack message to {channel.value} failed: {e}\n{text}"
                )

    def _is_night(self, now: datetime.datetime) -> bool:
        return not DAY_START <= now.time() < NIGHT_START

    def _already_triggered_today(self, previous_triggers: List[int]) -> bool:
        day_start = datetime.datetime.combine(
            _now_paris().date(), DAY_START, tzinfo=PARIS
        ).timestamp()
        return any(placed_at >= day_start for placed_at in previous_triggers)
