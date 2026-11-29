# Phase 9.1 · Revision evidence and result delivery

[Phase 9](phase9.md) · [Creator inputs and validation](../../mvp/containers/agent-worker/property-showcase-creator-agent.md) · [Photo and publication contracts](../../mvp/database/contracts.md#showcase-photos) · [Phase 8 handoff](../phase-08/phase8.md#ownership-and-handoff)

## Work

- [ ] Property owns the publishable evidence projection and the atomic operation that saves a generated showcase.
- [ ] Extend the authorized revision lookup used by Agent submission to capture the expected current showcase ID (including null). Persist it with the job and source revision. Scope internal worker reads and writes to the claimed owner, listing and revision. Keep the existing inspection credential read-only.
- [ ] Project page-approved facts with units, source and approximation, verified attached photo IDs and bounded media reads. Supply prior showcase content only where still supported by current evidence. Exclude private details, chat-only facts and free-form draft notes.
- [ ] Reuse Property's showcase validation and persistence. Under the listing lock first replay an existing source_job_id, then compare both draft and showcase pointers. On mismatch return superseded. Otherwise save the showcase, gallery, story and draft pointer atomically.

## Acceptance

Extend project/services/property/tests/test_showcase.py against disposable PostgreSQL. Exercise another owner, an unapproved fact, duplicate delivery after a subsequent edit, an old revision and a same-revision showcase edit. Verify one saved result per job, no partial gallery and the original published pair throughout.
