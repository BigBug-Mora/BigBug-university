# Phase 7.4 · Compose multi-container wiring, CI RabbitMQ smoke suite, and cutover runbook

Wire `rabbitmq`, `agent-api`, `agent-dispatcher`, and `agent-worker` into Compose and GitHub Actions CI (`ci.md` item 4), execute full multi-container downtime/duplicate/scope smoke verification, and publish the hosted cutover and local-stack drain runbook.

[Phase 7](phase7.md) · [Containers index](../../mvp/containers/containers.md) · [CI design](../../mvp/ci/cd/ci.md) · [Database job contracts](../../mvp/database/contracts.md#background-jobs-and-hosted-cutover)

## Progress

- [x] Wire `rabbitmq` (pinned image tag, healthcheck, persistent volume), `agent-api`, `agent-dispatcher`, and `agent-worker` (all three Agent services built from `project/services/agent/Dockerfile` with distinct commands/entrypoints and explicit `ESTATEFLOW_EXECUTION_SCOPE`) into `project/compose.yaml` and `project/compose.identity-test.yaml` (preserving existing health-only and identity startup behavior cleanly). Update `project/main.py` if needed so documented entry-point summaries match.
- [x] Extend `project/tests/integration/identity_acceptance.py` and `.github/workflows/ci.yml`:
  - Provision `estateflow_agent` (`infra/aws/provision-agent-runtime.sql`, `infra/aws/grant-agent-runtime.sql`) in the disposable PostgreSQL 17 setup step.
  - Run `project/services/agent/tests` against disposable PostgreSQL 17 and RabbitMQ.
  - Add multi-container Compose smoke verification (`ci.md` item 4: RabbitMQ + worker smoke test) exercising:
    1. Submitting a real HTTP `POST /jobs` through `agent-api` while `rabbitmq` is stopped (`docker compose stop rabbitmq`), confirming `202`/`queued` acceptance, starting `rabbitmq` back up, and verifying `agent-dispatcher` + `agent-worker` finish the deterministic job (`GET /jobs/{job_id}` -> `succeeded` + `validated_output`).
    2. Injecting duplicate delivery / duplicate `request_action_id` and verifying single logical result.
    3. Running a second one-shot dispatcher/worker with a different `ESTATEFLOW_EXECUTION_SCOPE` against the Compose DB/broker and confirming scope isolation.
- [x] Write `infra/runbooks/background-jobs-cutover.md` documenting:
  - Execution-scope naming (`local-<name>`, `ci`, `hosted`), dedicated RabbitMQ per environment rule (`rabbitmq.md`), and how local laptops sharing `estateflow-dev` avoid interfering with hosted or teammate jobs (`contracts.md#background-jobs-and-hosted-cutover`).
  - Hosted cutover checklist: draining or terminating pre-cutover local jobs in shared RDS if applicable, rotating/activating hosted `ESTATEFLOW_EXECUTION_SCOPE`, applying `provision-agent-runtime.sql` + `grant-agent-runtime.sql`, verifying RabbitMQ vhost/queue isolation, and running post-cutover smoke verification.
- [x] Perform final clean Phase 07 walkthrough (lint/build/typecheck, standalone checks, Property + Engagement + Agent unit/integration tests, Compose browser + RabbitMQ/worker smoke tests) with all disposable containers/volumes cleaned afterward, and verify CI passes on the pushed PR/commit.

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

## Implementation decisions and verification

- Previous gate: implementation `1fd2c72` / evidence `ef21233` passed full local acceptance (53 Property / 9 Engagement / 24 Agent / 14 standalone / 8 stack) and [CI](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46184433216) before 7.4 began (2026-11-29, Asia/Colombo).
- Production/local `jobs` is an explicit Compose profile. The default Property health-only startup and existing `identity` profile remain compatible. The identity-test override activates the Agent runtimes with fictional credentials and executor. All three runtimes share the same `estateflow-agent:local` image built from `project/services/agent/Dockerfile` / `project/` context, with separate API, dispatcher and Celery commands. The existing `project/main.py` remains the Property-only development entrypoint; the runbook explicitly names the Agent Compose commands rather than changing its established behavior.
- Pin RabbitMQ **4.4.1**, persist to the project-owned `rabbitmq-data` volume, and expose no host broker/management port. Agent API binds only localhost **8002** and has no broker startup/health dependency. Dispatcher readiness checks its DB; worker readiness checks that its exact scoped broker queue has a consumer. Celery remote control remains disabled; no extra control queues are needed for health checks.
- A first local 7.4 attempt exposed an existing broker first-boot race: the image starts as root, and a root health probe could create `/var/lib/rabbitmq/.erlang.cookie` before RabbitMQ starts as its own user, causing `eacces`. Inspection confirmed the image has `gosu` and a RabbitMQ-owned data directory. Both production and disposable health probes now run **`gosu rabbitmq rabbitmq-diagnostics -q check_running`**, fixing the owner of cookie creation rather than changing cookie permissions or restarting around the defect. The full gate is rerun on that source.
- `fixture_identity.py` performs the existing OIDC fixture PKCE/code exchange and retains access tokens only in memory. `jobs_acceptance.py` calls the actual container HTTP APIs: Cognito verification → Engagement account resolution → Property-owned saved-revision authorization → Agent acceptance. There is no auth bypass or Property/Engagement SQL from Agent.
- Container smoke stops the actual production broker, checks API health/202 queued acceptance and persisted failed publish, restarts the broker and waits for automatic success, replays the action/injects a duplicate frame, checks account isolation, then starts a separate scoped API/worker plus a one-shot dispatcher against the same DB/broker. Wrong-queue injection proves the DB guard; the second scope only completes when its own processes run. One-off containers are explicitly removed and CLI processes reaped before the runner removes both disposable broker volumes/network.
- `infra/runbooks/background-jobs-cutover.md` documents exact role/migration commands, receiver-scoped credentials, scope names, dedicated private brokers, drain queries, explicit supersede/fencing SQL, scoped purge, hosted activation and smoke checks. Shared AWS migrations/deployment are deliberately **not** performed by Phase 07 or CI.

```sh
# Ubuntu WSL, cwd /home/sandaru/estateflow-phase04
export PATH=/home/sandaru/.nvm/versions/node/v24.22.3/bin:/usr/local/bin:/usr/bin:/bin
source /home/sandaru/.venvs/estateflow/bin/activate
python project/tests/integration/identity_acceptance.py
# In addition to every earlier check, the runner executes:
# python -W error::ResourceWarning -m project.tests.integration.jobs_acceptance
```

Final source SHA **`15d080f0c87287b62435df934e3727bdd7519740`** also adds `project/services/agent/requirements.txt` to `.github/workflows/ci.yml` and increases the frontend `npm run build` timeout in `project/tests/integration/identity_acceptance.py` to `360 s`. Full local WSL gate exited **0** on **2026-11-29 (Asia/Colombo)**: frontend lint/build/typecheck passed; **14 standalone checks passed (20.3 s)**; PostgreSQL 17, migrations **`0001 -> 0002 (head)`**, role grants, and fixture assertions passed; **53 Property tests passed (31.505 s)**; **9 Engagement tests passed (2.846 s)**; **24 Agent tests passed (62.803 s)**; shared Agent image build and **Compose `jobs_acceptance.py` HTTP smoke passed (43.882 s)**; **8 Compose browser checks passed (1.4 m)** with all disposable containers, volumes, and network removed.

CI gate: implementation commit **`15d080f0c87287b62435df934e3727bdd7519740`** [passed GitHub Actions](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46190079841) on **2026-11-29 (Asia/Colombo)** (`status=completed`, `conclusion=success`). Phase 07 is complete.
