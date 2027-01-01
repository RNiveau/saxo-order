# Read the Lambda Logs from a Cloud Session

**Created**: 2027-01-01 | **Status**: Draft | **Track**: Standard (single page)

## Need

The trader works mostly from the phone, in Claude Code cloud sessions. The `cloudwatch-logs` server of `.mcp.json` starts there, but every call fails: the profile `saxo-logs` only exists on the PC, and the session holds no AWS credentials, only the placeholder `proxy-injected`.

**Out of scope**: any other AWS access (DynamoDB, Lambda, metrics, alarms), deploying from a cloud session, the `saxo-analysis` server, and the PC setup, which does not change.

## Decisions

1. **The session never holds the key.** It is saved as an AWS SigV4 network secret of the cloud environment. The session signs with the placeholder and the proxy signs again with the real key.
2. **A dedicated IAM user**, `k-order-logs-cloud`, with the same policy as the role `k-order-logs-reader`: log queries on the workflows, alerting, snapshot and bot Lambdas. `refresh_token` stays excluded. The role itself cannot be used: the proxy signs every request with the saved key, so the rights of an assumed role would not apply.
3. **One host**: the secret is limited to `logs.eu-west-1.amazonaws.com`.
4. **A cloud environment for this repository**, `saxo-order`, rather than `Default`, which every repository uses. Network access stays unrestricted, as today.
5. **The profile is created by the setup script** of that environment, which adds `saxo-logs` to `~/.aws/credentials` with the placeholder as both keys. `.mcp.json` does not change: setting `AWS_PROFILE` to `default` or to an empty value does not work with this server.

## Setup

| Step | Who | Where |
|---|---|---|
| 1. Create the user and its access key, with the policy copied from the role | User | AWS console |
| 2. Create the environment and its setup script | Claude, approved by the user | Cloud session |
| 3. Save the secret: type AWS SigV4, both keys, the host of decision 3 | User | Environment settings, in the browser |
| 4. Start a new session on this environment and check the criteria | User and Claude | Cloud session |
| 5. Document the cloud setup in the README | Claude | Pull request |

**To confirm at step 3, before creating the key**: the AWS SigV4 type is documented for Claude Tag, not explicitly for the environments of Claude Code. If the form does not offer it, stop and review this spec: an environment variable would let the session read the key, which decision 1 refuses.

## Security

- **Accepted risk**: a long-lived key exists, while the PC needs none. If misused, it only gives access to the logs of these Lambdas and to the cost of the queries, billed by the amount of logs scanned.
- **Revocation**: disable the key in the AWS console; the secret can then be deleted from the environment.
- **Key handling**: never pasted in the chat, committed, or set as an environment variable.
- **`profile_name`**: the README rule to refuse calls that set it stays, for the PC.

## Constitution

**Deviation from Principle IV** (AWS resources only through Pulumi, no manual console change): the user is created in the console, so that the setup can be done from the phone. Consequence: its policy does not follow the role's when a Lambda is added or renamed, and must be updated by hand. The README will say so. Moving the user to Pulumi later remains possible.

## Acceptance criteria

1. In a new cloud session, with the PC off, a query through the `cloudwatch-logs` server returns log lines of the alerting Lambda.
2. A query on the logs of `refresh_token` is denied, as is a call to metrics or alarms.
3. The real key appears nowhere in the session: neither in the environment variables nor in `~/.aws`.
4. On the PC, the server works as before, with no change to its setup.
5. The README describes the cloud setup, the revocation and the manual policy update.
