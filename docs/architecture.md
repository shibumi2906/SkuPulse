# Architecture

SkuPulse is a modular monolith with an HTTP API and a separate worker process built from the same backend image. PostgreSQL persists the workspace, simulation time and revocable sessions. Nginx serves the React application and proxies the same-origin API. The database and API have no published ports.

```mermaid
flowchart LR
    Browser -->|localhost:8080| Web[Nginx + SPA]
    Web -->|/api/v1| API[FastAPI]
    API --> DB[(PostgreSQL 16)]
    Worker --> DB
    Migrate[Alembic + bootstrap] --> DB
```

The one-shot migrate service applies the current schema and seeds the workspace. Readiness verifies the current migration heads and workspace. Stage 1 exposes health, session endpoints and workspace time/settings. See [ADR 001](adr/001-foundation.md) for scope, clocks and authentication.

Stage 2 adds the catalog and canonical data import. PostgreSQL composite foreign keys enforce workspace boundaries across accounts, listings and observations. The importer validates canonical CSV and ZIP data before storage. Commit serializes writes per workspace, records the source receipt and applies natural-key upserts in one transaction. Demo bootstrap loads the deterministic catalog into a fresh demo workspace. See the [data contract](data-contract.md) for coverage, import rules and sample data.

Stage 3 adds PostgreSQL inventory jobs, leased execution and a single worker scheduler. API commands enqueue jobs for the workspace. The worker reads persisted synthetic or CSV observations and writes every completed forecast with its rule evidence. Scenario input changes, audit records and forecast results share the completion transaction. Read endpoints select completed job results for the requested scope. See [Inventory Runway](inventory.md) for the rollout and operational controls.

Stage 4 evaluates incidents after rules in the same completion transaction. A workspace row lock serializes evaluations and versioned operator actions. Incident events record the timeline, and pending outbox rows capture delivery intents. See the [incident engine](incidents.md) for episode and workflow behavior.

Stage 5 runs Jira delivery and polling in a separate worker loop. A leased outbox row records the intent before a network mutation, and uncertain outcomes enter read-only reconciliation. Jira links, dry-run issues, and webhook receipts persist in PostgreSQL. See the [Jira setup guide](jira-setup.md) for configuration and operations.

Stage 6 persists the daily brief and analysis intents in the sync transaction. A separate leased worker validates provider selections and renders advice from structured evidence outside the sync transaction. Evidence hashes, prompt versions and per-run call reservations are durable. See the [AI walkthrough](ai-walkthrough.md) for the provider and grounding details.

Stage 7 writes finalized financial inputs and anomaly evidence alongside each listing result. The same run captures its direct FX rates, so changing currency or date range reads a consistent snapshot. Sales and ads use the existing incident, Jira and AI services. See [Sales, Ads & Finance](finance.md).

The release Compose rehearsal separates migration and runtime credentials, checks the restricted runtime role, repeats migrations and restores a backup into a separate database. See [operations](operations.md) and [ADR 003](adr/003-runtime-database-role.md).
