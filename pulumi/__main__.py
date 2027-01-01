import bot
import dynamodb
import ecr
import iam
import lambda_
import pulumi_aws as aws
import s3
import scheduler

import pulumi

caller_identity = aws.get_caller_identity()
user, access_key = iam.k_order_user()
bucket = s3.bucket()
lambda_role = iam.lambda_role()
scheduler_role = iam.scheduler_role(caller_identity.account_id)
ecr_repository = ecr.ecr_repository()
indicator_table = dynamodb.indicator_table()
watchlist_table = dynamodb.watchlist_table()
asset_details_table = dynamodb.asset_details_table()
alerts_table = dynamodb.alerts_table()
workflows_table = dynamodb.workflows_table()
workflow_orders_table = dynamodb.workflow_orders_table()
alert_digests_table = dynamodb.alert_digests_table()
backtest_candle_cache_table = dynamodb.backtest_candle_cache_table()
refresh_token_lambda = ecr_repository.repository_url.apply(
    lambda repository_url: lambda_.resfreh_token_lambda(
        repository_url, lambda_role.arn
    )
)
alerting_lambda = ecr_repository.repository_url.apply(
    lambda repository_url: lambda_.alerting_lambda(
        repository_url, lambda_role.arn
    )
)
workflow_lambda = ecr_repository.repository_url.apply(
    lambda repository_url: lambda_.workflows_lambda(
        repository_url, lambda_role.arn
    )
)
snapshot_lambda = ecr_repository.repository_url.apply(
    lambda repository_url: lambda_.snapshot_lambda(
        repository_url, lambda_role.arn
    )
)

iam.dynamodb_policy(
    [
        indicator_table,
        watchlist_table,
        asset_details_table,
        alerts_table,
        workflows_table,
        workflow_orders_table,
        alert_digests_table,
        backtest_candle_cache_table,
    ],
    lambda_role,
)
iam.user_dynamodb_policy(
    [
        indicator_table,
        watchlist_table,
        asset_details_table,
        alerts_table,
        workflows_table,
        workflow_orders_table,
        alert_digests_table,
        backtest_candle_cache_table,
    ],
    user,
)

pulumi.Output.all(
    refresh_token_lambda.arn,
    alerting_lambda.arn,
    workflow_lambda.arn,
    snapshot_lambda.arn,
).apply(
    lambda args: iam.scheduler_role_policy(
        scheduler_role.id, [args[0], args[1], args[2], args[3]]
    )
)
pulumi.Output.all(
    lambda_arn=alerting_lambda.arn, role_arn=scheduler_role.arn
).apply(
    lambda args: scheduler.alerting_schedule(
        args["lambda_arn"], args["role_arn"]
    )
)

pulumi.Output.all(
    lambda_arn=workflow_lambda.arn, role_arn=scheduler_role.arn
).apply(
    lambda args: scheduler.workflows_schedule(
        args["lambda_arn"], args["role_arn"]
    )
)

pulumi.Output.all(
    lambda_arn=refresh_token_lambda.arn, role_arn=scheduler_role.arn
).apply(
    lambda args: scheduler.refresh_token_schedule(
        args["lambda_arn"], args["role_arn"]
    )
)

pulumi.Output.all(
    lambda_arn=snapshot_lambda.arn, role_arn=scheduler_role.arn
).apply(
    lambda args: scheduler.snapshot_schedule(
        args["lambda_arn"], args["role_arn"]
    )
)

pulumi.Output.all(
    bucket_id=bucket.id, lambda_arn=lambda_role.arn, user_arn=user.arn
).apply(
    lambda args: s3.bucket_policy(
        args["bucket_id"], [args["lambda_arn"], args["user_arn"]]
    )
)

lambda_.log_group("refresh_token", refresh_token_lambda)
lambda_.log_group("alerting", alerting_lambda)
lambda_.log_group("workflows", workflow_lambda)
lambda_.log_group("snapshot", snapshot_lambda)

# Not refresh_token: it handles the Saxo tokens.
readable_lambdas = [alerting_lambda, workflow_lambda, snapshot_lambda]

if bot.is_configured("telegram-webhook-secret", "telegram-trader-id"):
    telegram_bot_lambda = bot.bot_lambda(
        ecr_repository.repository_url,
        workflow_orders_table,
        alert_digests_table,
        workflows_table,
    )
    pulumi.export("telegram_webhook_url", bot.bot_api(telegram_bot_lambda))
    readable_lambdas.append(telegram_bot_lambda)

if bot.is_configured("budget-email", "budget-amount-usd"):
    bot.budget_alert()

logs_reader_role = iam.logs_reader_role(
    caller_identity.account_id, readable_lambdas
)
logs_cloud_access_key = iam.logs_cloud_user(
    caller_identity.account_id, readable_lambdas
)

pulumi.export("logs_reader_role_arn", logs_reader_role.arn)
pulumi.export("logs_cloud_access_key_id", logs_cloud_access_key.id)
pulumi.export("logs_cloud_secret_access_key", logs_cloud_access_key.secret)
pulumi.export("refresh_token_lambda_arn", refresh_token_lambda.arn)
pulumi.export("alerting_lambda_arn", alerting_lambda.arn)
pulumi.export("lambda_role_arn", lambda_role.arn)
pulumi.export("scheduler_role_arn", scheduler_role.arn)
pulumi.export("bucket_name", bucket.id)
pulumi.export(
    "bucket_url",
    pulumi.Output.concat("http://", bucket.bucket_regional_domain_name),
)
pulumi.export("repository_url", ecr_repository.repository_url)
pulumi.export("account_id", caller_identity.account_id)
pulumi.export("user_arn", user.arn)
pulumi.export("access_key_id", access_key.id)
pulumi.export("secret_access_key", access_key.secret)
pulumi.export("indicator_table_name", indicator_table.name)
pulumi.export("watchlist_table_name", watchlist_table.name)
pulumi.export("asset_details_table_name", asset_details_table.name)
pulumi.export("alerts_table_name", alerts_table.name)
pulumi.export("workflows_table_name", workflows_table.name)
pulumi.export("workflow_orders_table_name", workflow_orders_table.name)
pulumi.export("alert_digests_table_name", alert_digests_table.name)
pulumi.export(
    "backtest_candle_cache_table_name", backtest_candle_cache_table.name
)
