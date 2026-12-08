# AI intelligence and daily brief

## Run the portfolio demo

1. Start the Compose stack with `docker compose up --build` and open Overview at `http://localhost:8080/#overview`.
2. Choose **Reset demo**, confirm, then click **Flash sale**. The daily brief links to the newly detected stockout.
3. Follow **Inventory shortage risk**. The incident shows the dry-run Jira key and the AI analysis. Compare the facts with the persisted stock forecast. Use **Copy draft** to copy the subject and body of the replenishment request.
4. Return to Overview and click **Restock**. Reopen the same incident by its URL. Its business status is Resolved and the same dry-run Jira issue is Done. The daily brief reports no active incidents.

![Overview daily brief after Flash sale](images/stage-6-analysis-brief.png)

![Grounded incident analysis and replenishment draft](images/stage-6-analysis.png)

## Configure a provider

The default `LLM_PROVIDER=mock` renders deterministic advice. Demo mode always selects mock. For local mode, set `LLM_PROVIDER=openai` or `gemini`, configure `LLM_MODEL` with a structured-output-capable model, and provide `OPENAI_API_KEY` or `GEMINI_API_KEY` in the server environment. Data & Settings shows the effective provider, model, and persisted delivery outcomes. The application sends one independent structured request at a time. [OpenAI Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs) · [Gemini GenerateContent](https://ai.google.dev/api/generate-content)

Provider input consists of typed evidence values, an anonymous listing reference, and available evidence IDs and actions. A response selects existing evidence, supported hypotheses and approved actions. The application writes explanations and a draft from local templates. It supplies the reorder quantity and estimated receipt date from the recorded calculation. The draft is advisory and copied as plain text. The worker can append an analysis event to the timeline and has no action path for changing risk, business status or the supplier's order.

## Delivery and caching

Analysis work is persisted with the incident, evidence hash and prompt version. The worker resumes expired leases and reserves each external call against a persisted per-sync budget. A request has a configurable timeout and at most one retry. Invalid JSON, invalid evidence references, provider downtime or a depleted budget use the deterministic fallback where valid. Successful cached output survives unchanged reruns. The detail page labels analysis based on earlier evidence.

The daily brief aggregates at most five prioritized active incidents with adequate evidence. It includes a timestamp and coverage, and refreshes with each completed sync. The brief uses deterministic rendering. Optional Jira draft comments remain disabled. The demo requires no external provider keys.

Run `make check-stage-6` to verify the complete workflow. To reproduce the screenshots with the browser suite, set `SKU_STAGE6_SCREENSHOT` to an absolute output path ending in `.png`. The runner saves the analysis at that path and the Overview beside it with a `-brief` suffix.
