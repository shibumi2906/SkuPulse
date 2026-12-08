# SkuPulse demo

[Watch the captioned English recording](demo/skupulse-demo.mp4) · [Read the transcript](demo/transcript.md)

Start with `docker compose up --build --wait`, then open the local app and choose **Overview**. Demo mode supplies 25 listings, two accounts and 60 closed dates per listing.

1. Choose **Reset demo**, then confirm. The baseline forecast for FLASH-001 shows 240 units and 24 days of supply.
2. Choose **Flash sale**. Open FLASH-001 in **Inventory Runway** and inspect the day 9 shortage. The incident includes a dry-run Jira issue and a grounded replenishment draft.
3. Refresh and confirm the same episode. Choose **Restock**. The original episode resolves and its Jira issue moves to Done.
4. Reset, then choose **Ad burn**. The 18% to 47% ACoS change creates a single critical incident with 290 USD of estimated excess spend.
5. Reset, then choose **Fee and offer**. Inspect the separate daily revenue exposure and one-time fee variation. Open the fee incident to copy its verified-reference draft.
6. Reset again. The simulator restores its owned fixture values and initial time. Existing import records and historical incidents remain available.

[Overview screenshot](images/stage-9-overview.png) · [Imported listing forecast](images/stage-9-forecast.png)

`make demo-check` runs the complete sequence and an authenticated CSV-to-draft workflow against a disposable stack. `make check-stage-9` adds all earlier regressions and local mode. Set `SKU_STAGE9_SCREENSHOT_DIR` to an absolute output directory when capturing the actual browser views.
