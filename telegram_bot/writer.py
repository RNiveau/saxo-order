from typing import Any

from botocore.exceptions import ClientError

from telegram_bot.reader import Item


class DynamoDBWriter:
    """Creates workflows, and nothing else (spec 033).

    See the "Internet-Exposed Bot" exception of the constitution.
    """

    def __init__(self, dynamodb_resource: Any) -> None:
        self._workflows = dynamodb_resource.Table("workflows")

    def create_workflow(self, workflow: Item) -> None:
        """Does nothing when the workflow exists: the trader clicked twice,
        or Telegram sent the click again."""
        try:
            self._workflows.put_item(
                Item=workflow, ConditionExpression="attribute_not_exists(id)"
            )
        except ClientError as e:
            code = e.response.get("Error", {}).get("Code")
            if code != "ConditionalCheckFailedException":
                raise
