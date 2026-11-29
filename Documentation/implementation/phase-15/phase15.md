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
- [x] Run the full acceptance suite from a clean checkout and record the Git revision, local result, and matching CI run.
- [x] Rehearse the seller and buyer workflow against shared AWS for all three property types. Confirm the shared database is at the required migration revision and exercise the runtime roles. Record results using fictional listing data and omit private values from the evidence.

## Acceptance

1. From the repository root, run `python project/tests/integration/identity_acceptance.py` with Docker Compose, Python and frontend dependencies, and Playwright Chromium installed as configured in [EstateFlow CI](../../../.github/workflows/ci.yml). Verify that migrations, runtime grants, fixtures, and the full stack checks pass locally and in CI.
2. For each property type, verify that a seller can save a draft, review inspection suggestions, edit a generated showcase, and explicitly publish it. A signed-in buyer can find that listing, open it, and ask about a missing public fact. Verify that the approved seller answer reaches the original chat and that the public page reflects the change only after publication. Cover grouping, delivery to both requesting buyers, later retrieval by another buyer, and rollback after a failed delivery write in CI.
3. Verify that a seller can grant a selected private detail and the buyer can open the protected result. In CI, also verify that another buyer is denied, edits remain visible to the granted buyer, and a replacement detail requires a new grant.
4. Follow the shared AWS runbook and repeat the core workflow with the existing Cognito seller and buyer accounts. Record publication and search, inquiry resolution, and protected disclosure for each property type. Mark Phase 15 complete after the local, CI, and shared AWS checks pass.

## Decision log

- Keep the release plan open while Phases 9 and 13 are outstanding. Phase 15 owns verification across services. Phase 16 owns workflow evaluation and [Phase 17](../phase-17/phase17.md) owns hosted deployment and job cutover.

---

## Acceptance evidence — 2026-11-29

### Overall position

Local acceptance and CI passed on merge commit `e93b1ef`. The shared AWS rehearsal passed for house, apartment, and land after the live Anthropic fixes and AWS credential refresh.

### Git state

| Item | Value |
|---|---|
| Branch | `codex/phase-15-release-checks` |
| Tested merge commit | `e93b1ef` — PR #16 merged into `main` |
| Latest implementation commit | `0f1b864` — strip unsupported JSON Schema bounds and clarify the showcase prompt |
| PR | [#16](https://github.com/BigBug-Mora/BigBug-university/pull/16) — merged into `main` |
| CI `46277694654` | ✅ PASSED (8m13s) on `c01eeed` |
| CI `46281037318` | ❌ FAILED (4m10s) on `0f1b864` |
| [CI `46283073670`](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46283073670) | ✅ PASSED (8m10s) on `ec2481f` |
| [CI `46283331809`](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46283331809) | ✅ PASSED on `main` at `e93b1ef` |

### Local acceptance — commit `e93b1ef` — ✅ ALL PASSED

Ran `python project/tests/integration/identity_acceptance.py` from a clean Windows checkout after installing the locked frontend dependencies and verifying the Python requirements. The command exited with status `0`.

| Gate | Result |
|---|---|
| ESLint | ✅ |
| Next.js build + TypeScript | ✅ |
| 14 standalone Playwright (sign-in / search) | ✅ 14/14 |
| PostgreSQL migrations, runtime grants, and database fixtures | ✅ `0009_inquiry_answer_sharing` (head) |
| Property unit tests | ✅ 60/60 |
| Engagement unit tests | ✅ 21/21 |
| Agent native unit tests | ✅ 57/57 (incl. `test_structured_strips_unsupported_array_and_numeric_bounds`) |
| Linux-container resilience tests | ✅ 7/7 |
| Property Chat with broker and workers stopped | ✅ 1/1 |
| Multi-container jobs stack tests | ✅ 5/5 |
| **Compose Playwright stack tests** | ✅ **18/18** |
| — house release workflow | ✅ 19.7s |
| — apartment release workflow | ✅ 19.0s |
| — land release workflow | ✅ 19.5s |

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
| SSM tunnel | Opened for the rehearsal on local port `15432` |
| AWS credentials | Exported a fresh temporary session from `estateflow-dev` into the Compose Property service for the rerun |

### Shared AWS rehearsal state

Rehearsal script: `C:\Users\USER\.gemini\antigravity\brain\65780a73-e688-4726-b456-5a64b358e74f\scratch\rehearse_shared_aws.mjs`

| Scenario | Status | Notes |
|---|---|---|
| House | ✅ Passed | Full workflow end-to-end |
| Apartment | ✅ Passed on rerun | S3 upload verified, listing published and found in search, inquiry answer delivered, and granted exact location opened by the buyer |
| Land | ✅ Passed on rerun | S3 upload verified, listing published and found in search, inquiry answer delivered, and granted phone detail opened by the buyer |

The apartment upload initially timed out after the temporary AWS session expired. On 2026-11-29, the rerun started the live Compose stack with a fresh session, confirmed the shared RDS migration revision, and ran the apartment and land scenarios with the existing Cognito accounts. The browser runner exited with status `0`.
