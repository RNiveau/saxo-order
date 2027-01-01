from typing import List

import pulumi_aws as aws

import pulumi


def lambda_role() -> aws.iam.Role:
    assume_role_policy = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Effect": "Allow",
                "Principal": {"Service": "lambda.amazonaws.com"},
                "Action": "sts:AssumeRole",
            }
        ],
    }

    lambda_role = aws.iam.Role(
        "lambda-assume-role",
        assume_role_policy=pulumi.Output.json_dumps(assume_role_policy),
    )

    aws.iam.RolePolicyAttachment(
        "lambda-basic-execution",
        role=lambda_role.name,
        policy_arn="arn:aws:iam::aws:policy/service-role/"
        "AWSLambdaBasicExecutionRole",
    )

    return lambda_role


def scheduler_role(account_id: str) -> aws.iam.Role:
    return aws.iam.Role(
        "scheduler-role",
        assume_role_policy=f"""{{
            "Version": "2012-10-17",
            "Statement": [
                {{
                    "Action": "sts:AssumeRole",
                    "Principal": {{
                        "Service": "scheduler.amazonaws.com"
                    }},
                    "Effect": "Allow",
                    "Condition": {{
                    "StringEquals": {{
                        "aws:SourceAccount": "{account_id}"
                    }}
                }}
                }}
            ]
        }}""",
    )


def scheduler_role_policy(role_id: int, lambda_arns: List[str]) -> None:
    s = ""
    for arn in lambda_arns:
        if s != "":
            s += ","
        s += '"' + arn + '","' + arn + ':*"'
    aws.iam.RolePolicy(
        "scheduler-role-policy",
        role=role_id,
        policy=f"""{{
    "Version": "2012-10-17",
    "Statement": [
        {{
            "Effect": "Allow",
            "Action": [
                "lambda:InvokeFunction"
            ],
            "Resource": [
                {s}
            ]
        }}
    ]    }}""",
    )


def dynamodb_policy(
    dynamodb_tables: List[aws.dynamodb.Table], lambda_role: aws.iam.Role
) -> None:
    import json

    lambda_policy = aws.iam.Policy(
        "lambdaPolicy",
        description="A policy to allow Lambda to access DynamoDB",
        policy=pulumi.Output.all(
            *[table.arn for table in dynamodb_tables]
        ).apply(
            lambda arns: json.dumps(
                {
                    "Version": "2012-10-17",
                    "Statement": [
                        {
                            "Action": [
                                "dynamodb:Query",
                                "dynamodb:Scan",
                                "dynamodb:GetItem",
                                "dynamodb:PutItem",
                                "dynamodb:UpdateItem",
                                "dynamodb:DeleteItem",
                                "dynamodb:BatchWriteItem",
                            ],
                            "Effect": "Allow",
                            "Resource": arns,
                        }
                    ],
                }
            )
        ),
    )

    aws.iam.RolePolicyAttachment(
        "lambdaPolicyAttachment",
        role=lambda_role.name,
        policy_arn=lambda_policy.arn,
    )


def k_order_user() -> tuple:
    user = aws.iam.User("k-order")
    access_key = aws.iam.AccessKey("k-order-accesskey", user=user.name)
    return user, access_key


def user_dynamodb_policy(
    dynamodb_tables: List[aws.dynamodb.Table], user: aws.iam.User
) -> None:
    import json

    user_policy = aws.iam.Policy(
        "userDynamoDBPolicy",
        description="A policy to allow k-order user to access DynamoDB",
        policy=pulumi.Output.all(
            *[table.arn for table in dynamodb_tables]
        ).apply(
            lambda arns: json.dumps(
                {
                    "Version": "2012-10-17",
                    "Statement": [
                        {
                            "Action": [
                                "dynamodb:Query",
                                "dynamodb:Scan",
                                "dynamodb:GetItem",
                                "dynamodb:PutItem",
                                "dynamodb:UpdateItem",
                                "dynamodb:DeleteItem",
                                "dynamodb:BatchWriteItem",
                            ],
                            "Effect": "Allow",
                            "Resource": arns,
                        }
                    ],
                }
            )
        ),
    )

    aws.iam.UserPolicyAttachment(
        "userDynamoDBPolicyAttachment",
        user=user.name,
        policy_arn=user_policy.arn,
    )


def _logs_reader_policy(
    account_id: str, functions: List[aws.lambda_.Function]
) -> pulumi.Output[str]:
    log_groups = [
        pulumi.Output.concat(
            f"arn:aws:logs:{aws.config.region}:{account_id}:log-group:"
            "/aws/lambda/",
            function.name,
        )
        for function in functions
    ]
    return pulumi.Output.json_dumps(
        {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Effect": "Allow",
                    "Action": "logs:StartQuery",
                    "Resource": [
                        pulumi.Output.concat(log_group, suffix)
                        for log_group in log_groups
                        for suffix in ("", ":*")
                    ],
                },
                {
                    "Effect": "Allow",
                    "Action": [
                        "logs:DescribeLogGroups",
                        "logs:DescribeQueryDefinitions",
                        "logs:GetQueryResults",
                        "logs:ListLogAnomalyDetectors",
                        "logs:StopQuery",
                    ],
                    "Resource": "*",
                },
            ],
        }
    )


def logs_reader_role(
    account_id: str, functions: List[aws.lambda_.Function]
) -> aws.iam.Role:
    """Role assumed on the PC to read the logs of these functions only.

    A role rather than a user: it needs no key of its own.
    """
    role = aws.iam.Role(
        "logs-reader-role",
        name="k-order-logs-reader",
        assume_role_policy=pulumi.Output.json_dumps(
            {
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Principal": {
                            "AWS": f"arn:aws:iam::{account_id}:root"
                        },
                        "Action": "sts:AssumeRole",
                    }
                ],
            }
        ),
    )
    aws.iam.RolePolicy(
        "logs-reader-role-policy",
        role=role.id,
        policy=_logs_reader_policy(account_id, functions),
    )
    return role


def logs_cloud_user(
    account_id: str, functions: List[aws.lambda_.Function]
) -> tuple[aws.iam.User, aws.iam.AccessKey]:
    """User whose key signs the log queries of the Claude Code cloud sessions.

    A user rather than the role: the proxy of these sessions signs every
    request with one saved key, so it cannot use an assumed role.
    """
    user = aws.iam.User("logs-cloud-user", name="k-order-logs-cloud")
    aws.iam.UserPolicy(
        "logs-cloud-user-policy",
        user=user.name,
        policy=_logs_reader_policy(account_id, functions),
    )
    access_key = aws.iam.AccessKey("logs-cloud-user-accesskey", user=user.name)
    return user, access_key
