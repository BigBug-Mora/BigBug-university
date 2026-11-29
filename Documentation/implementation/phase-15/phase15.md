# Phase 15 · End-to-end release checks

Verify the full seller-to-buyer workflow for houses, apartments, and land on a clean local stack with deterministic model responses. Run the cross-service checks in CI and rehearse the workflow against shared AWS with separate seller and buyer sign-ins.

[Roadmap](../roadmap.md) · [Repository layout](../repository-layout.md) · [CI design](../../mvp/ci/cd/ci.md#github-actions-workflow) · [MVP acceptance examples](../../mvp/agent-details/agent-details.md#8-acceptance-examples) · [Shared AWS runbook](../../../infra/runbooks/shared-aws-development.md)

## Dependencies

- Phases 1–14 provide the identity, listing, job, agent, and engagement workflows. [Phase 9](../phase-09/phase9.md) is still open in the roadmap. Confirm its showcase generation, seller edits, explicit publication, and stale-result checks before signing off on the publication workflow.
- [Phase 13](../roadmap.md#phases) is still open and has no phase plan. Its inquiry grouping, answer delivery, and rollback behavior are required for release acceptance. Confirm the entry points when Phase 13 lands. [Ordinary answer contracts](../../mvp/database/contracts.md#ordinary-seller-questions-and-answers)
- [Phase 14](../phase-14/phase14.md) records passing disclosure checks. Reuse its browser coverage for the grant and protected result. [Private disclosure contracts](../../mvp/database/contracts.md#private-disclosures)

## Progress

- [ ] Map the three fictional property scenarios to the existing Compose acceptance runner and Playwright specs. Identify missing coverage for the full workflow and assign any product defects to the owning service.
- [ ] Add missing cross-service coverage to the existing CI workflow. Use the disposable PostgreSQL 17 database, test identities, RabbitMQ, and deterministic model fixtures. Use additional fixture buyers for equivalent inquiries, later access to a shared answer, and access checks on protected disclosures.
- [ ] Run the full acceptance suite from a clean checkout and record the Git revision, local result, and matching CI run.
- [ ] Rehearse the seller and buyer workflow against shared AWS for all three property types. Confirm the shared database is at the required migration revision and runtime grants are in place before running the rehearsal. Record results using fictional listing data and omit private values from the evidence.

## Acceptance

1. From the repository root, run `python project/tests/integration/identity_acceptance.py` with Docker Compose, Python and frontend dependencies, and Playwright Chromium installed as configured in [EstateFlow CI](../../../.github/workflows/ci.yml). Verify that migrations, runtime grants, fixtures, and the full stack checks pass locally and in CI.
2. For each property type, verify that a seller can save a draft, review inspection suggestions, edit a generated showcase, and explicitly publish it. A signed-in buyer can find that listing, open it, and ask about a missing public fact. Verify that the approved seller answer reaches the original chat and that the public page reflects the change only after publication. Cover grouping, delivery to both requesting buyers, later retrieval by another buyer, and rollback after a failed delivery write in CI.
3. Verify that a seller can grant a selected private detail and the buyer can open the protected result. In CI, also verify that another buyer is denied, edits remain visible to the granted buyer, and a replacement detail requires a new grant.
4. Follow the shared AWS runbook and repeat the core workflow with the existing Cognito seller and buyer accounts. Record publication and search, inquiry resolution, and protected disclosure for each property type. Mark Phase 15 complete after the local, CI, and shared AWS checks pass.

## Decision log

- Keep the release plan open while Phases 9 and 13 are outstanding. Phase 15 owns verification across services. Phase 16 owns workflow evaluation and [Phase 17](../phase-17/phase17.md) owns hosted deployment and job cutover.
