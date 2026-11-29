# Phase 9.1 · Revision evidence and result delivery

[Phase 9](phase9.md) · [Creator inputs and validation](../../mvp/containers/agent-worker/property-showcase-creator-agent.md) · [Photo and publication contracts](../../mvp/database/contracts.md#showcase-photos) · [Phase 8 handoff](../phase-08/phase8.md#ownership-and-handoff)

## Work

- [x] Property owns the publishable evidence projection and the atomic operation that saves a generated showcase.
- [x] Extend the authorized revision lookup used by Agent submission to capture the expected current showcase ID (including null). Persist it with the job and source revision. Scope internal worker reads and writes to the claimed owner, listing and revision. Keep the existing inspection credential read-only.
- [x] Project page-approved facts with units, source and approximation, verified attached photo IDs and bounded media reads. Supply prior showcase content only where still supported by current evidence. Exclude private details, chat-only facts and free-form draft notes.
- [x] Reuse Property's showcase validation and persistence. Under the listing lock first replay an existing source_job_id, then compare both draft and showcase pointers. On mismatch return superseded. Otherwise save the showcase, gallery, story and draft pointer atomically.

## Acceptance

Extend project/services/property/tests/test_showcase.py against disposable PostgreSQL. Exercise another owner, an unapproved fact, duplicate delivery after a subsequent edit, an old revision and a same-revision showcase edit. Verify one saved result per job, no partial gallery and the original published pair throughout.

## Implementation decisions

- Agent requests the expected showcase pointer during its existing seller-authorized revision lookup and stores it in the job on first acceptance. A retry retains the original pointer, including null. The worker takes the owner, listing, revision and expected pointer from the persisted claim.
- Configure `ESTATEFLOW_SHOWCASE_WORKER_TO_PROPERTY_TOKEN` on Property and the worker. Property uses it for the internal `showcase-context` and `showcase-results/{job_id}` routes. Photo reads use the existing internal S3 origin, size checks and transfer timeout.
- Prior showcase context carries gallery order for photos still attached to the source revision. The repository stores showcase prose without per-claim provenance, so the generator will get its textual evidence from current publishable facts and photos.
- Result delivery returns `saved` with the original showcase ID on replay, or `superseded` when either pointer has advanced. Phase 9.2 will wire these outcomes into the executor and job recovery.

## Verification

- Local acceptance passed on the uncommitted changes. Started disposable PostgreSQL 17 with `docker compose -p estateflow-phase91 -f project/compose.test.yaml up -d --wait db`, ran `python -m alembic -c project/alembic.ini upgrade head`, and applied the runtime grants and fixture assertions.
- `python -m unittest discover -s project/services/property/tests` passed all 55 tests using the Property runtime role. The new showcase case verifies owner and caller isolation, public fact approval, rollback on invalid gallery media, replay after an edit, both stale pointers, and the original published pair.
- `python -m unittest project.services.agent.tests.test_acceptance_and_dispatch.AcceptanceTests project.services.agent.tests.test_inspection_evidence` passed all 15 checks. These cover the server-selected pointer, preservation on retry, role limits and bounded worker media reads. The disposable stack was removed after testing.
