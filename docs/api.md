# HTTP API

[OpenAPI](openapi.json) documents the release routes and response types. All workspace routes use a session cookie. Mutation requests also use the session's `X-CSRF-Token` and a same-origin request. Error responses carry an `X-Request-ID` for diagnosis.

Sync and simulator mutations accept an `Idempotency-Key` and return a job ID for polling. A conflicting active job yields HTTP 409. External Jira and AI delivery use the existing dispatcher queues. Monetary fields retain decimal strings. Overview reports account-local closed dates and labels missing coverage. The [data contract](data-contract.md) documents canonical imports.
