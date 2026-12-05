import asyncio
from typing import Dict, List, Optional

from cachetools import TTLCache

from client.gsheet_client import GSheetClient
from client.saxo_client import SaxoClient
from model import Account, Currency, Direction, ReportOrder, Signal, Strategy
from saxo_order.service import calculate_currency, calculate_taxes
from utils.configuration import Configuration
from utils.logger import Logger

logger = Logger.get_logger("report_service")


class LongTermSheetError(Exception):
    pass


class ReportService:
    """Service for handling trading report operations."""

    def __init__(self, client: SaxoClient, configuration: Configuration):
        self.client = client
        self.configuration = configuration
        self.currencies_rate = configuration.currencies_rate
        self.gsheet_client = GSheetClient(
            key_path=configuration.gsheet_creds_path,
            spreadsheet_id=configuration.spreadsheet_id,
            long_term_sheet_name=configuration.long_term_sheet_name,
        )
        # Cache for report data with 5 min TTL
        self._report_cache: TTLCache[str, List[ReportOrder]] = TTLCache(
            maxsize=128, ttl=300
        )
        # Cache for account data with 5 min TTL
        self._account_cache: TTLCache[str, Account] = TTLCache(
            maxsize=128, ttl=300
        )

    async def _find_account(self, account_identifier: str) -> Account:
        """
        Find account by either AccountId or DisplayName.

        Args:
            account_identifier: Either AccountId or DisplayName

        Returns:
            Account object with full details including DisplayName

        Raises:
            ValueError: If account not found
        """
        if account_identifier in self._account_cache:
            return self._account_cache[account_identifier]
        logger.debug(
            f"Cache MISS for _find_account({account_identifier}) "
            f"- fetching from Saxo API"
        )
        account = await self._fetch_account(account_identifier)
        self._account_cache[account_identifier] = account
        return account

    async def _fetch_account(self, account_identifier: str) -> Account:
        accounts_data = await self.client.get_accounts()
        accounts = accounts_data.get("Data", [])

        # Try to find by AccountId first
        account_dict = next(
            (
                acc
                for acc in accounts
                if acc["AccountId"] == account_identifier
            ),
            None,
        )

        # If not found, try to find by DisplayName
        if not account_dict:
            for acc in accounts:
                try:
                    account_key = acc["AccountKey"]
                    account = await self.client.get_account(account_key)
                    if account.name == account_identifier:
                        return account
                except Exception:
                    continue

        if not account_dict:
            raise ValueError(f"Account {account_identifier} not found")

        # Return full account details with DisplayName
        return await self.client.get_account(account_dict["AccountKey"])

    async def get_orders_report(
        self, account_id: str, from_date: str
    ) -> List[ReportOrder]:
        """
        Get orders report for a specific account from a given date.

        Args:
            account_id: Saxo account ID or DisplayName
            from_date: Start date in YYYY-MM-DD format

        Returns:
            List of ReportOrder objects
        """
        cache_key = f"{account_id}:{from_date}"
        if cache_key in self._report_cache:
            return self._report_cache[cache_key]
        logger.debug(
            f"Cache MISS for get_orders_report({account_id}, {from_date}) "
            f"- fetching from Saxo API"
        )
        account = await self._find_account(account_id)
        orders = await self.client.get_report(account, from_date)
        self._report_cache[cache_key] = orders
        return orders

    def convert_order_to_eur(
        self, order: ReportOrder
    ) -> tuple[float, float, Optional[float], Optional[float]]:
        """
        Convert order prices to EUR if needed.

        Returns:
            Tuple of (price_eur, total_eur, price_original, total_original)
        """
        if order.currency == Currency.EURO:
            return (
                order.price,
                order.price * order.quantity,
                None,
                None,
            )

        # Convert to EUR
        converted_order = calculate_currency(order, self.currencies_rate)
        return (
            converted_order.price,
            converted_order.price * order.quantity,
            order.price,
            order.price * order.quantity,
        )

    def calculate_summary(self, orders: List[ReportOrder]) -> Dict:
        """
        Calculate summary statistics for orders.

        Args:
            orders: List of ReportOrder objects

        Returns:
            Dictionary with summary statistics
        """
        total_orders = len(orders)
        total_volume_eur = 0.0
        total_fees_eur = 0.0
        buy_orders = 0
        buy_volume_eur = 0.0
        sell_orders = 0
        sell_volume_eur = 0.0

        for order in orders:
            # Convert to EUR
            price_eur, total_eur, _, _ = self.convert_order_to_eur(order)
            total_volume_eur += total_eur

            # Calculate taxes
            taxes = calculate_taxes(order)
            total_fees_eur += taxes.cost + taxes.taxes

            # Count by direction
            if order.direction and order.direction == Direction.BUY:
                buy_orders += 1
                buy_volume_eur += total_eur
            else:
                sell_orders += 1
                sell_volume_eur += total_eur

        return {
            "total_orders": total_orders,
            "total_volume_eur": round(total_volume_eur, 2),
            "total_fees_eur": round(total_fees_eur, 2),
            "buy_orders": buy_orders,
            "buy_volume_eur": round(buy_volume_eur, 2),
            "sell_orders": sell_orders,
            "sell_volume_eur": round(sell_volume_eur, 2),
        }

    async def create_gsheet_order(
        self,
        account_id: str,
        order: ReportOrder,
        stop: Optional[float] = None,
        objective: Optional[float] = None,
        strategy: Strategy = None,  # type: ignore
        signal: Signal = None,  # type: ignore
        comment: Optional[str] = None,
        long_term: bool = False,
        long_term_comment: Optional[str] = None,
    ):
        """
        Create a new order entry in Google Sheets.

        Args:
            account_id: Saxo account ID
            order: ReportOrder object
            stop: Stop loss price
            objective: Target price
            strategy: Trading strategy (required)
            signal: Trading signal (required)
            comment: Additional comment
            long_term: Also append a row referencing the journal row in the
                long-term portfolio tab
            long_term_comment: Comment of the long-term portfolio row

        Raises:
            ValueError: If strategy or signal is not provided
        """
        if not strategy:
            raise ValueError(
                "Strategy is required when creating a new position"
            )
        if not signal:
            raise ValueError("Signal is required when creating a new position")

        # Get account with full details including DisplayName
        account = await self._find_account(account_id)

        # Update order with user inputs
        order.stop = stop
        order.objective = objective
        order.strategy = strategy.value  # type: ignore
        order.signal = signal.value  # type: ignore
        order.comment = comment
        order.open_position = True

        # Calculate taxes
        order.taxes = calculate_taxes(order)

        # Convert to EUR if needed
        report_order = calculate_currency(order, self.currencies_rate)
        if not isinstance(report_order, ReportOrder):
            raise TypeError(
                "calculate_currency must return a ReportOrder for a "
                "ReportOrder input"
            )

        # Create in Google Sheets
        result = await asyncio.to_thread(
            self.gsheet_client.create_order,
            account=account,
            order=report_order,
            original_order=order,
        )

        if long_term:
            base_row: Optional[int] = None
            try:
                base_row = self.gsheet_client.get_appended_row(result)
                await asyncio.to_thread(
                    self.gsheet_client.append_long_term_row,
                    base_row,
                    long_term_comment,
                )
            except Exception as e:
                location = (
                    f"at line {base_row} of "
                    if base_row is not None
                    else "(unknown line) in "
                )
                raise LongTermSheetError(
                    f"Order created {location}"
                    f"'{self.gsheet_client.sheet_name}' but the row could "
                    f"not be added to "
                    f"'{self.gsheet_client.long_term_sheet_name}': {e}"
                ) from e

    async def update_gsheet_order(
        self,
        account_id: str,
        order: ReportOrder,
        line_number: int,
        close: bool = False,
        stopped: bool = False,
        be_stopped: bool = False,
        stop: Optional[float] = None,
        objective: Optional[float] = None,
        strategy: Optional[Strategy] = None,
        signal: Optional[Signal] = None,
        comment: Optional[str] = None,
    ):
        """
        Update an existing order entry in Google Sheets.

        Args:
            account_id: Saxo account ID
            order: ReportOrder object
            line_number: Sheet row number to update
            close: Whether to close the position
            stopped: Whether order was stopped out
            be_stopped: Whether order was break-even stopped
            stop: Optional updated stop loss
            objective: Optional updated target
            strategy: Optional updated strategy enum
            signal: Optional updated signal enum
            comment: Optional updated comment
        """
        # Update order with user inputs
        if stop is not None:
            order.stop = stop
        if objective is not None:
            order.objective = objective
        if strategy is not None:
            order.strategy = strategy.value  # type: ignore
        if signal is not None:
            order.signal = signal.value  # type: ignore
        if comment is not None:
            order.comment = comment

        # Position is closed if close=True, regardless of stopped/be_stopped
        order.open_position = not close
        order.stopped = stopped
        order.be_stopped = be_stopped
        order.taxes = calculate_taxes(order)

        # Convert to EUR if needed
        report_order = calculate_currency(order, self.currencies_rate)
        if not isinstance(report_order, ReportOrder):
            raise TypeError(
                "calculate_currency must return a ReportOrder for a "
                "ReportOrder input"
            )

        # Update in Google Sheets
        await asyncio.to_thread(
            self.gsheet_client.update_order,
            order=report_order,
            original_order=order,
            line_to_update=line_number,
        )
