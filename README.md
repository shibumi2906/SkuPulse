# SkuPulse

**An incident console for e-commerce operations.** SkuPulse turns inventory, sales, ad spend, and fee observations into prioritized incidents with evidence, an operator workflow, and a record of recovery.

[Watch the English demo](docs/demo/skupulse-demo.mp4) · [Read the transcript](docs/demo/transcript.md) · [Start locally](#start-locally) · [Inspect the architecture](docs/architecture.md)

[![SkuPulse Overview showing financial coverage, date and currency filters, and the daily performance chart](docs/images/stage-9-overview.png)](docs/demo/skupulse-demo.mp4)

## From signal to recovery

| Workflow | What SkuPulse does |
| --- | --- |
| **Inventory** | Projects stock 90 days ahead using eligible sales and confirmed arrivals. Shows the first expected shortage, reorder quantity, and the assumptions behind the forecast. |
| **Sales and ads** | Detects ACoS, conversion, and returns anomalies. Reports net revenue, contribution, and advertising ratios with explicit coverage and currency conversion. |
| **Pricing and fees** | Tracks advertised price policy deviations, Featured Offer changes, and confirmed fee or penalty observations. Separates estimated daily exposure from one-time charges. |
| **Incidents** | Keeps an episode and audit trail across repeated syncs. Supports acknowledgement, snoozing, and recovery, with optional Jira delivery and evidence-grounded drafts for operator review. |

<details>
<summary>See the inventory forecast</summary>

![Inventory forecast drawer showing the projected stock curve and first shortage on day 3](docs/images/stage-9-forecast.png)

</details>

## Start locally

With Docker and Compose installed, run:

```sh
docker compose up --build --wait
```

Open [SkuPulse on localhost](http://localhost:8080), then choose **Overview**. The demo seeds 25 listings across two accounts, with 60 closed local dates per listing. It uses mock AI and persistent dry-run Jira issues.

1. Select **Reset demo**, then **Flash sale**. Open **Inventory Runway** and inspect the day-9 stockout for `FLASH-001`.
2. Refresh to check that the episode stays the same. Open the incident to inspect its evidence and copy the replenishment draft.
3. Select **Restock** in **Overview**. The same incident resolves and its dry-run Jira issue moves to **Done**.
4. Use **Ad burn** or **Fee and offer** to explore advertising and charge evidence. Follow the [full demo walkthrough](docs/demo.md).

Use `docker compose down` to stop the stack and keep its volumes.

## Architecture

```mermaid
flowchart LR
    UI["React and TypeScript"] --> Proxy["Nginx"]
    Proxy --> API["FastAPI"]
    API --> DB[("PostgreSQL 16")]
    Worker["Background worker"] --> DB
    Worker --> Integrations["Jira and AI providers"]
    Migrations["Alembic migrations"] --> DB
```

The API validates imports and queues sync jobs. The worker persists forecasts, rule evidence, and incident changes in PostgreSQL. Separate delivery queues handle Jira and AI. The frontend consumes generated TypeScript types from the [OpenAPI contract](docs/openapi.json). See the [API guide](docs/api.md) and [architecture notes](docs/architecture.md).

## Data, modes, and limits

- **Demo** runs on loopback with synthetic data and a reproducible business clock. It requires no paid API keys.
- **Local** uses password-protected sessions and canonical CSV or ZIP imports. Start with the [restricted PostgreSQL profile and operations guide](docs/operations.md). The [data contract](docs/data-contract.md) includes import examples.
- **Live marketplaces** are pending authorized acceptance. Shopify and Amazon adapters are blocked pending access to approved test accounts. See the [connector prerequisites](docs/live-connectors.md).
- Historical totals use account-local calendar dates and direct FX. Missing source values stay unavailable. Drafts require operator review. See the [finance formulas](docs/finance.md) and [compliance rules](docs/compliance.md).

## Verification

The recorded R1 acceptance passed **141 tests**, including PostgreSQL integration, Playwright in clean demo and local stacks, migrations, security checks, and a database restore rehearsal. Backend coverage was **85%** overall and **97%** across domain, analytics, and incidents. The reference sync processed **1,000 listings × 60 dates in 6.13 seconds**. Overview P95 was **388 ms** over 100 local requests after warm-up. [Acceptance record](DEVELOPMENT_STATUS.md#приёмка-этапа-10) · [Benchmark method](docs/operations.md#verification)

To reproduce the checks, install Python 3.12, Node 24.18.0, Docker Compose, and GNU Make. Activate a Python virtual environment, then run:

```sh
python -m pip install -r backend/requirements.lock "pip-audit==2.10.0"
npm --prefix frontend ci
cd frontend && npx playwright install --with-deps --only-shell chromium && cd ..
make demo-check
make check-stage-10
```

Set `SKU_E2E_BROWSER_CHANNEL=msedge` to use an installed Microsoft Edge. See the [specification](SPEC.md) and [development status](DEVELOPMENT_STATUS.md) for release boundaries.
