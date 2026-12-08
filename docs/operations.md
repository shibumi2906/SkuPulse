# Operations

## Local database access

For a fresh local installation, set `APP_MODE=local`, an administrator password, and a session secret in the private environment file. Generate separate URL-safe random values for the PostgreSQL owner and application role.

Set `POSTGRES_PASSWORD` to the owner password and `POSTGRES_HOST_AUTH_METHOD=scram-sha-256`. Configure `MIGRATION_DATABASE_URL` with the `skupulse` owner and `DATABASE_URL` with `skupulse_runtime`. Both URLs use the `postgresql+asyncpg` scheme, host `db`, and database `skupulse`. Enable `PROVISION_DB_RUNTIME=true` for the migration service. It applies migrations and grants application DML and migration-state reads to the runtime role. The API and worker receive only the runtime connection. Keep the environment file private.

PostgreSQL applies its host authentication setting during first initialization. For an existing volume, back it up, then review the authentication policy and owner password before switching to the restricted profile. The release rehearsal uses a disposable project and checks that the runtime role cannot create databases, create roles, create schema objects, or update migration state.

## Backups and recovery

Use `pg_dump -Fc` for the workspace database and keep the dump in access-controlled storage. Keep the session signing secret securely if existing sessions must survive restoration. To rehearse, create a separate database on a test PostgreSQL 16 server, use `pg_restore --exit-on-error`, then compare workspace, listing, observation, incident, audit and migration counts. Test login and a scoped read after switching a test application to the restored database. Use `make e2e-stage-10` for an automated restore rehearsal against a disposable instance.

Run `docker compose stop worker` to stop new background delivery and scheduled sync. The worker drains within its configured grace period. Already-delivered requests may require provider reconciliation. For a failed Jira write with an uncertain result, use read-only reconciliation in the incident UI. See [Jira setup](jira-setup.md).

Use structured logs to match failed API calls by request ID and failed syncs by run ID. Inspect the job status and connector coverage before retrying. Choose a 90-day audit retention policy appropriate to the workspace. Archive before any operator-controlled cleanup. The application does not schedule data deletion.

## Verification

`make check-stage-10` checks source credentials, frontend advisories, Python coverage, the 1,000-listing benchmark, and clean demo and restricted local Compose installations. The security target audits the entire pinned Python dependency set with PyPA pip-audit.

The reference workload uses 1,000 listings with 60 daily observations each and mock providers. `make benchmark` allocates up to two CPUs and 4 GiB each to PostgreSQL and the benchmark process. On Docker Engine 29.9.2 with PostgreSQL 16, the sync took 6.128 seconds. The benchmark issues 100 requests per route after five warm-up requests through the local ASGI application and real PostgreSQL.

| Route | P95 |
| --- | --- |
| Overview, default 7-day window | 387.81 ms |
| Incidents, healthy dataset | 10.06 ms |
| Inventory Runway, default page | 95.29 ms |
