# Canonical data contract v1

Create a CSV account under **Data & Settings** and select its business timezone and ISO 4217 currency. A full import is a ZIP containing the canonical CSV files at its root. For an incremental import, pick the dataset and upload a single CSV. The sample bundle in [samples/canonical](../samples/canonical) uses USD and fits the default demo clock. Configure the account before importing.

| File | Required headers | Headers with nullable values |
| --- | --- | --- |
| products.csv | sku, title, priority, active | category |
| listings.csv | sku, external_listing_id, warehouse_code, lead_time_days, safety_buffer_days, target_cover_days, min_order_qty, pack_size | map_price, map_currency |
| inventory.csv | external_listing_id, warehouse_code, observed_at, available_qty, currency | reserved_qty, inbound_qty_reported, own_price, has_buy_box, comparable_offer_price |
| daily_metrics.csv | external_listing_id, warehouse_code, business_date, currency, units_sold, orders, gross_revenue_ex_tax, discounts_ex_tax, refunds_ex_tax, data_final | cogs_net, marketplace_fees, fulfillment_cost, ad_spend, ad_revenue, returns_count, sessions, clicks, in_stock |
| inbound.csv | external_listing_id, warehouse_code, external_shipment_id, expected_date, remaining_qty, status | supplier_name |
| fees.csv | external_listing_id, warehouse_code, external_event_id, business_date, type, actual_amount, currency | order_ref, expected_amount, reason_code |
| fx.csv | rate_date, from_currency, to_currency, rate, source | — |

Each header must be present exactly once, including headers with nullable values. Column order is flexible. Empty optional cells persist as SQL NULL. Supply dates as `YYYY-MM-DD`, timestamps with a UTC offset, decimals with a decimal point when needed, and booleans as `true` or `false`. Use the account currency for inventory, daily metrics and fee observations. A MAP price and currency form a pair. A listing belongs to an account and warehouse. Map each physical pool a single time. Natural keys are documented in [SPEC.md](../SPEC.md); uploaded listing references resolve inside the selected account and workspace. Keep buyer personal data out of all canonical fields and use opaque order references.

Storage allows an unavailable inbound ETA for future data sources. A canonical CSV shipment needs an explicit expected date under §6.1. Inventory own price is nullable under the same CSV contract. These decisions resolve the Stage 2 ambiguities recorded in [the specification review](spec-review.md) without changing the specification copy.

Upload and expanded archive size limits are applied before committing. ZIP members may use Store or Deflate, with one entry per dataset. Nested archives, paths, links, ambiguous headers and duplicate natural keys are rejected. The service validates up to the configured limits, counts errors and returns the first 100 with file, row, column, code and message. The reported row is the starting physical line of the CSV record. An archive-level error uses row zero. Missing files mark the corresponding import coverage partial and preserve existing rows. Coverage describes delivered datasets and their date bounds. Daily metrics with non-final or missing internal dates are partial. Capabilities describe what the source can supply.

Preview performs scoped validation without saving rows or history. Commit requires the SHA-256 from preview and reruns validation inside a workspace-scoped transaction. A successful replay of the same bytes for the same account and dataset returns the original import ID. Explicit commits of changed data correct rows by natural key. Failed validation records a rejected import and leaves business rows intact. The history retains dataset coverage and bounded validation errors. All write endpoints use the authenticated session, an allowed Origin and a CSRF token.

Use the authenticated [OpenAPI contract](openapi.json) paths under `/api/v1` for accounts, catalog, preview, commit and import history. Preview and commit take a multipart file and account ID. Put the dataset in the form or query for single CSV uploads. Use an empty dataset selection for ZIP bundles.

## CLI

Run these commands from `backend/` with the configured `DATABASE_URL`. The account UUID is available in its Data & Settings details. The demo seed runs during Compose bootstrap and can be rerun safely.

```sh
python -m app.data_cli seed
python -m app.data_cli validate ../samples/canonical/products.csv --account-id ACCOUNT_UUID --dataset products
python -m app.data_cli import ../samples/canonical/products.csv --account-id ACCOUNT_UUID --dataset products --expected-hash PREVIEW_HASH
```

To build the entire sample bundle, run the following from `samples/canonical/`.

```sh
python -m zipfile -c ../canonical.zip products.csv listings.csv inventory.csv daily_metrics.csv inbound.csv fees.csv fx.csv
```

The bundled demo uses the persisted seed instant, two synthetic accounts, 25 listings, 60 closed local dates per listing and deterministic fixture keys. Future simulation changes belong to subsequent stages.

