# Phase 7.1 · Agent runtime role, job acceptance API, and outbox dispatcher

Provision the least-privilege `estateflow_agent` PostgreSQL runtime role, create the shared `project/services/agent/` codebase and Docker image, configure RabbitMQ durable topology with publisher confirms, implement idempotent `POST /jobs` + recoverable `GET /jobs/{job_id}` in `agent-api`, and implement transactional outbox publishing + reconciler ticks in `agent-dispatcher`.

[Phase 7](phase7.md) · [Agent API spec](../../mvp/containers/agent-api/agent-api.md) · [Dispatcher spec](../../mvp/containers/agent-dispatcher/agent-dispatcher.md) · [RabbitMQ spec](../../mvp/containers/rabbitmq/rabbitmq.md)

## Progress

- [ ] Add `infra/aws/provision-agent-runtime.sql` and `infra/aws/grant-agent-runtime.sql` creating `estateflow_agent` with `USAGE` on `agent` and least-privilege `SELECT`, `INSERT`, and scoped `UPDATE` grants solely on `agent.jobs`, `agent.dispatches`, `agent.job_attempts`, `agent.job_results`, and `agent.runs` (zero `DELETE`, zero DDL, and zero grants on `property.*` or `engagement.*`), and include it in `project/tests/integration/identity_acceptance.py`'s local DB setup.
- [ ] Scaffold `project/services/agent/` (`Dockerfile` built from `project/` context, update `project/.dockerignore` to allow `services/agent/`, `requirements.txt` pinning FastAPI, uvicorn, Celery, kombu/amqp, SQLAlchemy/psycopg, httpx, pydantic) so `agent-api`, `agent-dispatcher`, and `agent-worker` run from the same image with separate entry points.
- [ ] Implement shared agent settings and RabbitMQ helpers (`config.py`, `db.py`, `rabbitmq.py`):
  - Require non-empty `ESTATEFLOW_EXECUTION_SCOPE` and explicit timeout/lease/retry settings (`lease_ttl_seconds`, `heartbeat_interval_seconds`, `soft_timeout_seconds`, `hard_timeout_seconds`, `dispatcher_poll_seconds`, `retry_base_seconds`, `retry_max_seconds`).
  - Declare durable direct/topic exchange and durable queue scoped by `execution_scope` (`estateflow.jobs.<scope>`), enable publisher confirms (`confirm_delivery()`), and persist AMQP messages (`delivery_mode=2`).
- [ ] Implement `agent-api` (`app.py`):
  - `GET /health` checking process readiness without requiring broker reachability so `agent-api` stays healthy during broker downtime.
  - `POST /jobs`: authenticate caller via `project/shared/cognito.py` + Engagement account resolution (`401` if unauthenticated), verify listing existence & ownership via Property service HTTP API (`404` if missing/not owned, avoiding cross-schema DB queries), validate `job_kind` (`inspect_listing` or `generate_showcase`), `request_action_id`, and normalized request fingerprint (`listing_id`, `listing_revision_id`, `input_snapshot`), then in one PostgreSQL transaction check existing `(requested_by_account_id, request_action_id)` (returning idempotently on exact match or `409` on parameter mismatch) or insert `agent.jobs` (`status = 'queued'`, `execution_scope = settings.execution_scope`) plus `agent.dispatches` (`dispatch_no = 1`, `next_attempt_at = now()`).
  - `GET /jobs/{job_id}`: authenticated caller scoped strictly by `requested_by_account_id = actor.account_id` (`404` for other accounts, `401` if unauthenticated), returning current job status, attempt count/latest attempt summary, error classification (`error_code` / redacted message), timestamps, and persisted `validated_output` / `saved_property_showcase_id` from `agent.job_results` when present.
- [ ] Implement `agent-dispatcher` (`dispatcher.py`):
  - Poll/run-once loop querying due unsent `agent.dispatches` joined with `agent.jobs` where `d.sent_at IS NULL AND d.next_attempt_at <= now() AND j.execution_scope = :scope AND j.status IN ('queued', 'retry_wait')` using `FOR UPDATE OF d SKIP LOCKED`.
  - Publish minimal durable job message (`{ "job_id", "dispatch_id", "dispatch_no", "execution_scope", "job_kind" }`) with RabbitMQ publisher confirms: on confirm update `sent_at = now()`, `publish_attempts += 1`, `last_attempt_at = now()`, `last_error_code = NULL`; on broker failure increment `publish_attempts`, set `last_attempt_at = now()`, `last_error_code`, and bounded `next_attempt_at` backoff without marking the job failed.
  - Include a dispatch reconciler step ensuring eligible `queued` jobs (and due `retry_wait` jobs) without a pending unsent `agent.dispatches` row get a safe idempotent dispatch inserted (`dispatch_no = max + 1`), enabling recovery after broker/dispatcher restarts.
- [ ] Add unit and PostgreSQL 17 integration tests in `project/services/agent/tests/test_acceptance_and_dispatch.py` covering `POST /jobs` idempotency and `409` mismatch, cross-account `404`/`401`, outbox persistence when RabbitMQ is offline, `agent-dispatcher` publish confirm success vs broker error retry recording, and `execution_scope` filtering.

## Acceptance check

Run `python -W error::ResourceWarning -m unittest project/services/agent/tests/test_acceptance_and_dispatch.py -v` against disposable PostgreSQL 17 using `estateflow_agent` and `docker build -f project/services/agent/Dockerfile project`.

| Scenario | Expected result |
| --- | --- |
| `POST /jobs` while broker is offline | Transaction commits `agent.jobs` (`queued`) and `agent.dispatches` (`dispatch_no = 1`); endpoint returns accepted status without touching RabbitMQ. |
| Duplicate `POST /jobs` with same `request_action_id` | Same payload replays original job idempotently; changed listing/revision/input returns `409`. |
| Unauthenticated or non-owner `POST /jobs` / `GET /jobs/{job_id}` | Returns `401` (unauthenticated) or `404` (other seller's listing/job). |
| `agent-dispatcher` run against healthy vs failing broker | Broker error increments `publish_attempts` + `last_error_code` + future `next_attempt_at`; subsequent confirm sets `sent_at` and clears `last_error_code`. |
| Dispatcher running with different `ESTATEFLOW_EXECUTION_SCOPE` | Foreign-scope `agent.dispatches` remain untouched (`sent_at IS NULL`, `publish_attempts = 0`). |

## Implementation decisions

*(Record deviations, confirmed Property/Engagement endpoint contracts used for ownership verification, and local + CI run evidence here during execution.)*
