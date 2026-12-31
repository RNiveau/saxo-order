import hashlib
import json
import re

import pulumi_aws as aws

import pulumi

FUNCTION_NAME = "telegram-bot"
STAGE_NAME = "prod"
ROUTE = "telegram"

# https://core.telegram.org/bots/webhooks
TELEGRAM_IP_RANGES = ["149.154.160.0/20", "91.108.4.0/22"]


WEBHOOK_SECRET_PATTERN = re.compile(r"[A-Za-z0-9_-]{32,256}")


def is_configured(*names: str) -> bool:
    """Tell whether an optional part of the stack must be deployed.

    None of its values: skipped, so that the rest can still be deployed.
    Only some of them: refused, since it is a mistake.
    """
    config = pulumi.Config()
    missing = [name for name in names if config.get_secret(name) is None]
    if not missing:
        return True
    if len(missing) < len(names):
        raise pulumi.RunError(f"Missing config: {', '.join(missing)}")
    pulumi.log.warn(f"Not deployed, config not set: {', '.join(names)}")
    return False


def _check_webhook_secret(secret: str) -> str:
    if WEBHOOK_SECRET_PATTERN.fullmatch(secret) is None:
        raise pulumi.RunError(
            "telegram-webhook-secret must have 32 to 256 characters "
            "among A-Z a-z 0-9 _ -"
        )
    return secret


def _check_trader_id(trader_id: str) -> str:
    if re.fullmatch(r"[0-9]+", trader_id) is None:
        raise pulumi.RunError("telegram-trader-id must be a number")
    return trader_id


def bot_lambda(
    repository_url: pulumi.Output[str],
    workflow_orders_table: aws.dynamodb.Table,
    alert_digests_table: aws.dynamodb.Table,
    workflows_table: aws.dynamodb.Table,
) -> aws.lambda_.Function:
    config = pulumi.Config()
    log_group = aws.cloudwatch.LogGroup(
        "telegram-bot-logs",
        name=f"/aws/lambda/{FUNCTION_NAME}",
        retention_in_days=30,
    )
    role = _role(
        log_group, workflow_orders_table, alert_digests_table, workflows_table
    )

    return aws.lambda_.Function(
        "telegram-bot",
        name=FUNCTION_NAME,
        role=role.arn,
        image_uri=pulumi.Output.concat(
            repository_url, ":bot-", config.require("image-tag")
        ),
        memory_size=512,
        timeout=15,
        environment=aws.lambda_.FunctionEnvironmentArgs(
            variables={
                "TELEGRAM_WEBHOOK_SECRET": config.require_secret(
                    "telegram-webhook-secret"
                ).apply(_check_webhook_secret),
                "TELEGRAM_TRADER_ID": config.require_secret(
                    "telegram-trader-id"
                ).apply(_check_trader_id),
            }
        ),
        package_type="Image",
    )


def _role(
    log_group: aws.cloudwatch.LogGroup,
    workflow_orders_table: aws.dynamodb.Table,
    alert_digests_table: aws.dynamodb.Table,
    workflows_table: aws.dynamodb.Table,
) -> aws.iam.Role:
    role = aws.iam.Role(
        "telegram-bot-role",
        assume_role_policy=json.dumps(
            {
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Principal": {"Service": "lambda.amazonaws.com"},
                        "Action": "sts:AssumeRole",
                    }
                ],
            }
        ),
    )
    aws.iam.RolePolicy(
        "telegram-bot-role-policy",
        role=role.id,
        policy=pulumi.Output.json_dumps(
            {
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Action": "dynamodb:Scan",
                        "Resource": workflow_orders_table.arn,
                    },
                    {
                        "Effect": "Allow",
                        "Action": "dynamodb:Query",
                        "Resource": alert_digests_table.arn,
                    },
                    {
                        "Effect": "Allow",
                        "Action": "dynamodb:PutItem",
                        "Resource": workflows_table.arn,
                    },
                    {
                        "Effect": "Allow",
                        "Action": [
                            "logs:CreateLogStream",
                            "logs:PutLogEvents",
                        ],
                        "Resource": pulumi.Output.concat(log_group.arn, ":*"),
                    },
                ],
            }
        ),
    )
    return role


def bot_api(function: aws.lambda_.Function) -> pulumi.Output[str]:
    """Expose the bot on a single route and return its URL."""
    api = aws.apigateway.RestApi(
        "telegram-bot-api",
        endpoint_configuration=aws.apigateway.RestApiEndpointConfigurationArgs(
            types="REGIONAL"
        ),
    )
    route_arn = pulumi.Output.concat(
        api.execution_arn, f"/{STAGE_NAME}/POST/{ROUTE}"
    )
    policy_document = pulumi.Output.json_dumps(
        {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Effect": "Allow",
                    "Principal": "*",
                    "Action": "execute-api:Invoke",
                    "Resource": route_arn,
                    "Condition": {
                        "IpAddress": {"aws:SourceIp": TELEGRAM_IP_RANGES}
                    },
                }
            ],
        }
    )
    policy = aws.apigateway.RestApiPolicy(
        "telegram-bot-api-policy",
        rest_api_id=api.id,
        policy=policy_document,
    )
    resource = aws.apigateway.Resource(
        "telegram-bot-route",
        rest_api=api.id,
        parent_id=api.root_resource_id,
        path_part=ROUTE,
    )
    method = aws.apigateway.Method(
        "telegram-bot-post",
        rest_api=api.id,
        resource_id=resource.id,
        http_method="POST",
        authorization="NONE",
    )
    integration = aws.apigateway.Integration(
        "telegram-bot-integration",
        rest_api=api.id,
        resource_id=resource.id,
        http_method=method.http_method,
        integration_http_method="POST",
        type="AWS_PROXY",
        uri=function.invoke_arn,
    )
    aws.lambda_.Permission(
        "telegram-bot-api-permission",
        action="lambda:InvokeFunction",
        function=function.name,
        principal="apigateway.amazonaws.com",
        source_arn=route_arn,
    )

    # A resource policy only applies once the API is deployed again.
    deployment = aws.apigateway.Deployment(
        "telegram-bot-deployment",
        rest_api=api.id,
        triggers={
            "redeployment": pulumi.Output.all(
                policy_document, resource.id, method.id, integration.uri
            ).apply(
                lambda parts: hashlib.sha256(
                    json.dumps(parts).encode()
                ).hexdigest()
            )
        },
        opts=pulumi.ResourceOptions(depends_on=[policy, method, integration]),
    )
    stage = aws.apigateway.Stage(
        "telegram-bot-stage",
        rest_api=api.id,
        deployment=deployment.id,
        stage_name=STAGE_NAME,
    )
    aws.apigateway.MethodSettings(
        "telegram-bot-throttling",
        rest_api=api.id,
        stage_name=stage.stage_name,
        method_path="*/*",
        settings=aws.apigateway.MethodSettingsSettingsArgs(
            throttling_rate_limit=1,
            throttling_burst_limit=5,
            logging_level="OFF",
            data_trace_enabled=False,
        ),
    )
    return pulumi.Output.concat(stage.invoke_url, f"/{ROUTE}")


def budget_alert() -> aws.budgets.Budget:
    config = pulumi.Config()
    return aws.budgets.Budget(
        "monthly-budget",
        budget_type="COST",
        limit_amount=config.require("budget-amount-usd"),
        limit_unit="USD",
        time_unit="MONTHLY",
        notifications=[
            aws.budgets.BudgetNotificationArgs(
                comparison_operator="GREATER_THAN",
                threshold=threshold,
                threshold_type="PERCENTAGE",
                notification_type=notification_type,
                subscriber_email_addresses=[
                    config.require_secret("budget-email")
                ],
            )
            for notification_type, threshold in [
                ("ACTUAL", 80),
                ("FORECASTED", 100),
            ]
        ],
    )
