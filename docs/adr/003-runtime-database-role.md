# Separate database credentials for local installations

Status: Accepted

Local installations can provision a distinct PostgreSQL runtime role from the migration service. Migration credentials are scoped to that service. The API and worker retain workspace-scoped queries and connect with the runtime role. The release rehearsal verifies the role on a fresh PostgreSQL database and repeats the migration command before restarting the application.

The database owner still controls access and recovery. Existing installations can opt into the profile after backing up and verifying host authentication. This keeps upgrades compatible with an existing externally managed database.
