# Phase 7.3 · Resilience, execution-scope isolation, and privilege integration tests

Exercise the real RabbitMQ broker + PostgreSQL 17 + `agent-api` + `agent-dispatcher` + `agent-worker` pipeline end-to-end across failure, duplication, crash/lease recovery, execution-scope isolation, ownership, and least-privilege DB boundaries.

[Phase 7](phase7.md) · [Database job contracts](../../mvp/database/contracts.md#background-jobs-and-hosted-cutover) · [RabbitMQ spec](../../mvp/containers/rabbitmq/rabbitmq.md) · [Worker spec](../../mvp/containers/agent-worker/agent-worker.md)

## Progress

- [ ] Add live PostgreSQL 17 + RabbitMQ integration test suite in `project/services/agent/tests/test_resilience_and_isolation.py`:
  - **Broker downtime survival:** Accept a job via `POST /jobs` while RabbitMQ is unreachable or stopped; assert `agent.jobs` (`queued`) and `agent.dispatches` (`sent_at IS NULL`) exist in PostgreSQL, run `agent-dispatcher` against the down broker to verify `publish_attempts` / `last_error_code` tracking without failing the job, then start/connect RabbitMQ, run `agent-dispatcher` + `agent-worker`, and verify `GET /jobs/{job_id}` returns `succeeded` with one `agent.job_results` row.
  - **Duplicate delivery & duplicate publish idempotency:** Publish duplicate AMQP frames for the same `job_id` (both sequentially after completion and concurrently across worker slots); verify `agent.job_results` has 1 row, `agent.job_attempts` remains valid, and no corrupted state appears.
  - **Worker crash / lease-expiry recovery:** Insert/claim an attempt with an expired `lease_expires_at` (and test a real timed worker abort/soft-timeout on short test TTLs `1s`–`3s`); run recovery + worker and assert attempt #1 ends `'expired'` / `'transient_failure'`, attempt #2 claims cleanly, and `agent.job_results` points to `produced_by_attempt_id = attempt_2.id`.
  - **Retry rules (3 transient max vs immediate permanent stop):** Run deterministic `transient_always` job until `status = 'failed'` with 3 attempts; run deterministic `permanent_fail` job until `status = 'failed'` with 1 attempt and zero retry dispatches.
  - **Execution-scope isolation across shared DB & broker:** Enqueue jobs from Stack A (`ESTATEFLOW_EXECUTION_SCOPE=scope-a`) and Stack B (`ESTATEFLOW_EXECUTION_SCOPE=scope-b`) into the same PostgreSQL DB and RabbitMQ instance; run Stack A dispatcher + worker and prove Stack B's job stays `queued` with unsent dispatch (`sent_at IS NULL`, 0 attempts); run Stack B dispatcher + worker and prove Stack B completes solely its own job (plus explicit wrong-scope cross-queue frame injection probe proving worker claim guard still refuses foreign `execution_scope`).
  - **Privilege & actor boundary probes:** Verify `estateflow_agent` fails cleanly (`InsufficientPrivilege`) when attempting `DELETE` on `agent.*`, DDL, or `SELECT` on `property.listings` / `engagement.accounts`, and verify cross-account `GET /jobs/{job_id}` / `POST /jobs` returns `404` / `401`.
- [ ] Ensure tests run hermetically against disposable PostgreSQL + local/CI RabbitMQ with clean teardown and zero `ResourceWarning`s.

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
