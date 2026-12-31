import time
from typing import Any, Dict, List

import httpx

from client.aws_client import DynamoDBClient
from client.saxo_client import SaxoClient
from services.notification_service import NotificationService
from utils.exception import AssetNotFound
from utils.logger import Logger

# The check must leave the run enough time. Calls are never cancelled: one of
# them may be saving refreshed Saxo tokens.
MAX_CHECK_SECONDS = 60


class AssetCheckService:
    """Checks the assets of the workflows created from Telegram, since the
    bot has no access to Saxo (spec 033)."""

    def __init__(
        self,
        saxo_client: SaxoClient,
        dynamodb_client: DynamoDBClient,
        notification_service: NotificationService,
    ) -> None:
        self.logger = Logger.get_logger("asset_check_service")
        self.saxo_client = saxo_client
        self.dynamodb_client = dynamodb_client
        self.notification_service = notification_service

    async def check_pending_workflows(self) -> None:
        """Never raises: what could not be checked waits for the next run."""
        try:
            deadline = time.monotonic() + MAX_CHECK_SECONDS
            for workflow in await self.dynamodb_client.get_all_workflows():
                if not workflow.get("asset_check_pending"):
                    continue
                if time.monotonic() >= deadline:
                    self.logger.warning("No time left to check the assets")
                    return
                await self._check_safely(workflow)
        except Exception as e:
            self.logger.error(
                f"Asset check interrupted: {type(e).__name__}: {e}"
            )

    async def _check_safely(self, workflow: Dict[str, Any]) -> None:
        try:
            await self._check(workflow)
        except httpx.TransportError:
            # Saxo is unreachable: each call would take minutes to fail
            raise
        except Exception as e:
            self.logger.error(
                f"Can't check the asset of {workflow.get('name')}: "
                f"{type(e).__name__}: {e}"
            )

    async def _check(self, workflow: Dict[str, Any]) -> None:
        found: List[str] = []
        errors: List[str] = []
        for code in dict.fromkeys((workflow["index"], workflow["cfd"])):
            try:
                asset = await self.saxo_client.get_asset(code)
                found.append(f"{code}: {asset.get('Description') or '?'}")
            except AssetNotFound as e:
                errors.append(str(e))

        if not await self.dynamodb_client.resolve_asset_check(
            workflow["id"], asset_found=not errors
        ):
            return
        if errors:
            title = f"⚠️ Workflow disabled, wrong asset: {workflow['name']}"
        else:
            title = f"✅ Asset checked: {workflow['name']}"
        self.notification_service.notify_asset_check(
            "\n".join([title, *(errors or found)]), asset_found=not errors
        )
