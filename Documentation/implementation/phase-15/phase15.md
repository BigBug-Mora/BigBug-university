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
