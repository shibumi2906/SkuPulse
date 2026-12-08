# ADR 001 · Foundation and deployment boundaries

Status: Accepted for Stage 1. The application architecture and stack are defined in [SPEC.md](../../SPEC.md).

The API and worker use the same Python image and separate entry points. Compose waits for PostgreSQL and a successful Alembic upgrade and workspace seed before starting either process. Nginx is the only published service and forwards API requests on the SPA origin. The stage includes a single worker process with startup connectivity and graceful shutdown. Job execution and APScheduler wiring arrive with the durable jobs schema in Stage 3.

An installation has a fixed internal workspace ID. The initial migration adds workspace and session tables. Bootstrap inserts the workspace only if it is missing. A demo business-clock snapshot is constructed from the persisted workspace instant; local business time reads system UTC. Session expiry and rate limits use technical UTC or monotonic time. The UI initiates demo sign-in over a same-origin POST at the loopback web endpoint.

Sessions use a random opaque cookie backed by a revocable database row. Only the keyed token digest is stored. A separately domain-bound digest provides a session CSRF token. Origin validation applies to login and logout. The cookie’s Secure flag derives from the configured public origin. The default proxy overwrites forwarded client-address headers and the API has no published port. Keep both internal networks limited to trusted services.

The Stage 1 clock tests verify local calendar windows, DST and separation of technical time from the simulation snapshot. The production DATA_STALE rule and job lease recovery are verified in Stage 3, where the required datasets and job table first exist.
