# Read the Lambda Logs from a Cloud Session

**Created**: 2027-01-01 | **Status**: Draft | **Track**: Standard (single page)

## Need

The trader works mostly from the phone, in Claude Code cloud sessions. The `cloudwatch-logs` server of `.mcp.json` starts there, but every call fails: the profile `saxo-logs` only exists on the PC, and the session holds no AWS credentials, only the placeholder `proxy-injected`.

**Out of scope**: any other AWS access (DynamoDB, Lambda, metrics, alarms), deploying from a cloud session, the `saxo-analysis` server, and the PC setup, which does not change.

## Decisions

1. **The session never holds the key.** It is saved as an AWS SigV4 network secret of the cloud environment. The session signs with the placeholder and the proxy signs again with the real key.
2. **A dedicated IAM user**, `k-order-logs-cloud`, created with its access key by Pulumi. It shares one policy definition with the role `k-order-logs-reader`, so both follow when a Lambda is added or renamed: log queries on the workflows, alerting, snapshot and bot Lambdas. `refresh_token` stays excluded. The role itself cannot be used: the proxy signs every request with the saved key, so the rights of an assumed role would not apply.
3. **One host**: the secret is limited to `logs.eu-west-1.amazonaws.com`.
4. **A cloud environment for this repository**, `saxo-order`, rather than `Default`, which every repository uses. Network access stays unrestricted, as today.
5. **The profile is created by the setup script** of that environment, which adds `saxo-logs` to `~/.aws/credentials` with the placeholder as both keys. `.mcp.json` does not change: setting `AWS_PROFILE` to `default` or to an empty value does not work with this server.

## Setup

| Step | Who | Where |
|---|---|---|
| 1. Add the user and its key to Pulumi, and the cloud setup to the README | Claude | Pull request |
| 2. Merge, run `./deploy.sh`, then print both keys with `pulumi stack output` | User | PC |
| 3. Create the environment and its setup script | Claude, approved by the user | Cloud session |
| 4. Save the secret: type AWS SigV4, both keys, the host of decision 3 | User | Environment settings, in the browser |
| 5. Start a new session on this environment and check the criteria | User and Claude | Cloud session |

The PC is only needed for this setup, and to replace the key. Daily use needs the phone only.

**To confirm first, before writing the code**: the AWS SigV4 type is documented for Claude Tag, not explicitly for the environments of Claude Code. If the form does not offer it, stop and review this spec: an environment variable would let the session read the key, which decision 1 refuses.

## Security

- **Accepted risk**: a long-lived key exists, while the PC needs none. If misused, it only gives access to the logs of these Lambdas and to the cost of the queries, billed by the amount of logs scanned.
- **Revocation**: remove the key from Pulumi and deploy, then delete the secret from the environment. In an emergency, disable the key in the AWS console first.
- **Key handling**: never pasted in the chat, committed, or set as an environment variable. It is stored encrypted in the Pulumi state, like the key of the existing user, and its secret part is a secret output.
- **`profile_name`**: the README rule to refuse calls that set it stays, for the PC.

## Constitution

No deviation: every AWS resource is created by Pulumi and deployed with `./deploy.sh` (Principle IV).

## Acceptance criteria

1. In a new cloud session, with the PC off, a query through the `cloudwatch-logs` server returns log lines of the alerting Lambda.
2. A query on the logs of `refresh_token` is denied, as is a call to metrics or alarms.
3. The real key appears nowhere in the session: neither in the environment variables nor in `~/.aws`.
4. On the PC, the server works as before, and the deployment does not change the rights of the role.
5. The README describes the cloud setup, the key replacement and the revocation.
