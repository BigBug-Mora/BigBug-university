# Phase 7.1 · Agent runtime role, job acceptance API, and outbox dispatcher

Provision the least-privilege `estateflow_agent` PostgreSQL runtime role, create the shared `project/services/agent/` codebase and Docker image, configure RabbitMQ durable topology with publisher confirms, implement idempotent `POST /jobs` + recoverable `GET /jobs/{job_id}` in `agent-api`, and implement transactional outbox publishing + reconciler ticks in `agent-dispatcher`.

[Phase 7](phase7.md) · [Agent API spec](../../mvp/containers/agent-api/agent-api.md) · [Dispatcher spec](../../mvp/containers/agent-dispatcher/agent-dispatcher.md) · [RabbitMQ spec](../../mvp/containers/rabbitmq/rabbitmq.md)

## Progress

- [x] Add `infra/aws/provision-agent-runtime.sql` and `infra/aws/grant-agent-runtime.sql` creating `estateflow_agent` with `USAGE` on `agent` and least-privilege `SELECT`, `INSERT`, and scoped `UPDATE` grants solely on `agent.jobs`, `agent.dispatches`, `agent.job_attempts`, `agent.job_results`, and `agent.runs` (zero `DELETE`, zero DDL, and zero grants on `property.*` or `engagement.*`), and include it in `project/tests/integration/identity_acceptance.py`'s local DB setup.
- [x] Scaffold `project/services/agent/` (`Dockerfile` built from `project/` context, update `project/.dockerignore` to allow `services/agent/`, `requirements.txt` pinning FastAPI, uvicorn, Celery, kombu/amqp, SQLAlchemy/psycopg, httpx, pydantic) so `agent-api`, `agent-dispatcher`, and `agent-worker` run from the same image with separate entry points.
- [x] Implement shared agent settings and RabbitMQ helpers (`config.py`, `db.py`, `rabbitmq.py`):
  - Require non-empty `ESTATEFLOW_EXECUTION_SCOPE` and explicit timeout/lease/retry settings (`lease_ttl_seconds`, `heartbeat_interval_seconds`, `soft_timeout_seconds`, `hard_timeout_seconds`, `dispatcher_poll_seconds`, `retry_base_seconds`, `retry_max_seconds`).
  - Declare durable direct/topic exchange and durable queue scoped by `execution_scope` (`estateflow.jobs.<scope>`), enable publisher confirms (`confirm_delivery()`), and persist AMQP messages (`delivery_mode=2`).
- [x] Implement `agent-api` (`app.py`):
  - `GET /health` checking process readiness without requiring broker reachability so `agent-api` stays healthy during broker downtime.
  - `POST /jobs`: authenticate caller via `project/shared/cognito.py` + Engagement account resolution (`401` if unauthenticated), verify listing existence & ownership via Property service HTTP API (`404` if missing/not owned, avoiding cross-schema DB queries), validate `job_kind` (`inspect_listing` or `generate_showcase`), `request_action_id`, and normalized request fingerprint (`listing_id`, `listing_revision_id`, `input_snapshot`), then in one PostgreSQL transaction check existing `(requested_by_account_id, request_action_id)` (returning idempotently on exact match or `409` on parameter mismatch) or insert `agent.jobs` (`status = 'queued'`, `execution_scope = settings.execution_scope`) plus `agent.dispatches` (`dispatch_no = 1`, `next_attempt_at = now()`).
  - `GET /jobs/{job_id}`: authenticated caller scoped strictly by `requested_by_account_id = actor.account_id` (`404` for other accounts, `401` if unauthenticated), returning current job status, attempt count/latest attempt summary, error classification (`error_code` / redacted message), timestamps, and persisted `validated_output` / `saved_property_showcase_id` from `agent.job_results` when present.
- [x] Implement `agent-dispatcher` (`dispatcher.py`):
  - Poll/run-once loop querying due unsent `agent.dispatches` joined with `agent.jobs` where `d.sent_at IS NULL AND d.next_attempt_at <= now() AND j.execution_scope = :scope AND j.status IN ('queued', 'retry_wait')` using `FOR UPDATE OF d SKIP LOCKED`.
  - Publish minimal durable job message (`{ "job_id", "dispatch_id", "dispatch_no", "execution_scope", "job_kind" }`) with RabbitMQ publisher confirms: on confirm update `sent_at = now()`, `publish_attempts += 1`, `last_attempt_at = now()`, `last_error_code = NULL`; on broker failure increment `publish_attempts`, set `last_attempt_at = now()`, `last_error_code`, and bounded `next_attempt_at` backoff without marking the job failed.
  - Include a dispatch reconciler step ensuring eligible `queued` jobs (and due `retry_wait` jobs) without a pending unsent `agent.dispatches` row get a safe idempotent dispatch inserted (`dispatch_no = max + 1`), enabling recovery after broker/dispatcher restarts.
- [x] Add unit and PostgreSQL 17 integration tests in `project/services/agent/tests/test_acceptance_and_dispatch.py` covering `POST /jobs` idempotency and `409` mismatch, cross-account `404`/`401`, outbox persistence when RabbitMQ is offline, `agent-dispatcher` publish confirm success vs broker error retry recording, and `execution_scope` filtering.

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

## Contract decisions and prerequisite

- Planning commit `7e68353f10c0233fe3781115063ffe248504afbb` was pushed before implementation. [Planning CI](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46180964086) attempt 1 passed frontend/static, 14 standalone and existing backend checks but Docker hit a runner host-port collision on `127.0.0.1:47122`. Logs identified the infrastructure bind failure; attempt **2** passed (`status=completed`, `conclusion=success`) before 7.1 code began on 2026-11-29 (Asia/Colombo).
- `0001` has no durable executor inputs. Forward migration **0002** adds immutable `agent.jobs.input_snapshot` JSONB plus polling indexes; the original migration and all job kind/workflow/attempt constraints remain unchanged. Fingerprints cover kind, listing ID, revision ID and canonical bounded JSON; inputs are never broker payloads or status/log projections.
- The plans call scheduling deadlines `retry_at` / `next_attempt_at`, while the confirmed schema already calls both `available_at`. Reuse `agent.jobs.available_at` for retry readiness and `agent.dispatches.available_at` for publish backoff; do not introduce duplicate clocks. All subsequent phase work uses those authoritative columns.
- Verified existing service contracts: Engagement exposes **POST `/internal/accounts/resolve`**, with bearer actor context plus receiver-scoped **`X-EstateFlow-Service-Token`**. Property's existing `/listings` routes accept only `frontend`, and return the current draft, so they cannot verify arbitrary saved revisions for Agent. Add narrow **GET `/internal/listings/{listing_id}/revisions/{revision_id}`** accepting only `agent`, checking seller ownership and the listing/revision association, and returning only IDs with `no-store`. Existing frontend routes stay frontend-only. Both receivers optionally recognize their distinct `ESTATEFLOW_AGENT_TO_*_TOKEN`; existing startup remains compatible.
- All Agent-owned queries use SQLAlchemy transactions and a NullPool engine. The role has only `agent` usage, SELECT/INSERT on its five tables and column-scoped state updates, with no DELETE, DDL, cross-schema reads or mutation of job scope/inputs/action identity.
- Pin Celery **5.7.0**, Kombu **5.7.0**, AMQP **5.4.2**, and the existing `httpx2==2.16.2` client (the repository does not install the legacy `httpx` import). Publish Celery protocol-v2 JSON using durable direct exchange `estateflow.jobs`, durable queue/routing key `estateflow.jobs.<scope>`, persistent delivery, mandatory routing and bounded publisher confirmation. Confirm mode is Kombu/py-amqp `confirm_publish`, the equivalent of the plan's generic `confirm_delivery()` description.
- The reconciler locks scoped jobs and repairs missing/stalled dispatches after a 60-second grace, preventing a new duplicate on every polling tick while workers have not claimed a confirmed delivery. One dispatch transaction holds only its own outbox row during the bounded broker call; broker failures persist redacted error code/backoff and leave jobs queued.
- Agent tests and the shared-image build are included in the full runner immediately in 7.1 so every sequential CI gate actually covers the new work. Production Compose Agent wiring and real broker/worker smoke remain in their planned later subphases.

## Verification command

```sh
# Ubuntu WSL, cwd /home/sandaru/estateflow-phase04
export PATH=/home/sandaru/.nvm/versions/node/v24.22.3/bin:/usr/local/bin:/usr/bin:/bin
source /home/sandaru/.venvs/estateflow/bin/activate
python -m pip install -r project/requirements.txt
python project/tests/integration/identity_acceptance.py
# Runner includes the Agent suite and:
# python -W error::ResourceWarning -m unittest discover -s project/services/agent/tests -v
# docker build -f project/services/agent/Dockerfile -t estateflow-agent-test project
```

Implementation **`fdf747b56716076b173b2c0ffd33f0f5dbcc867d`**. Full local runner exited **0** on **2026-11-29 (Asia/Colombo)**: frontend lint/build/typecheck passed; **14 standalone checks passed (20.4 s)**; PostgreSQL 17, migration **0002 (head)** and unchanged SQL fixture assertions passed; **53 Property tests passed (23.507 s)**; **9 Engagement tests passed (0.707 s)**; **8 Agent tests passed (0.539 s)**; shared Agent image build and **8 Compose browser checks passed**. The focused final-source command `python -W error::ResourceWarning -m unittest project/services/agent/tests/test_acceptance_and_dispatch.py -v` also passed **8 tests (1.339 s)** under the scoped role. Disposable containers/network were removed, with no ResourceWarnings. 7.2 remains gated on pushed CI success.

CI gate: evidence head **`005db28d8b412c2ec20264270bc540780ea10847`**, containing implementation **`fdf747b56716076b173b2c0ffd33f0f5dbcc867d`**, [passed GitHub Actions](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46182435916) on **2026-11-29 (Asia/Colombo)**. API confirmed `status=completed`, `conclusion=success` before 7.2 began. Compose browser time: **8 passed (1.0 min)**.
