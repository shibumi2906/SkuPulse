# Inventory Runway · R0.1

Open **Overview** for the last completed inventory forecast, current job progress, data quality and counts of at-risk SKUs. **Inventory Runway** shows live API results with account, risk, priority and text filters. Select a SKU to open the 90-day projection, dated receipts and evidence. In **Data & Settings**, edit stockout eligibility or data freshness thresholds and run **Refresh inventory** to evaluate the new rule version.

## Forecast

SkuPulse evaluates one account-local calendar per listing. Seven- and 30-day windows end on the last closed business date. Only finalized in-stock sales days contribute to velocity. The default thresholds are five and 20 eligible days, respectively. Demand uses the weighted seven- and 30-day averages (60% and 40%), or the 30-day average with low confidence. When velocity is zero, days of supply are unavailable and sufficient fresh data produces healthy risk. Unknown and stale data produce unknown risk.

The first curve point uses the stock snapshot for day zero. Zero stock with positive demand is an immediate shortage. Future confirmed receipts are included before the day's demand. Same-day remaining receipts carry an unverified ETA warning because the day-zero stock comes from the snapshot. Overdue, unconfirmed and unknown-ETA shipments are outside the projection. Reserved inventory is already excluded from available stock, and the aggregate reported inbound count stays outside the dated shipment calculation. Daily unmet demand does not accrue as physical negative inventory.

Reorder uses physical stock after the lead-day demand. It finds the largest buffer-adjusted deficit in the cover window, accounts for eligible receipts inside that window and rounds a positive order to the minimum and pack size. A shortage on or before the lead day requires expediting. Exposure labels use the listing currency and the realized net unit revenue for the first full projected shortage day. Day-zero immediate depletion has no quantified exposure. Contribution exposure requires all cost components.

Inventory freshness uses the latest snapshot within the business instant. Sales freshness uses the local close of the latest finalized sales date. Supported scopes with missing or old data emit DATA_STALE results for their account and dataset. Unsupported capabilities produce unknown evidence. The freshness threshold defaults to 36 business hours. A rule configuration edit increments its version, and forecast evidence retains the evaluated inputs and versions.

## Job runtime and simulator

Only the worker runs APScheduler. Manual, scheduled and simulator runs share a workspace slot and the same inventory pipeline. Scheduler timestamps use real time. The worker coalesces missed schedules to the latest eligible instant. Each run persists its own business instant. Technical leases expire after 60 seconds and heartbeat every 15 seconds. A unique lease token fences every progress update and completion. Transient failures have a maximum of three attempts with jittered delays after the first and second failures. The documented third interval has no fourth attempt in this stage. The worker stops accepting work on SIGTERM and allows the active run to finish within its timeout.

Use **Reset demo**, **Flash sale**, then **Restock** under Overview. Reset restores the configured demo clock and the tracked synthetic changes. The two scenarios advance the simulation clock one minute each to preserve snapshot chronology. Reset removes only simulation-owned snapshots and restores scenario-modified synthetic metrics. Operator imports and previous run history are preserved.

| Step | FLASH-001 stock | Expected outcome |
| --- | --- | --- |
| Reset demo | 240 | Healthy, 24 days of supply and first shortage on day 25 |
| Flash sale | 130 | Critical, first shortage on day 9, expedite required, one active stockout incident |
| Refresh inventory | 130 | Same forecast and incident on the unchanged snapshot and business clock |
| Restock | 1,030 | Healthy, with the same incident resolved |

![FLASH-001 critical forecast after applying Flash sale](images/stage-3-inventory.png)

Use `make check-stage-4` for forecasts, migration, PostgreSQL job and incident tests, plus browser acceptance in both modes. See the [incident workflow](incidents.md) for actions and timeline behavior.

