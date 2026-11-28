# Durable background jobs: local operation and hosted cutover

Agent API, dispatcher and worker share `project/services/agent/Dockerfile` and the `estateflow-agent:local` image, with separate commands. PostgreSQL is authoritative; RabbitMQ is transport. No live model handler is enabled by Phase 07. [Contracts](../../Documentation/mvp/database/contracts.md#background-jobs-and-hosted-cutover) · [Shared AWS setup](shared-aws-development.md)

## Environment ownership

Use a stable, explicit `ESTATEFLOW_EXECUTION_SCOPE`: `local-<name>` per laptop, `ci` for disposable acceptance, and `hosted` for the deployed environment. Names are lowercase letters, digits and hyphens, 1–63 characters; no wildcards. A scope routes to exactly `estateflow.jobs.<scope>` on durable direct exchange `estateflow.jobs`, and is checked again under the job row lock.

Use a **dedicated RabbitMQ broker per environment/laptop**, even when developers share RDS through the `estateflow-dev` setup. The shared-broker dual-scope test is a defense-in-depth probe, not the deployment topology. Hosted credentials/vhost must be separate from local/CI credentials. Keep broker traffic on the private container network; no management interface or public AMQP port is exposed by the application Compose file. Set vhost permissions only for the required exchange and scope queue. Use private TLS networking for hosted database/broker traffic.

Never relabel an existing job's scope to move it between stacks. Its action identity, accepted input revision and inputs are immutable. Drain or explicitly terminate old-scope jobs before an intentional scope rotation; use the hosted scope consistently across ordinary restarts.

## Database and runtime setup

Apply shared-environment changes deliberately as an operator. The acceptance runner provisions **only disposable PostgreSQL**, never shared RDS. Use the established SSM tunnel and migration-owner process from the shared AWS runbook. Database URLs and service/broker credentials belong in ignored server-side configuration; do not paste them into logs or browser configuration.

```sh
# Set the admin/migration URLs securely in this shell; create the role once.
psql "$ESTATEFLOW_ADMIN_DATABASE_URL" -X -v ON_ERROR_STOP=1 -f infra/aws/provision-agent-runtime.sql
psql "$ESTATEFLOW_ADMIN_DATABASE_URL" -X -c '\password estateflow_agent'
# ESTATEFLOW_DATABASE_URL is the migration owner's postgresql+psycopg URL.
python -m alembic -c project/alembic.ini upgrade head
psql "$ESTATEFLOW_MIGRATOR_DATABASE_URL" -X -v ON_ERROR_STOP=1 -f infra/aws/grant-agent-runtime.sql
```

Migration **0002** adds immutable job inputs and scheduling indexes. Keep **0001** unchanged. `estateflow_agent` has only Agent table SELECT/INSERT and column-scoped state updates, with zero DELETE/DDL or cross-schema grants. Agent API checks the seller through Cognito and Engagement, then verifies the exact listing/revision through Property's Agent-only HTTP operation.

Configure these server-side values before enabling the `jobs` profile:

- `ESTATEFLOW_EXECUTION_SCOPE`, `ESTATEFLOW_AGENT_DATABASE_URL` (runtime role), `ESTATEFLOW_AGENT_BROKER_URL` (AMQP/AMQPS URL with correctly encoded credentials/vhost).
- `ESTATEFLOW_RABBITMQ_USER`, `ESTATEFLOW_RABBITMQ_PASSWORD` for the local dedicated broker; hosted operators provision their private broker/vhost and separate service credentials.
- Cognito issuer/client settings and three distinct receiver-scoped credentials: `ESTATEFLOW_FRONTEND_TO_AGENT_TOKEN`, `ESTATEFLOW_AGENT_TO_PROPERTY_TOKEN`, `ESTATEFLOW_AGENT_TO_ENGAGEMENT_TOKEN`. Property also retains its separate Engagement credential. Never reuse another caller's token.
- `ESTATEFLOW_AGENT_EXECUTOR=deterministic` only for fictional Phase 07 smoke work. The default `disabled` fails closed; future production workflows register their handlers at the executor boundary.

Defaults: two worker slots, prefetch one, 60-second lease / 15-second heartbeat, 120/150-second soft/hard execution timeouts, 1–30-second retry backoff and one-second dispatcher polling. Optional overrides use `ESTATEFLOW_AGENT_<SETTING>` as defined in `config.py`. Keep heartbeat below half the lease TTL and soft timeout below hard timeout.

```sh
docker compose -f project/compose.yaml --profile identity --profile jobs up --build -d --wait
docker compose -f project/compose.yaml --profile identity --profile jobs ps
docker compose -f project/compose.yaml --profile jobs exec rabbitmq gosu rabbitmq rabbitmqctl list_queues name messages_ready messages_unacknowledged consumers
```

The default Compose startup remains health-only for Property; `identity` and `jobs` are explicit opt-ins. RabbitMQ **4.4.1** persists to `rabbitmq-data` with stable hostname `estateflow-rabbitmq`, retaining the Erlang node identity across container recreation. Ordinary `down` preserves queued messages; **do not use `down --volumes` on a shared or hosted environment**. The disposable acceptance project intentionally removes its own broker volumes.

## Drain and cut over

1. Stop new local submissions: stop each local `agent-api`, or disable upstream job triggers before stopping it. Leave dispatcher and workers running while accepted jobs drain. Stop every laptop using the old local scopes, not just one process.
2. Query each old scope with the Agent runtime role and verify that queued/running/retry-wait counts reach zero. Broker ready/unacknowledged counts on that local scope queue must also reach zero.

```sh
docker compose -f project/compose.yaml --profile identity --profile jobs stop agent-api
psql "$ESTATEFLOW_AGENT_DATABASE_URL" -X -v ON_ERROR_STOP=1 -v old_scope="$ESTATEFLOW_EXECUTION_SCOPE" <<'SQL'
SELECT status,count(*) FROM agent.jobs WHERE execution_scope=:'old_scope' GROUP BY status;
SELECT count(*) AS active_jobs FROM agent.jobs WHERE execution_scope=:'old_scope'
  AND status IN ('queued','running','retry_wait');
SELECT count(*) AS pending_dispatches FROM agent.dispatches d JOIN agent.jobs j ON j.id=d.job_id
  WHERE j.execution_scope=:'old_scope' AND j.status IN ('queued','running','retry_wait') AND d.sent_at IS NULL;
SQL
```

3. If jobs cannot drain by the operator's deadline, stop the old dispatcher/workers first, then explicitly supersede only that scope's active jobs in one transaction. This closes attempts/runs and fences any late completion. Preserve history and results; do not delete job records.

```sh
docker compose -f project/compose.yaml --profile identity --profile jobs stop agent-dispatcher agent-worker
psql "$ESTATEFLOW_AGENT_DATABASE_URL" -X -v ON_ERROR_STOP=1 -v old_scope="$ESTATEFLOW_EXECUTION_SCOPE" <<'SQL'
BEGIN;
SELECT id FROM agent.jobs WHERE execution_scope=:'old_scope'
  AND status IN ('queued','running','retry_wait') FOR UPDATE;
UPDATE agent.job_attempts a SET status='superseded',failure_code='cutover_cancelled',finished_at=clock_timestamp()
  FROM agent.jobs j WHERE a.job_id=j.id AND j.execution_scope=:'old_scope' AND a.status='running';
UPDATE agent.runs r SET status='superseded',failure_code='cutover_cancelled',finished_at=clock_timestamp()
  FROM agent.jobs j WHERE r.job_id=j.id AND j.execution_scope=:'old_scope' AND r.status='running';
UPDATE agent.jobs SET status='superseded',failure_code='cutover_cancelled',finished_at=clock_timestamp()
  WHERE execution_scope=:'old_scope' AND status IN ('queued','running','retry_wait');
COMMIT;
SQL
```

4. Stop remaining old workers/dispatchers after a successful drain. If superseding, purge **only** the now-terminal local queue on its dedicated local broker, then shut down the local application stack. Never purge a hosted or teammate queue.

```sh
docker compose -f project/compose.yaml --profile jobs exec rabbitmq gosu rabbitmq rabbitmqctl purge_queue "estateflow.jobs.$ESTATEFLOW_EXECUTION_SCOPE"
docker compose -f project/compose.yaml --profile identity --profile jobs down
```

5. Confirm the hosted database grants/migration, private dedicated RabbitMQ persistence and vhost credentials, scope/queue binding, executor selection and receiver-scoped service tokens. Set `ESTATEFLOW_EXECUTION_SCOPE=hosted` in **all three** hosted Agent processes. Start dispatcher/worker/API from the same reviewed Git revision; activate submission triggers only after health and smoke checks pass.
6. With a signed-in fictional seller and a saved revision, submit `POST /jobs` with its stable action ID, listing/revision IDs, schema-supported kind and deterministic input. Expect **202**, then recover status/result through authenticated `GET /jobs/{id}`. Repeat the action and inject a duplicate authorized delivery: expect the same job and one result. A different account must receive **404**; a missing actor must receive **401**. Confirm scoped queue ready/unacknowledged counts settle at zero. Replace deterministic execution with the reviewed real handler only in the later workflow phase.

## Reproducible offline acceptance

```sh
python -m pip install -r project/requirements.txt -r project/services/property/tests/requirements.txt -r project/services/engagement/tests/requirements.txt
npm --prefix project/frontend ci
# With the documented Node/Playwright runtime and Ubuntu Docker Engine:
python project/tests/integration/identity_acceptance.py
```

The runner covers frontend checks, OIDC, PostgreSQL 17 roles/migrations, all three service suites, actual RabbitMQ/Celery resilience, eight browser checks, and the full HTTP multi-container outage/replay/scope smoke (`python -W error::ResourceWarning -m project.tests.integration.jobs_acceptance`). Fixture credentials/identities are fictional; CI requires no AWS credentials or model calls. Its teardown removes only `estateflow-identity-test` containers, volumes and network, including second-scope smoke containers.
