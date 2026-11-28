# Phase 7.2 · Celery worker claims, lease heartbeats, retry recovery, and deterministic test job

Implement the 2-slot `agent-worker` Celery process inside the shared `project/services/agent/` image, covering atomic row-locked job claims with `execution_scope` enforcement, fenced lease heartbeats, soft/hard execution timeouts, expired-lease recovery, transient vs permanent retry rules up to 3 attempts, single-result persistence in `agent.job_results`, and a deterministic test job.

[Phase 7](phase7.md) · [Worker spec](../../mvp/containers/agent-worker/agent-worker.md) · [Database job contracts](../../mvp/database/contracts.md#background-jobs-and-hosted-cutover) · [Agent jobs schema](../../mvp/database/schema.md#agent-jobs-and-runs)

## Progress

- [x] Implement `project/services/agent/claims.py` for PostgreSQL-backed claim, heartbeat, expiry, and result state transitions using `estateflow_agent`:
  - **Atomic claim (`claim_job_attempt`):** Open transaction, `SELECT * FROM agent.jobs WHERE id = :job_id FOR UPDATE`. Reject without side effects if missing or `job.execution_scope != settings.execution_scope`. Return terminal no-op if `agent.job_results` already exists or `job.status IN ('succeeded', 'failed', 'superseded')`. Reject retryable/redelivery skip if an active `running` attempt exists with `lease_expires_at > now()`. If a `running` attempt exists with `lease_expires_at <= now()`, transition that stale attempt to `'expired'`. Enforce attempt budget `prior_attempts < 3`; if exhausted (`>= 3`), mark job `failed` (`finished_at = now()`) with no claim. Otherwise create/update `agent.runs` (`status = 'running'`), insert `agent.job_attempts` (`attempt_no = prior_attempts + 1`, unique `claim_token = uuid4()`, `worker_id`, `status = 'running'`, `claimed_at = heartbeat_at = now()`, `lease_expires_at = now() + lease_ttl`), and set `agent.jobs.status = 'running'`.
  - **Fenced heartbeat (`renew_attempt_lease`):** `UPDATE agent.job_attempts SET heartbeat_at = now(), lease_expires_at = now() + :lease_ttl WHERE id = :attempt_id AND claim_token = :claim_token AND status = 'running' AND lease_expires_at > now()`; raise a fencing error if `rowcount != 1` so an expired worker stops work promptly.
  - **Fenced outcome completion (`complete_attempt_success`, `complete_attempt_failure`):** Check `claim_token` and active `'running'` status before writing terminal changes:
    - Success inserts `agent.job_results` (`job_id`, `produced_by_attempt_id`, `validated_output`, optional `saved_property_showcase_id`) with `ON CONFLICT (job_id) DO NOTHING`, marks attempt `'succeeded'`, run `'succeeded'`, and `agent.jobs` `'succeeded'` (`finished_at = now()`).
    - Transient failure (including worker soft timeout) marks attempt `'transient_failure'`; if `attempt_no < 3`, updates `agent.jobs` to `'retry_wait'` (`retry_at = now() + bounded_backoff`) and inserts the next `agent.dispatches` row (`dispatch_no = max + 1`, `next_attempt_at = retry_at`); if `attempt_no == 3`, marks `agent.jobs` `'failed'` (`finished_at = now()`).
    - Permanent failure marks attempt `'permanent_failure'` and immediately marks `agent.jobs` `'failed'` (`finished_at = now()`) with zero further dispatches.
- [x] Add stale-lease & `retry_wait` recovery sweep (`recover_stale_jobs_and_attempts`) invoked periodically by `agent-dispatcher` (reusing its active scheduling loop so recovery continues even if workers restart or lose RabbitMQ deliveries):
  - Lock eligible `agent.jobs` in `status = 'running'` whose active `agent.job_attempts` row has `lease_expires_at <= now()` (`FOR UPDATE SKIP LOCKED`), mark that attempt `'expired'`, and apply the exact 3-attempt rule (`retry_wait` + new `agent.dispatches` row if `attempt_no < 3`, else `failed` + `finished_at = now()`).
  - Ensure `retry_wait` jobs past `retry_at` without a pending unsent `agent.dispatches` row receive a fresh dispatch row for immediate pickup.
- [x] Implement deterministic test job executor (`project/services/agent/deterministic.py`) registered behind a clean executor registry so Phases 08–09 can register real LangGraph/Bedrock agents cleanly:
  - Executes without external AWS/LLM calls when deterministic mode is active (`ESTATEFLOW_AGENT_EXECUTOR=deterministic` or deterministic test scenarios in `input_snapshot`).
  - Supports explicit deterministic modes (`succeed`, `transient_then_succeed` with failure count `k`, `transient_always`, `permanent_fail`, `stall_ms` to trigger heartbeat renewal or soft/hard timeout / lease expiration), returning structured JSON `validated_output` recording `job_id`, `attempt_no`, `execution_scope`, and deterministic step metadata, plus updating `agent.runs`.
- [x] Implement `project/services/agent/worker.py` (Celery app + task entry point):
  - Bind strictly to `ESTATEFLOW_EXECUTION_SCOPE` queue (`estateflow.jobs.<scope>`), set `worker_concurrency = 2`, `worker_prefetch_multiplier = 1`, `task_acks_late = True`, `task_reject_on_worker_lost = True`, explicit `task_soft_time_limit` and `task_time_limit`, and run a daemon/background heartbeat thread during task execution that checks fencing and cleans up deterministically (`ResourceWarning` clean).
  - Never treat RabbitMQ ACK as completion authority: ACK safely after PostgreSQL outcome persistence (or on safe non-retryable terminal/wrong-scope/already-completed guard so duplicate frames do not spin-loop).
- [x] Add unit tests in `project/services/agent/tests/test_worker_claims.py` covering atomic claim serialization, duplicate-claim rejection while lease is fresh, stale-claim takeover & expiry fencing, transient 3-attempt exhaustion vs attempt-2 recovery, permanent immediate stop, and single-row `agent.job_results` invariant.

## Acceptance check

Run `python -W error::ResourceWarning -m unittest project/services/agent/tests/test_worker_claims.py -v` against disposable PostgreSQL 17 with `estateflow_agent`.

| Scenario | Expected result |
| --- | --- |
| Fresh valid claim + heartbeat renewal + deterministic success | Attempt #1 acquires unique `claim_token`, renews lease, saves one `agent.job_results` row, and sets `agent.jobs.status = 'succeeded'`. |
| Duplicate execution / concurrent claim attempt while lease is live | Second claim sees active lease (`lease_expires_at > now()`) or completed `agent.job_results`, leaves exactly 1 logical result, and does not create an extra running attempt. |
| Expired lease fencing (`lease_expires_at <= now()`) | Late heartbeat/completion from stalled attempt #1 fails fencing; recovery + attempt #2 completes cleanly with `attempt_no = 2`. |
| Transient failure (`fail_first_n = 1` vs `always`) | `fail_first_n = 1` transitions `retry_wait` and succeeds on attempt #2; `transient_always` fails permanently on attempt #3 (`failed`, zero attempt #4). |
| Permanent failure | Marks attempt `'permanent_failure'` and job `'failed'` on attempt #1 with zero retry dispatches. |
| Foreign `execution_scope` payload delivered to worker | Worker skips claim with zero mutations to `agent.jobs` / `agent.job_attempts`. |

## Implementation decisions

*(Record chosen heartbeat concurrency strategy, backoff defaults, Celery serializer/broker settings, and local + CI run evidence here during execution.)*

## Contract decisions and verification

- Previous gate: implementation `fdf747b` / evidence `005db28` passed full local acceptance (53 Property / 9 Engagement / 8 Agent / 14 standalone / 8 stack), shared image packaging and [CI](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46182435916) before 7.2 began on 2026-11-29 (Asia/Colombo).
- `claims.py` locks the job first for every claim/completion. Scope and terminal/result guards precede any mutation. Heartbeat and final attempt updates require the attempt ID, token, running status and **unexpired `clock_timestamp()` deadline**. Use the actual database wall clock rather than a transaction-start timestamp that could predate a lock wait. Each attempt creates its own run; expired runs close as failed with a safe `lease_expired` code.
- `outbox.py` allocates dispatch numbers under the job lock. `recovery.py` applies the same three-attempt rule to expired workers; the existing dispatcher sweep repairs missing due queued/retry dispatches, all within its configured scope. Retry/publish deadlines use the existing `available_at` columns as resolved in 7.1.
- One daemon heartbeat thread per execution renews through independent short SQLAlchemy/NullPool transactions, signals lease loss, and is stopped/joined on every exit. Executors receive a cooperative checkpoint and must use bounded external calls. The final DB fence remains authoritative if a provider blocks until the Celery hard timeout.
- Default lease/heartbeat **60/15 seconds**, soft/hard timeout **120/150 seconds**, retry backoff **1–30 seconds**. Unit tests use a **1-second lease / 0.15-second heartbeat**. Celery uses exactly **2 slots**, prefetch **1**, late ACK, reject-on-worker-loss, JSON only, no broker result backend and one explicit scope queue. DB outages reject/requeue transport messages; PostgreSQL recovery handles orphaned claims. No broker ACK is used as completion authority.
- `executors.register(name, job_kind, handler)` is the extension interface; deterministic handlers register for both schema-supported kinds. Workflows receive immutable accepted inputs and IDs, never a stored bearer token. Deterministic execution requires explicit `ESTATEFLOW_AGENT_EXECUTOR=deterministic`; unconfigured or invalid handlers fail closed. Handlers return validated bounded JSON; the worker alone owns claims/results/retries. No AWS or model calls are introduced.

```sh
# Ubuntu WSL, cwd /home/sandaru/estateflow-phase04
export PATH=/home/sandaru/.nvm/versions/node/v24.22.3/bin:/usr/local/bin:/usr/bin:/bin
source /home/sandaru/.venvs/estateflow/bin/activate
python project/tests/integration/identity_acceptance.py
# Includes: python -W error::ResourceWarning -m unittest discover -s project/services/agent/tests -v
```

Implementation **`6e13d59d982a4fce792dc6fc329bb06e705a0490`**. Full runner exited **0** on **2026-11-29 (Asia/Colombo)**: frontend lint/build/typecheck passed; **14 standalone checks (20.0 s)**; PostgreSQL 17 / **0002 (head)** / original SQL assertions passed; **53 Property tests (21.994 s)**; **9 Engagement tests (1.871 s)**; **17 Agent tests (9.270 s)**; shared image build; **8 Compose browser checks (59.1 s)**. The additional exact focused command `python -W error::ResourceWarning -m unittest project/services/agent/tests/test_worker_claims.py -v` passed **9 tests (8.331 s)** against the same disposable runtime role. No ResourceWarnings; disposable containers/network were removed. 7.3 waits for pushed CI success.

CI gate: evidence head **`23a82c3b3bef6a4ab26bd852058186563f2e5cd6`**, containing implementation **`6e13d59d982a4fce792dc6fc329bb06e705a0490`**, [passed GitHub Actions](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46183441371) on **2026-11-29 (Asia/Colombo)**. API confirmed `status=completed`, `conclusion=success` before 7.3 began.
