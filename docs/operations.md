# Running Lead Reviver

## Deployment boundary

The Compose stack targets a small team on one host. The API listens on the host's loopback interface at `PORT` (8000 by default). The database has no published port. Before granting access, put the service behind an HTTPS reverse proxy and test it from the intended network. Follow the [OWASP REST security guidance](https://cheatsheetseries.owasp.org/cheatsheets/REST_Security_Cheat_Sheet.html) for transport, credentials and request limits.

1. Generate `.env` once using `python -m app.setup_env`. Restrict file access to the service operator. Use your secret manager to inject production values. Keep credentials out of source, build contexts, command output and tickets. Preserve `CREDENTIAL_KEY` separately so encrypted provider keys can be restored.
2. Issue a separate high-entropy token per person and map the first 16 hex digits of its SHA-256 digest to the operator's identity in your private inventory. Set `WORKSPACE_KEYS` and `ALLOWED_HOSTS=127.0.0.1,localhost,leads.example.org`, replacing the public hostname. Keep `127.0.0.1` for the container health check. List hosts without ports or wildcards.
3. Preserve the original Host and set `X-Forwarded-Proto` to `https` at the proxy. Replace client-supplied forwarding headers. Set `FORWARDED_ALLOW_IPS` to the exact proxy address seen by Uvicorn. Do not use `*`. The browser Origin must match the resulting scheme and Host. Block external direct access to the application. Set a 2.1 MB body limit and allow time for the embedding and generation requests. Disable logging of request bodies, authorization headers and query strings at every hop.
4. Run `docker compose up --build -d --wait`. Check `docker compose ps -a`. A successful migration service exits with code 0. The app and database should be healthy. Confirm `/ready` returns 200, `/api/leads` without a token returns 401, the login form works over HTTPS and a viewer cannot mutate data. Verify another workspace sees none of your fixtures. Test a fictional draft before using any real records.
5. Rotate access keys by replacing individual tokens and recreating the app container. Before rotating the Fernet key, arrange for every workspace admin to re-enter their provider credentials or use the prior key to recover them in a protected environment. Replacing `CREDENTIAL_KEY` alone makes existing ciphertext unreadable.

For a managed PostgreSQL deployment, use `APP_ENV=production`, `DATABASE_URL=postgresql+psycopg://...`, explicit allowed hosts and workspace keys. Leave `DB_HOST` unset. Use TLS with provider-supplied CA verification for remote database connections. Install pgvector and run `alembic upgrade head` using a migration role. Supply a separate runtime role with the grants shown in [bootstrap.py](../app/bootstrap.py). That script provisions only the dedicated Compose database. Run Uvicorn with access logs disabled as in the [Dockerfile](../Dockerfile).

## Existing deployments

Stop writes and verify a restorable backup before migrating. If you already have an environment file, generate candidate values in a **separate** file from the repository root.

```sh
python -c "from pathlib import Path; from app.setup_env import create; create(Path('.env.new'))"
```

Copy only the missing settings into your private configuration. Preserve the original database connection and `POSTGRES_PASSWORD`. The new Compose setup requires two distinct database passwords of at least 24 characters. If the old owner password is weaker, rotate it in PostgreSQL and update the private configuration before starting the migration. Changing an environment variable alone does not change an existing database password. Remove the temporary secrets file securely after use.

Test on a database copy with the original version of the application stopped. A PostgreSQL database created manually without Alembic tracking needs schema inspection first. Only stamp `0001_initial_schema` after confirming that its tables, constraints, vector extension and index match the baseline. SQLite startup recognizes the four original tables without an Alembic marker. Check contacts, opt-outs, draft counts, document search and role permissions after migration. For a rollback, stop the new API, restore the pre-upgrade backup into a clean database and redeploy the matching application and configuration. Never collapse independent workspaces into a shared database by downgrading the schema.

## Backup and restore drill

Choose backup frequency and retention according to the loss your team can tolerate. Encrypt backup files and keep an off-host copy. The following commands assume the Compose defaults and create a database dump inside the database container before copying it to a private directory **outside the checkout**. Use unique filenames. The default dump includes all workspaces, personal data, draft excerpts, audit events and encrypted credentials.

```sh
docker compose exec -T db pg_dump -U lead_reviver -d lead_reviver -Fc -f /tmp/reviver.dump
docker compose cp db:/tmp/reviver.dump ../reviver.dump
```

Restore periodically into a **separate disposable stack** running the same PostgreSQL major version with pgvector and provisioned roles. Use a fresh restore database name. Run these commands in the disposable stack only.

```sh
docker compose cp ../reviver.dump db:/tmp/reviver.dump
docker compose exec -T db createdb -U lead_reviver restore_check
docker compose exec -T db pg_restore -U lead_reviver -d restore_check --exit-on-error /tmp/reviver.dump
docker compose exec -T db psql -U lead_reviver -d restore_check -c "SELECT version_num FROM alembic_version"
docker compose exec -T db psql -U lead_reviver -d restore_check -c "SELECT workspace, count(*) FROM leads GROUP BY workspace"
docker compose exec -T db psql -U lead_reviver -d restore_check -c "SELECT count(*), sum(json_array_length(knowledge_sources)) FROM drafts"
```

Compare totals with the backup snapshot. Verify blocked records remain blocked, draft text and source snapshots are readable, and credential decryption works with the matching key. Keep temporary copies protected and remove them when verification finishes. For local SQLite, stop the server before copying the database and any journal files. Restore into a new directory and point `DATABASE_PATH` at that copy.

## Monitoring and limits

- Use `/health` for process liveness and `/ready` for database readiness. Alert on repeated 429, 5xx, rising latency, disk usage and failed backups. Logs contain request IDs, route templates, status, latency and error class. The admin audit endpoint records committed mutations, exports and provider actions. It is not a complete record of reads. Set an explicit retention schedule and protect logs from modification.
- Access keys use the Authorization header. The UI keeps its key in memory and sends no session cookies. The server checks allowed hosts, same-origin browser requests, roles and workspace membership. Do not use unauthenticated local mode behind a proxy. Restrict provider credentials and model permissions at their source.
- Limits per process per minute are 240 API calls per actor, 20 failed authentications per client address and 20 operations per workspace across imports, drafts, provider tests, knowledge writes and searches. Enforce shared limits at the gateway when scaling. Local counters reset on restart.
- Payloads are bounded before parsing. CSV files allow 2,000,000 bytes. Other request bodies allow 650,000 bytes. Knowledge accepts 100,000 characters or up to 100 chunks for semantic indexing. The app bounds model responses, validates their structure and never follows redirects to arbitrary endpoints.
- Prioritization reads matching record summaries, and keyword ranking scans the workspace's passages. Measure latency and memory on representative volumes before rollout. Move ranking and keyword search to indexed database queries if these scans exceed your targets. Each hosted draft holds a worker during generation. Rate-limit upstream traffic and set provider spending limits independently.
- Search, draft inputs and provider routing can involve personal or confidential data. Restrict access, review provider terms and define deletion procedures for leads, stored excerpts and backups. Reconcile opt-outs across duplicate contacts and external systems. The workspace does not synchronize CRM records or verify marketing permission.
