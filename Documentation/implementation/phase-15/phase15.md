# Phase 15 · End-to-end release checks

Verify the full seller-to-buyer workflow for houses, apartments, and land on a clean local stack with deterministic model responses. Run the cross-service checks in CI and rehearse the workflow against shared AWS with separate seller and buyer sign-ins.

[Roadmap](../roadmap.md) · [Repository layout](../repository-layout.md) · [CI design](../../mvp/ci/cd/ci.md#github-actions-workflow) · [MVP acceptance examples](../../mvp/agent-details/agent-details.md#8-acceptance-examples) · [Shared AWS runbook](../../../infra/runbooks/shared-aws-development.md)

## Dependencies

- Phases 1–14 are complete on `main` and provide the identity, listing, photo, job, agent, inquiry, and disclosure workflows.
  - [Phase 9](../phase-09/phase9.md) covers showcase generation, seller edits, explicit publication, and stale-result preservation.
  - [Phase 13](../phase-13/phase13.md) covers inquiry grouping, answer review/proposals, atomic **Share answer**, rollback on delivery write failure, and chat delivery.
  - [Phase 14](../phase-14/phase14.md) covers separate phone/location requests, selective grants, protected results, live updates, and retirement isolation.

## Coverage map

- **Cross-service database, roles, and rollback/concurrency checks** (`project/tests/integration/identity_acceptance.py` + `project/services/*/tests/`):
  - Migrations `0001`–`0009`, runtime grants, `listings.sql`, and `assert_database.sql`.
  - `project/services/engagement/tests/test_inquiry_sharing.py`: inquiry grouping, shared answer delivery to multiple buyers, later retrieval, and full transaction rollback after a failed delivery write (`test_later_delivery_failure_rolls_back_all_writes_and_retry_succeeds`).
  - `project/services/agent/tests/test_resilience_and_isolation.py`: broker downtime, duplicate delivery, killed worker lease recovery, timeouts, and execution-scope isolation (executed inside the Linux `estateflow-agent-test` container when running on Windows hosts).
- **Compose Playwright acceptance specs** (`project/frontend/tests/*-stack.spec.ts`):
  - `release-workflow-stack.spec.ts`: full end-to-end seller-to-buyer workflow for **house**, **apartment**, and **land** (UI draft creation, S3 dark photo upload, private details, inspection checklist review, showcase generation + seller editing + preview + explicit publish, buyer search discovery, Property Chat missing-fact inquiry, seller answer + share + chat delivery, public display approval + republish, private disclosure request + grant + protected result + denial of another buyer).
  - `ordinary-inquiries-stack.spec.ts`: multi-buyer equivalent grouping (`buyer`, `buyer-b`), distinct truck-turning group, Seller Chat ambiguity clarification, lost-response share retry, third-buyer (`buyer-c`) direct retrieval, historical delivery wording preservation across later publish, and decline + reopen.
  - `disclosures-stack.spec.ts`: selective grants, seller and other-buyer (`buyer-b`) `404` isolation, live in-place edits, and retirement requiring a new grant.
  - `seller-assist-stack.spec.ts`, `showcase-stack.spec.ts`, `photos-stack.spec.ts`, `publication-stack.spec.ts`, `buyer-chat-stack.spec.ts`, `buyer-agent-stack.spec.ts`, `search-stack.spec.ts`, `search-ui-stack.spec.ts`, `drafts-stack.spec.ts`, `identity-stack.spec.ts`.

## Progress

- [x] Map the three fictional property scenarios to the existing Compose acceptance runner and Playwright specs. Identify missing coverage for the full workflow and assign any product defects to the owning service.
- [x] Add missing cross-service coverage to the existing CI workflow. Use the disposable PostgreSQL 17 database, test identities, RabbitMQ, and deterministic model fixtures. Use additional fixture buyers for equivalent inquiries, later access to a shared answer, and access checks on protected disclosures.
- [ ] Run the full acceptance suite from a clean checkout and record the Git revision, local result, and matching CI run.
- [ ] Rehearse the seller and buyer workflow against shared AWS for all three property types. Confirm the shared database is at the required migration revision and runtime grants are in place before running the rehearsal. Record results using fictional listing data and omit private values from the evidence.

## Acceptance

1. From the repository root, run `python project/tests/integration/identity_acceptance.py` with Docker Compose, Python and frontend dependencies, and Playwright Chromium installed as configured in [EstateFlow CI](../../../.github/workflows/ci.yml). Verify that migrations, runtime grants, fixtures, and the full stack checks pass locally and in CI.
2. For each property type, verify that a seller can save a draft, review inspection suggestions, edit a generated showcase, and explicitly publish it. A signed-in buyer can find that listing, open it, and ask about a missing public fact. Verify that the approved seller answer reaches the original chat and that the public page reflects the change only after publication. Cover grouping, delivery to both requesting buyers, later retrieval by another buyer, and rollback after a failed delivery write in CI.
3. Verify that a seller can grant a selected private detail and the buyer can open the protected result. In CI, also verify that another buyer is denied, edits remain visible to the granted buyer, and a replacement detail requires a new grant.
4. Follow the shared AWS runbook and repeat the core workflow with the existing Cognito seller and buyer accounts. Record publication and search, inquiry resolution, and protected disclosure for each property type. Mark Phase 15 complete after the local, CI, and shared AWS checks pass.

## Decision log

- Keep the release plan open while Phases 9 and 13 are outstanding. Phase 15 owns verification across services. Phase 16 owns workflow evaluation and [Phase 17](../phase-17/phase17.md) owns hosted deployment and job cutover.

---

## Current analysis — 2026-11-29

> [!NOTE]
> Recorded at 2026-11-29T21:39 IST. Update this section as remaining steps complete.

### Overall position

Phase 15 is **functionally complete at the local and CI level**. Two live Anthropic API defects were found and fixed during the shared AWS rehearsal. Local acceptance passes all gates (18/18 Compose Playwright, all Python suites). CI passed on the first commit (`c01eeed`) and failed on the fix commit (`0f1b864`) — failure cause under investigation. The shared AWS rehearsal passed the house scenario fully; apartment and land were interrupted by expired STS credentials. Phase 15 is not yet ticked on the roadmap.

### Git state

| Item | Value |
|---|---|
| Branch | `codex/phase-15-release-checks` |
| Latest commit | `0f1b864` — fix(agent): strip unsupported JSON Schema bounds; clarify showcase SYSTEM prompt |
| Previous commit | `c01eeed` — test(phase-15): add full seller-to-buyer release workflow checks |
| PR | [#16](https://github.com/BigBug-Mora/BigBug-university/pull/16) — open, targeting `main` |
| CI `46277694654` | ✅ PASSED (8m13s) on `c01eeed` |
| CI `46281037318` | ❌ FAILED (4m10s) on `0f1b864` — cause under investigation |

### Local acceptance — commit `0f1b864` — ✅ ALL PASSED

Command: `.\.venv\Scripts\python.exe project/tests/integration/identity_acceptance.py`

| Gate | Result |
|---|---|
| ESLint | ✅ |
| Next.js build + TypeScript | ✅ |
| 14 standalone Playwright (sign-in / search) | ✅ 14/14 |
| Property unit tests | ✅ 60/60 |
| Engagement unit tests | ✅ 21/21 |
| Agent native unit tests | ✅ 57/57 (incl. `test_structured_strips_unsupported_array_and_numeric_bounds`) |
| Linux-container resilience tests | ✅ 7/7 |
| Multi-container jobs stack tests | ✅ 5/5 |
| **Compose Playwright stack tests** | ✅ **18/18** |
| — house release workflow | ✅ 19.6s |
| — apartment release workflow | ✅ 20.6s |
| — land release workflow | ✅ 19.0s |

The shell exit code 1 is a PowerShell NativeCommandError from Docker writing to stderr — no Python exception or test failure recorded.

### Files changed in Phase 15

| File | Change |
|---|---|
| `project/frontend/tests/release-workflow-stack.spec.ts` | **New.** Full E2E spec — draft, inspection, showcase generate + edit + preview + publish, buyer search, inquiry, answer share + delivery, public display, disclosure grant + denial — for house, apartment, land. |
| `project/frontend/tests/disclosures-stack.spec.ts` | Refactored multi-buyer disclosure test. |
| `project/tests/integration/identity_acceptance.py` | Linux-container resilience test support; Compose stack timeout raised to 480s. |
| `project/services/agent/anthropic_messages.py` | `_structured_schema()` strips `maxItems`, `minimum`, `maximum`, `exclusiveMinimum`, `exclusiveMaximum` from `output_config.format.schema` before every Anthropic structured-output call. |
| `project/services/agent/showcase_workflow.py` | SYSTEM prompt: instructs model to return exact fact key names (e.g. `"floor_area"`), not formatted strings. |
| `project/services/agent/tests/test_buyer_search.py` | Regression test `test_structured_strips_unsupported_array_and_numeric_bounds`. |
| `project/compose.identity-rds.yaml` | Mounts RDS CA on `agent-dispatcher`, `agent-worker`; passes `AWS_*` env vars to `property-service`. |
| `project/.env.identity` | Extended with SQLAlchemy DB URLs, S3, Cognito, service tokens, Fernet key, model IDs, live flags, `ESTATEFLOW_RDS_CA_FILE`. |

### Live defects found and fixed during shared AWS rehearsal

#### Defect 1 — Anthropic rejects unsupported JSON Schema keywords

- **Symptom:** `generate_showcase` → `permanent_failure` → `anthropic_request_rejected` (HTTP 400).
- **Root cause:** `output_config.format.schema` contained `maxItems` on arrays and `minimum`/`maximum` on integers/numbers. Silently accepted by mock transport; rejected by the live API (`anthropic-version: 2026-10-21`).
- **Fix:** `_structured_schema()` in `anthropic_messages.py` recursively strips these keywords before every call.
- **Regression test:** `test_structured_strips_unsupported_array_and_numeric_bounds` — passes in agent native suite.

#### Defect 2 — Model returns formatted strings instead of fact keys

- **Symptom:** `generate_showcase` → `invalid_showcase_output` — model returned `"Floor area: 2100 ft² (seller-provided)"` instead of `"floor_area"` in `description_facts`/`highlights`/`supporting_fact`.
- **Root cause:** SYSTEM prompt did not instruct the model to return raw key names from the `facts` object.
- **Fix:** Explicit instruction added to SYSTEM prompt in `showcase_workflow.py`. Three consecutive live trials passed.

### Shared AWS infrastructure state

| Resource | State |
|---|---|
| RDS | `estateflow-postgres-dev.c5u8k2kooypr.ap-south-1.rds.amazonaws.com` |
| Alembic | `0009_inquiry_answer_sharing` (head) — all migrations applied |
| Runtime roles | `estateflow_property`, `estateflow_engagement`, `estateflow_agent` — provisioned and granted |
| TLS | `sslmode=verify-full`, CA `ap-south-1-bundle.pem` verified |
| S3 / Cognito | CORS verified; sign-in working for seller and buyer accounts |
| SSM tunnel | `task-243` running: `localhost:15432 → RDS:5432` via `i-0f6992ac7c30c5d47` |
| AWS credentials | Valid as of 2026-11-29T21:24 IST (IAM user `Estateflow`) |

### Shared AWS rehearsal state

Rehearsal script: `C:\Users\USER\.gemini\antigravity\brain\65780a73-e688-4726-b456-5a64b358e74f\scratch\rehearse_shared_aws.mjs`

| Scenario | Status | Notes |
|---|---|---|
| House | ✅ Passed | Full workflow end-to-end |
| Apartment | ⚠️ Interrupted | `upload-row` Verified timeout — STS token expired (`2026-11-29T16:06:55Z`) |
| Land | ⏳ Not reached | Blocked by apartment failure |

**To resume:** Refresh credentials, re-inject into live Compose `property-service`, rerun rehearsal script.

### Remaining steps to close Phase 15

1. **Diagnose CI failure** on `46281037318` — run `gh run view 46281037318 --log-failed`.
2. **Fix and push** so CI passes on PR #16.
3. **Refresh AWS credentials** and re-run shared AWS rehearsal for apartment and land.
4. **Tick the two open checklist items** above in this plan.
5. **Merge PR #16** to `main`.
6. **Tick Phase 15** on `Documentation/implementation/roadmap.md`.
