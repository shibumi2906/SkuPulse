# Incident engine

The inventory worker evaluates stockout risk per listing and freshness per supported account dataset. Open **Incidents** from Overview or follow the incident link in Inventory Runway. The detail page shows the current business and workflow states, rule evidence, estimated exposure, and the episode timeline.

| Event or action | Business state | Workflow |
| --- | --- | --- |
| First confirmed risk | Active | Open |
| Acknowledge or start work | Active | Acknowledged or In progress |
| Snooze until a future time | Active | Snoozed, with notifications suppressed |
| Dismiss with a reason | Active | Dismissed, with notifications suppressed |
| Close workflow with a reason | Active | Done |
| Confirmed recovery | Resolved | Done, or Dismissed for a currently dismissed episode |

Snooze and dismissal can end on an evaluated expiry or a severity increase from Warning to Critical. Unsnooze restores the previous workflow. A dismissal without an expiry applies until escalation or confirmed recovery. Supply an explicit reason when dismissing or closing a workflow. The timeline and audit log retain it. A healthy, fresh result resolves inventory incidents. An unknown result adds a data-quality warning and leaves the business state active. A new confirmed occurrence after recovery opens the next episode.

The browser uses `/incidents/{id}` for saved detail links. The API provides list, detail, paginated events, and `POST /api/v1/incidents/{id}/actions`. Actions require a session, CSRF token, and `expected_version`. Stale versions return 409. `CLOSE_WORKFLOW` requires `reason` and records `WORKFLOW_CLOSED`. Confirmed recovery records a separate `RESOLVED` event. Snooze requires an offset-aware `until` timestamp. The UI interprets its time input in the browser's local timezone. Expiry is evaluated against the business clock during sync.

Analytics, incident state, timeline, outbox and job completion share one database transaction. The worker serializes evaluation with operator actions on the workspace. PostgreSQL enforces one active episode per fingerprint. An equivalent observation replay produces no additional timeline or outbox entry. The Jira dispatcher processes queued events separately and publishes delivery status to the incident. See the [Jira setup guide](jira-setup.md) for retries and reconciliation.

Sort order is business state, severity, comparable exposure in workspace currency, first seen and ID. Exposure conversion uses the account-local evaluation date and rates up to seven days old. Original amounts and currency are shown. Incidents with missing impact or conversion appear after comparable amounts within their severity.

## Verify in demo

Reset the demo, apply **Flash sale**, and open the **FLASH-001** incident. Refresh inventory and confirm the same episode has only its original detection event. Acknowledge it, snooze it, then choose **Close workflow** and enter a reason. The detail remains active with workflow Done. Run **Restock** from Overview and reopen the saved detail URL to see the same episode resolved. A reset restores the synthetic inputs and preserves incident history. A fresh Flash sale can create the next episode.

Run `make check-stage-5` for API, migration, PostgreSQL, UI and browser checks with regression coverage.
