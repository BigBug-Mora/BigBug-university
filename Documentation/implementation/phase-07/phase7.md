# Phase 7 · Durable background jobs

Implement durable background job acceptance (`agent-api`), PostgreSQL outbox publishing (`agent-dispatcher`), RabbitMQ routing with publisher confirms, Celery worker execution (`agent-worker`) with atomic claims, fenced lease heartbeats, bounded retry and expired-lease recovery, explicit execution scopes for local stacks and hosted deployment, a deterministic test job, and CI RabbitMQ + worker smoke verification. [Roadmap](../roadmap.md) · [Repository layout](../repository-layout.md) · [Phase 6 handoff](../phase-06/phase6.md#downstream-handoff)

## Progress and order

- [x] [7.1 · Agent runtime role, job acceptance API, and outbox dispatcher](phase7.1.md). Provision the scoped `estateflow_agent` PostgreSQL role, build the shared `project/services/agent/` image and configuration layer, configure RabbitMQ durable topology and publisher confirms, implement idempotent `POST /jobs` and recoverable `GET /jobs/{job_id}`, and implement `agent-dispatcher` transactional outbox publishing + reconciler ticks scoped by `ESTATEFLOW_EXECUTION_SCOPE`.
- [x] [7.2 · Celery worker claims, lease heartbeats, retry recovery, and deterministic test job](phase7.2.md). Implement the 2-slot `agent-worker` Celery entry point from the shared agent image, atomic PostgreSQL row-locked job claims (`execution_scope` verified), fenced lease heartbeats, soft/hard execution timeouts, expired-lease recovery, transient vs permanent retry rules up to 3 attempts, single-result persistence in `agent.job_results`, and a deterministic test job.
- [x] [7.3 · Resilience, execution-scope isolation, and privilege integration tests](phase7.3.md). Verify broker downtime survival, duplicate delivery / duplicate publish idempotency, worker crash lease expiry & recovery, transient 3-attempt vs permanent 1-attempt failure rules, dual-scope isolation across shared PostgreSQL + RabbitMQ, actor ownership isolation (`401`/`404`), and `estateflow_agent` privilege denials.
- [x] [7.4 · Compose multi-container wiring, CI RabbitMQ smoke suite, and cutover runbook](phase7.4.md). Wire `rabbitmq`, `agent-api`, `agent-dispatcher`, and `agent-worker` into `project/compose.yaml`, `project/compose.identity-test.yaml`, `project/tests/integration/identity_acceptance.py`, and `.github/workflows/ci.yml`, run multi-container downtime/duplicate/scope smoke checks, and publish the hosted cutover runbook.

## Scope and ownership

| Owner | Deliverable |
| --- | --- |
| Agent API (`agent-api`) | Owns `POST /jobs` acceptance and `GET /jobs/{job_id}` recoverable status. Resolves the authenticated caller, checks listing ownership via Property/Engagement HTTP APIs, binds `execution_scope`, commits `agent.jobs` (`queued`) and `agent.dispatches` (`dispatch_no = 1`) in one transaction, enforces `(requested_by_account_id, request_action_id)` idempotency (`409` on mismatch), and survives broker downtime. |
| Agent Dispatcher (`agent-dispatcher`) | Owns reading eligible unsent `agent.dispatches` joined to `agent.jobs` matching `ESTATEFLOW_EXECUTION_SCOPE` (`FOR UPDATE SKIP LOCKED`), publishing with RabbitMQ confirms to scope-qualified routing keys, recording `sent_at` vs `publish_attempts` / `last_attempt_at` / `last_error_code`, and reconciling stale `running` leases and due `retry_wait` / undispatched `queued` jobs. |
| RabbitMQ (`rabbitmq`) | Holds pinned durable exchanges/queues scoped per `execution_scope`, requires publisher confirms, and redelivers unacknowledged messages when a worker drops without ACK. |
| Agent Worker (`agent-worker`) | Runs Celery with 2 execution slots from the shared agent image, binds strictly to its `execution_scope` queue, acquires atomic `agent.jobs` claims (`claim_token`, `lease_expires_at`), heartbeats with lease fencing, respects explicit soft/hard timeouts, executes the Phase 07 deterministic test job, records outcomes in `agent.job_attempts` / `agent.job_results` / `agent.runs`, and triggers transient retries or immediate permanent stop. |
| AWS grants / Infrastructure / CI | Provisions `infra/aws/provision-agent-runtime.sql` and `infra/aws/grant-agent-runtime.sql`, wires Compose & `.github/workflows/ci.yml` RabbitMQ + worker smoke tests (`ci.md` item 4), and writes `infra/runbooks/background-jobs-cutover.md`. |

Use the existing PostgreSQL 17 `agent.*` tables (`0001_initial_schema.sql`), shared Cognito JWT verification (`project/shared/cognito.py`), and Property/Engagement API boundaries. Real Bedrock/Claude AI workflows (`property_inspector` and `showcase_creator`) belong to Phases 08 and 09.

[Database job contracts](../../mvp/database/contracts.md#background-jobs-and-hosted-cutover) · [Agent API spec](../../mvp/containers/agent-api/agent-api.md) · [Dispatcher spec](../../mvp/containers/agent-dispatcher/agent-dispatcher.md) · [RabbitMQ spec](../../mvp/containers/rabbitmq/rabbitmq.md) · [Worker spec](../../mvp/containers/agent-worker/agent-worker.md) · [CI design](../../mvp/ci/cd/ci.md)

## Phase acceptance

1. Accepting a job (`POST /jobs`) succeeds and persists `agent.jobs` (`queued`) + `agent.dispatches` (`dispatch_no = 1`) even when RabbitMQ is down; once RabbitMQ returns, `agent-dispatcher` publishes and clears the outbox backlog cleanly.
2. Duplicate broker deliveries or repeated dispatches for the same `job_id` execute safely without corrupting state and produce at most one `agent.job_results` row.
3. Interrupted worker execution (simulated crash/stall past `lease_expires_at` or soft timeout) recovers under the bounded retry rules (`1..3` attempts for transient/expired failures, immediate `failed` stop on permanent failure), and `GET /jobs/{job_id}` reflects accurate live and terminal status.
4. Two independent stacks configured with distinct `ESTATEFLOW_EXECUTION_SCOPE` values against shared PostgreSQL/RabbitMQ cannot dispatch or execute each other's jobs.
5. `estateflow_agent` has zero DDL or cross-schema (`property.*`, `engagement.*`) database grants, cross-account callers receive `401`/`404`, and the full Compose + CI RabbitMQ worker smoke check passes without AWS credentials.

## Decisions and open questions

- **Preserve `0001_initial_schema.sql` constraints:** `agent.jobs.job_kind` currently enforces `CHECK (job_kind IN ('inspect_listing', 'generate_showcase'))`, and `agent.runs.workflow` enforces `CHECK (workflow IN ('seller_agent', 'buyer_agent', 'property_inspector', 'showcase_creator'))`. Keep `0001` unchanged for Phase 07 and route the deterministic test job cleanly through `'inspect_listing'` / `'generate_showcase'` backed by an explicit deterministic executor boundary (`ESTATEFLOW_AGENT_EXECUTOR=deterministic` or validated test directive in `input_snapshot`), leaving Phases 08–09 to register live LLM workflows at that exact interface.
- **No cross-schema DB queries from `agent.*`:** Following `containers.md` and `contracts.md`, `estateflow_agent` receives privileges exclusively inside `agent.*`. Seller identity and listing ownership checks during `POST /jobs` call `Engagement` and `Property` HTTP endpoints (verified in `project/services/property/` and `project/services/engagement/` before coding 7.1).
- **Pinned timeouts and retry bounds (configurable via env for fast deterministic tests):** Default attempt limit `3` (matching `agent.job_attempts.attempt_no BETWEEN 1 AND 3`), default worker concurrency `2` (`agent-worker.md`), default lease TTL `60s`, heartbeat interval `15s`, Celery soft timeout `120s`, hard timeout `150s`, bounded retry backoff (`1s`–`30s`), and dispatcher poll/publish timeout bounds; integration tests override TTLs and timeouts downward (`1s`–`3s`) via env vars so lease expiry and timeout recovery finish quickly.
- **Scope-qualified routing and DB double-check:** Configure `ESTATEFLOW_EXECUTION_SCOPE` on every runtime environment (`local-<dev>`, `ci`, `hosted`). Route jobs via scope-specific RabbitMQ queue/routing key (`estateflow.jobs.<scope>`) **and** verify `job.execution_scope == settings.execution_scope` in both `agent-dispatcher` SQL filters and `agent-worker`'s atomic `FOR UPDATE` claim query so a misrouted broker frame still cannot be claimed by another scope.
- **Shared image and `.dockerignore` parity:** `agent-api`, `agent-dispatcher`, and `agent-worker` must build from one `project/services/agent/Dockerfile` using the `project/` build context (mirroring Property/Engagement with `project/.dockerignore` updated to include `services/agent/`).

## Downstream handoff

Phases 08 (`Property Inspector Agent`) and 09 (`Property Showcase Creator Agent`) implement the real LangGraph/Bedrock workflow handlers behind the Phase 07 worker executor registry using `inspect_listing` and `generate_showcase`, calling `Property` APIs and recording step traces in `agent.runs`. Phases 10–14 wire Seller Workspace UI triggers and recoverable polling to `agent-api`. Phase 17 provisions dedicated hosted RabbitMQ/worker credentials, sets the hosted `ESTATEFLOW_EXECUTION_SCOPE`, and follows `infra/runbooks/background-jobs-cutover.md`.

## Execution decisions

Planning commit `7e68353f10c0233fe3781115063ffe248504afbb` [passed CI on attempt 2](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46180964086) before 7.1 implementation (2026-11-29, Asia/Colombo); the first attempt hit an existing S3 fixture host-port collision on the runner. `0001` stays immutable. Migration `0002` persists bounded immutable job inputs, and existing `available_at` columns implement the plan's retry/publish deadlines. Agent ownership checks use a narrow Property-owned authenticated revision HTTP operation and Engagement's existing account resolver, with receiver-scoped service credentials and zero cross-schema Agent SQL. [7.1 decisions](phase7.1.md#contract-decisions-and-prerequisite)

## Completion evidence

Completed sequentially on **2026-11-29 (Asia/Colombo)**. Each subphase passed full local WSL acceptance and pushed GitHub Actions CI before its successor began.

| Subphase | Implementation / evidence | Property / Engagement / Agent / standalone / Compose | CI |
| --- | --- | --- | --- |
| 7.1 | `fdf747b` / `005db28` | 53 / 9 / 8 / 14 / 8 | [Passed](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46182435916) |
| 7.2 | `6e13d59` / `23a82c3` | 53 / 9 / 17 / 14 / 8 | [Passed](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46183441371) |
| 7.3 | `1fd2c72` / `ef21233` | 53 / 9 / 24 / 14 / 8 | [Passed](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46184433216) |
| 7.4 | `15d080f` / closeout pushed below | 53 / 9 / 24 / 14 / 1 jobs HTTP smoke + 8 Playwright | [Passed](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46190079841) |

Full timings, commands, cleanup verification, and full Git SHAs are recorded in [7.4 verification](phase7.4.md#implementation-decisions-and-verification). Phase 07 and the roadmap are ticked after both full local acceptance and pushed CI succeeded.
