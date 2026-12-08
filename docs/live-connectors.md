# Read-only marketplace connector prerequisites

## Shopify

The public contract was checked on 2026-12-07. Shopify lists **2026-10** as the latest stable Admin API version. Pin it for the initial read and confirm the version returned by the API. [Shopify API versioning](https://shopify.dev/docs/api/usage/versioning).

The test app needs `read_products` for variants, `read_inventory` for item and location quantities, and `read_orders` for ordinary store orders. The default order history is 60 days. Older orders require approved `read_all_orders` access. New custom apps created from December 1, 2026 require expiring offline tokens. Use the installed app's applicable authorization and refresh mechanism. [ProductVariant](https://shopify.dev/docs/api/admin-graphql/latest/objects/ProductVariant) · [InventoryLevel](https://shopify.dev/docs/api/admin-graphql/latest/objects/InventoryLevel) · [Order](https://shopify.dev/docs/api/admin-graphql/latest/objects/Order) · [Offline token update](https://shopify.dev/changelog/posts/expiring-offline-access-tokens-required-for-new-custom-apps-as-of-december-1-2026).

Page connections with their cursor and monitor the returned query cost. Check product-to-variant mapping, item quantities per location and order-line/refund attribution against the authorized store's export. Confirm the store timezone, currency and any permissions needed for location attribution before mapping sales to individual stock pools. Keep buyer details out of the fixture and import. Ads, Featured Offer and penalties require separate evidence of support. [GraphQL pagination](https://shopify.dev/docs/api/usage/pagination-graphql) · [GraphQL rate limits](https://shopify.dev/docs/apps/build/apis/graphql-admin/rate-limits).

The local workspace has no authorized Shopify test connection. Resume by making the installed test app's authorization available through a protected local credential store and verifying its granted scopes and sample reads. Then implement and test persistence and reconcile the read results with the store's inventory and sales exports.

## Amazon

The public contract was checked on 2026-12-07. FBA Inventory v1 exposes seller inventory summaries by marketplace. The documented roles for `getInventorySummaries` are Amazon Fulfillment or Product Listing. Its default limit is two requests per second with a burst of two. Keep the same start time with the continuation token on incremental reads, and map seller SKU and marketplace to an inventory pool before persisting snapshots. [SP-API onboarding](https://developer-docs.amazon.com/sp-api/docs/onboarding-overview) · [FBA Inventory roles](https://developer-docs.amazon.com/sp-api/docs/fba-inventory-api) · [Inventory summaries reference](https://developer-docs.amazon.com/sp-api/reference/getinventorysummaries).

The Sales and Traffic Business Report is one candidate for authorized seller sales. It has its own Brand Analytics role and supports day and SKU granularity options. Check the actual report layout and date-to-SKU attribution with the seller before using it as a daily source. Select the approved report, confirm market currency, units and revenue against Seller Central, and record missing fields as unavailable. Use bounded polling and retry according to the selected report's limits. [Analytics reports](https://developer-docs.amazon.com/sp-api/docs/report-type-values-analytics).

Amazon Ads requires separate approval and authorization for an advertiser profile. Verify the supported campaign report and its attribution window before enabling ad coverage. Treat pricing, Featured Offer, fees and penalties as unsupported until confirmed from the authorized source. [Amazon Ads API access](https://advertising.amazon.com/about-api).

The local workspace has no authorized SP-API seller connection or Ads profile. Resume with approved seller credentials and marketplace, permitted inventory and sales reports, and separately approved Ads profile access through protected local credentials. Verify each read against Seller Central or the advertising console before enabling its capability.
