# Phase 7.3 · Resilience, execution-scope isolation, and privilege integration tests

Exercise the real RabbitMQ broker + PostgreSQL 17 + `agent-api` + `agent-dispatcher` + `agent-worker` pipeline end-to-end across failure, duplication, crash/lease recovery, execution-scope isolation, ownership, and least-privilege DB boundaries.

[Phase 7](phase7.md) · [Database job contracts](../../mvp/database/contracts.md#background-jobs-and-hosted-cutover) · [RabbitMQ spec](../../mvp/containers/rabbitmq/rabbitmq.md) · [Worker spec](../../mvp/containers/agent-worker/agent-worker.md)

## Progress

- [x] Add live PostgreSQL 17 + RabbitMQ integration test suite in `project/services/agent/tests/test_resilience_and_isolation.py`:
  - **Broker downtime survival:** Accept a job via `POST /jobs` while RabbitMQ is unreachable or stopped; assert `agent.jobs` (`queued`) and `agent.dispatches` (`sent_at IS NULL`) exist in PostgreSQL, run `agent-dispatcher` against the down broker to verify `publish_attempts` / `last_error_code` tracking without failing the job, then start/connect RabbitMQ, run `agent-dispatcher` + `agent-worker`, and verify `GET /jobs/{job_id}` returns `succeeded` with one `agent.job_results` row.
  - **Duplicate delivery & duplicate publish idempotency:** Publish duplicate AMQP frames for the same `job_id` (both sequentially after completion and concurrently across worker slots); verify `agent.job_results` has 1 row, `agent.job_attempts` remains valid, and no corrupted state appears.
  - **Worker crash / lease-expiry recovery:** Insert/claim an attempt with an expired `lease_expires_at` (and test a real timed worker abort/soft-timeout on short test TTLs `1s`–`3s`); run recovery + worker and assert attempt #1 ends `'expired'` / `'transient_failure'`, attempt #2 claims cleanly, and `agent.job_results` points to `produced_by_attempt_id = attempt_2.id`.
  - **Retry rules (3 transient max vs immediate permanent stop):** Run deterministic `transient_always` job until `status = 'failed'` with 3 attempts; run deterministic `permanent_fail` job until `status = 'failed'` with 1 attempt and zero retry dispatches.
  - **Execution-scope isolation across shared DB & broker:** Enqueue jobs from Stack A (`ESTATEFLOW_EXECUTION_SCOPE=scope-a`) and Stack B (`ESTATEFLOW_EXECUTION_SCOPE=scope-b`) into the same PostgreSQL DB and RabbitMQ instance; run Stack A dispatcher + worker and prove Stack B's job stays `queued` with unsent dispatch (`sent_at IS NULL`, 0 attempts); run Stack B dispatcher + worker and prove Stack B completes solely its own job (plus explicit wrong-scope cross-queue frame injection probe proving worker claim guard still refuses foreign `execution_scope`).
  - **Privilege & actor boundary probes:** Verify `estateflow_agent` fails cleanly (`InsufficientPrivilege`) when attempting `DELETE` on `agent.*`, DDL, or `SELECT` on `property.listings` / `engagement.accounts`, and verify cross-account `GET /jobs/{job_id}` / `POST /jobs` returns `404` / `401`.
- [x] Ensure tests run hermetically against disposable PostgreSQL + local/CI RabbitMQ with clean teardown and zero `ResourceWarning`s.

## Acceptance check

Run `python -W error::ResourceWarning -m unittest discover -s project/services/agent/tests -v` against disposable PostgreSQL 17 (`estateflow_agent`) and RabbitMQ.

| Scenario | Expected result |
| --- | --- |
| Broker outage during `POST /jobs` then recovery | Outbox records failed publish attempt, survives outage, publishes on recovery, and completes job with 1 result. |
| Duplicate RabbitMQ delivery | At most 1 `agent.job_results` row and monotonic valid attempts (`<= 3`). |
| Interrupted worker lease recovery | Expired/timed-out attempt #1 recovers to attempt #2 and finishes `succeeded`. |
| Transient vs permanent failure limits | Transient exhausts at `attempt_no = 3`; permanent stops at `attempt_no = 1`. |
| Two scopes sharing DB + RabbitMQ | Scope A cannot dispatch or claim Scope B's jobs, even on an injected frame; Scope B finishes only Scope B's job. |
| `estateflow_agent` privilege probe | `DELETE`, DDL, and cross-schema `property.*` / `engagement.*` access fail with permission errors. |

## Implementation decisions

*(Record RabbitMQ broker fixture/ports used in unit vs integration runs, short test timeout values, and local + CI run evidence here during execution.)*

## Test design and verification

- Previous gate: 7.2 implementation `6e13d59` / evidence `23a82c3` passed full local acceptance (53 Property / 9 Engagement / 17 Agent / 14 standalone / 8 stack) and [CI](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46183441371) before 7.3 began (2026-11-29, Asia/Colombo).
- Add only disposable integration broker wiring here; production runtime Compose wiring stays in 7.4. Pin **`rabbitmq:4.4.1`** (current supported release), bind AMQP only to **127.0.0.1:5679**, and use fixture credentials. The `agent-tests` Compose profile starts it before Agent suites. Both startup and final teardown use `down --volumes` for this disposable project so broker queues and data cannot leak across runs.
- Resilience tests use actual Kombu confirms and actual Celery **prefork / concurrency=2** subprocesses, never eager task execution. A refused broker endpoint proves durable HTTP acceptance and real publish-error recording; reconnecting to the fixture completes the same job. Concurrent duplicate frames and post-completion redelivery must leave one attempt/result.
- Worker lease/heartbeat **1 s / 0.15 s**, normal test soft/hard timeout **3/4 s**. A real worker child is killed only after its recorded PID is verified to belong to the test's own process group; dispatcher lease recovery must finish on attempt 2. A separate **1/2 s** soft/hard timeout test proves soft failure classification and three-attempt exhaustion.
- Scope A and B share PostgreSQL and RabbitMQ but have distinct queues. Inject a frame naming B's job into A's route while labeling it A to exercise the DB claim guard, then prove B remains queued/unsent/zero-attempt until its own worker and dispatcher run. API reads remain account-scoped.
- PostgreSQL role probes assert actual **42501 / InsufficientPrivilege** failures for existing cross-service tables, DDL and DELETE. The plan's `engagement.accounts` example is not an actual table: account records live in `account.accounts`; probe both that and `engagement.conversations` without changing ownership.
- Each test joins/reaps its worker processes before closing temporary log files. RabbitMQ persistence is temporary and removed by the full runner. Structured executor inputs and bearer tokens never enter broker frames/logs. Cross-service identity/ownership fixtures remain deterministic here; the full live Cognito-fixture + Property + Engagement Agent API path follows in 7.4's container smoke test.

```sh
# Ubuntu WSL, cwd /home/sandaru/estateflow-phase04
export PATH=/home/sandaru/.nvm/versions/node/v24.22.3/bin:/usr/local/bin:/usr/bin:/bin
source /home/sandaru/.venvs/estateflow/bin/activate
python project/tests/integration/identity_acceptance.py
# Includes: python -W error::ResourceWarning -m unittest discover -s project/services/agent/tests -v
```

Implementation **`1fd2c72e22c92b00a9cd590323458221e123543b`**. Full local runner exited **0** on **2026-11-29 (Asia/Colombo)**: frontend lint/build/typecheck passed; **14 standalone checks (19.8 s)**; PostgreSQL 17 / **0002 (head)** / unchanged SQL assertions passed; **53 Property tests (26.426 s)**; **9 Engagement tests (2.033 s)**; **24 Agent tests (50.516 s)**, including seven actual RabbitMQ/Celery resilience cases; shared image build; **8 Compose browser checks (1.1 min)**. No ResourceWarnings. Worker processes/log files were closed; disposable containers, network and `estateflow-identity-test_agent-test-broker-data` volume were removed. 7.4 waits for pushed CI success.

CI gate: evidence head **`ef21233ac4e561203d0791b6e6d4fd91748b85da`**, containing implementation **`1fd2c72e22c92b00a9cd590323458221e123543b`**, [passed GitHub Actions](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46184433216) on **2026-11-29 (Asia/Colombo)**. API confirmed `status=completed`, `conclusion=success` before 7.4 began.
