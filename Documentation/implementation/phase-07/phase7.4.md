# Phase 7.4 · Compose multi-container wiring, CI RabbitMQ smoke suite, and cutover runbook

Wire `rabbitmq`, `agent-api`, `agent-dispatcher`, and `agent-worker` into Compose and GitHub Actions CI (`ci.md` item 4), execute full multi-container downtime/duplicate/scope smoke verification, and publish the hosted cutover and local-stack drain runbook.

[Phase 7](phase7.md) · [Containers index](../../mvp/containers/containers.md) · [CI design](../../mvp/ci/cd/ci.md) · [Database job contracts](../../mvp/database/contracts.md#background-jobs-and-hosted-cutover)

## Progress

- [ ] Wire `rabbitmq` (pinned image tag, healthcheck, persistent volume), `agent-api`, `agent-dispatcher`, and `agent-worker` (all three Agent services built from `project/services/agent/Dockerfile` with distinct commands/entrypoints and explicit `ESTATEFLOW_EXECUTION_SCOPE`) into `project/compose.yaml` and `project/compose.identity-test.yaml` (preserving existing health-only and identity startup behavior cleanly). Update `project/main.py` if needed so documented entry-point summaries match.
- [ ] Extend `project/tests/integration/identity_acceptance.py` and `.github/workflows/ci.yml`:
  - Provision `estateflow_agent` (`infra/aws/provision-agent-runtime.sql`, `infra/aws/grant-agent-runtime.sql`) in the disposable PostgreSQL 17 setup step.
  - Run `project/services/agent/tests` against disposable PostgreSQL 17 and RabbitMQ.
  - Add multi-container Compose smoke verification (`ci.md` item 4: RabbitMQ + worker smoke test) exercising:
    1. Submitting a real HTTP `POST /jobs` through `agent-api` while `rabbitmq` is stopped (`docker compose stop rabbitmq`), confirming `202`/`queued` acceptance, starting `rabbitmq` back up, and verifying `agent-dispatcher` + `agent-worker` finish the deterministic job (`GET /jobs/{job_id}` -> `succeeded` + `validated_output`).
    2. Injecting duplicate delivery / duplicate `request_action_id` and verifying single logical result.
    3. Running a second one-shot dispatcher/worker with a different `ESTATEFLOW_EXECUTION_SCOPE` against the Compose DB/broker and confirming scope isolation.
- [ ] Write `infra/runbooks/background-jobs-cutover.md` documenting:
  - Execution-scope naming (`local-<name>`, `ci`, `hosted`), dedicated RabbitMQ per environment rule (`rabbitmq.md`), and how local laptops sharing `estateflow-dev` avoid interfering with hosted or teammate jobs (`contracts.md#background-jobs-and-hosted-cutover`).
  - Hosted cutover checklist: draining or terminating pre-cutover local jobs in shared RDS if applicable, rotating/activating hosted `ESTATEFLOW_EXECUTION_SCOPE`, applying `provision-agent-runtime.sql` + `grant-agent-runtime.sql`, verifying RabbitMQ vhost/queue isolation, and running post-cutover smoke verification.
- [ ] Perform final clean Phase 07 walkthrough (lint/build/typecheck, standalone checks, Property + Engagement + Agent unit/integration tests, Compose browser + RabbitMQ/worker smoke tests) with all disposable containers/volumes cleaned afterward, and verify CI passes on the pushed PR/commit.

## Acceptance check

Run the full local + CI gate (`python project/tests/integration/identity_acceptance.py`), confirming all frontend, standalone, Property, Engagement, Agent, Playwright, and Compose RabbitMQ + worker smoke checks pass cleanly.

| Scenario | Expected result |
| --- | --- |
| Full Compose stack up + `agent-api` health | `db`, `rabbitmq`, `property-service`, `engagement-service`, `agent-api`, `agent-dispatcher`, `agent-worker`, and `frontend` reach healthy state without warnings or leftover containers after teardown. |
| Compose broker-restart job flow | Job accepted via `agent-api` during `rabbitmq` outage completes automatically via `agent-dispatcher` + `agent-worker` once `rabbitmq` restarts. |
| CI GitHub Actions run | `.github/workflows/ci.yml` executes migrations, role grants, unit/integration suites (Property, Engagement, Agent), Playwright specs, and the Compose RabbitMQ + worker smoke check cleanly without AWS credentials. |
| Hosted cutover runbook | `infra/runbooks/background-jobs-cutover.md` specifies exact SQL/CLI steps for `estateflow_agent`, `ESTATEFLOW_EXECUTION_SCOPE`, shared-DB drain, and broker isolation. |

## Implementation decisions

*(Record pinned RabbitMQ image tag, Compose profile choices, runbook review notes, and final Phase 07 local + CI completion evidence here during execution.)*
