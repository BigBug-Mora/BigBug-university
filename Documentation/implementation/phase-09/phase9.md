# Phase 9 · Property Showcase Creator Agent

Give a seller an editable showcase generated for one saved revision. Phase 4 supplies the editor, preview and explicit publication, Phase 6 supplies verified galleries, Phase 7 supplies durable jobs, and Phase 8 supplies optional revision-specific findings.

[Roadmap](../roadmap.md) · [Creator inputs and validation](../../mvp/containers/agent-worker/property-showcase-creator-agent.md) · [Photo and publication contracts](../../mvp/database/contracts.md#showcase-photos) · [Phase 8 handoff](../phase-08/phase8.md#ownership-and-handoff)

## Progress and ownership

- [x] [9.1 · Revision evidence and result delivery](phase9.1.md). Property owns the publishable evidence projection and the atomic operation that saves a generated showcase.
- [x] [9.2 · Generation and durable recovery](phase9.2.md). Agent owns the generate_showcase executor, validation and recovery through its existing job registry.
- [x] [9.3 · Seller editor and publication](phase9.3.md). Frontend owns generation, status recovery and review in the existing seller workspace.

## Decision log

- Use the existing generate_showcase job kind and schema fields expected_showcase_id, source_inspection_job_id and unique source_job_id. Verify runtime grants against the actual operations during implementation.
- Phase 9 delivers editor actions independently of conversational onboarding. Phase 10 reuses those actions and job results.

## Phase acceptance

Run `python project/tests/integration/identity_acceptance.py` with the disposable stack and deterministic provider. Exercise seller submission through HTTP, RabbitMQ, worker and Property, then edit and publish in the browser. Verify the buyer sees the seller-edited version only upon publication, and replay or late delivery preserves later work.

Record the tested revision, local command and outcome, and CI result here before closing the roadmap item. Implementation and verification are pending.
