# Jira integration

## Try the demo

Start the local Compose demo and open **Overview**. Reset the demo, apply **Flash sale**, and open the **FLASH-001** incident. The **Jira** panel shows the persistent dry-run issue key and its status. **Refresh inventory** keeps the same issue. **Restock** moves that issue to Done after the business incident resolves. The integration settings show the configured mode and queue counts. Demo uses dry-run even when live settings are present.

## Configure Jira Cloud

Choose **local** application mode and `JIRA_MODE=live`. Supply the HTTPS origin of the Jira Cloud tenant (for example `https://example.atlassian.net`), `JIRA_PROJECT_KEY`, `JIRA_EMAIL`, `JIRA_API_TOKEN`, and `JIRA_ISSUE_TYPE`. Values belong in the server environment or local ignored `.env`. Use a dedicated test project to verify configuration. Confirm the account can browse the project. Creating issues and comments or transitioning issues requires the respective permission.

Live writes require explicit server opt-in with `JIRA_LIVE_WRITES=true`. Configure `JIRA_WARNING_PRIORITY_ID`, `JIRA_CRITICAL_PRIORITY_ID`, and `JIRA_DONE_STATUS_ID` using the project's actual Jira IDs. `JIRA_OPEN_STATUS_ID` and `JIRA_PROGRESS_STATUS_ID` map Jira reopen observations. For auto-close also set `JIRA_DONE_TRANSITION_ID` and `JIRA_AUTO_CLOSE=true`. Workspace settings can turn an enabled auto-close policy off. On each create the connector validates the issue type, available fields and priority. Mandatory fields without defaults require a compatible issue screen or project.

The connector uses Jira Cloud REST v3 enhanced search, create metadata, ADF descriptions and comments, and status/transition IDs. [Enhanced search](https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-issue-search/) · [Issue metadata and transitions](https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-issues/)

## Handle delivery problems

Jira deliveries run separately from the inventory worker transaction. A partial refresh can contain complete inventory results with Jira intents still queued. The health panel and incident detail show the current delivery status.

- Fix credentials or permissions for 401/403. Then use **Retry Jira** on the incident. Rate-limit retries honor Retry-After.
- **Reconcile with Jira** performs read-only checks for an uncertain create or comment. Automatic reconciliation runs after 15, 60 and 300 seconds, as successive delays. An unresolved attempt remains available for operator reconciliation. The worker searches for the original issue label or comment marker before proceeding.
- To attach an existing Jira issue, add its episode's `ska-…` correlation label in the configured project and use **Link a Jira issue**. The worker verifies project and correlation using Jira. The label is also present on an issue created by a successful request whose response was lost.
- Remote Done can update the workflow while the business incident remains active. The detail page shows the mismatch. For the remote workflow, use the issue in Jira to make an explicit transition.
- Stop the Compose worker to pause outbound processing. Requests Jira already received remain effective. Pending events and leases persist across restarts.

Three safe delivery attempts include the initial request and up to two retries, with delays centered on two and ten seconds. Existing stage-4 create/update/resolve events for a resolved episode without a link are skipped when first processed. Resolve operations for linked issues honor the auto-close policy.

## Optional signed webhook

Configure a Jira Cloud admin webhook for issue changes on a trusted public HTTPS local-mode deployment. Point it at `/api/v1/webhooks/jira` and configure the same secret in Jira and `JIRA_WEBHOOK_SECRET`. The endpoint validates the raw request's `X-Hub-Signature`, the Jira project and an existing issue link. The delivery identifier, or a body hash when absent, deduplicates deliveries. Incoming deliveries schedule a fetch of the current Jira issue. The worker ignores older Jira observations and polls every 300 seconds by default when no webhook arrives. [Jira webhook signing and delivery identifiers](https://developer.atlassian.com/cloud/jira/platform/webhooks/)

## Verification

Run `make check-stage-5`. The suite uses real PostgreSQL, persistent dry-run, mocked Jira HTTP responses, and isolated Compose browser stacks. Live smoke requires a separate authorized Jira test project and credentials.
