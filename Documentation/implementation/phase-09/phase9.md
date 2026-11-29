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

Local verification passed during implementation. The disposable PostgreSQL tests covered evidence access, atomic saves and stale results. The Compose job tests covered recovery after Property committed and the worker lost the response. The browser tests confirmed that the buyer saw the seller-edited showcase only after explicit publication and that a late job preserved a newer edit. [Property checks](phase9.1.md#verification) · [Job checks](phase9.2.md#verification) · [Browser checks](phase9.3.md#verification)

GitHub Actions ran `python project/tests/integration/identity_acceptance.py` successfully on `main` at `28196a9` on 2026-11-29. The run passed all five Compose job tests, including showcase delivery recovery, and all 14 browser tests on the disposable stack. Phase acceptance used the deterministic model provider. [EstateFlow CI run 46267751009](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46267751009)

Shared RDS migration and runtime grant verification are tracked in the [Phase 10 shared database follow-up](../phase-10/phase10.md#shared-database-follow-up-on-main).
