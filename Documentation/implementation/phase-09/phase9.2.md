# Phase 9.2 · Generation and durable recovery

[Phase 9](phase9.md) · [Creator inputs and validation](../../mvp/containers/agent-worker/property-showcase-creator-agent.md) · [Photo and publication contracts](../../mvp/database/contracts.md#showcase-photos) · [Phase 8 handoff](../phase-08/phase8.md#ownership-and-handoff)

## Work

- [x] Agent owns the generate_showcase executor, validation and recovery through its existing job registry.
- [x] Resolve an optional successful Inspector result against the same owner, listing, revision and supported result version. Proceed without findings when none qualify. Use findings for photo selection and seller-facing gaps.
- [x] Use the shared model adapter with bounded calls and structured output. Check each claim against allowed evidence, including qualifiers. Validate headline, short description, highlights, full ordered gallery, first-photo cover and up to three distinct gallery features with titles and one- or two-sentence descriptions. Support an empty gallery.
- [x] Checkpoint validated output and apply through Property using the stable job ID. Reconcile a committed Property write after a lost response or expired claim before retrying or marking failure. Surface superseded and validation failures to the seller.

## Acceptance

Exercise project/services/agent/executors.py through the Compose jobs path with a deterministic provider. Cover missing width, approximate area, an unrelated inspection, invented claims, foreign media, duplicate features and zero photos. Interrupt after Property commits and verify recovery returns the same showcase ID.

## Implementation decisions

- The Showcase Creator uses LangGraph and the shared Claude adapter. The model selects approved fact keys and attached photo IDs. Application code renders editable copy from those selections so a model response cannot introduce an unsupported statement or drop a measurement qualifier.
- Job acceptance records the newest compatible Inspector result available at submission for the same seller, listing, revision and execution scope. The worker rechecks that association and uses the findings as advice for gallery selection and seller-facing gaps.
- The worker commits a validated result under its lease before sending it to Property. Once checkpointed, ambiguous delivery outcomes can retry beyond the three generation attempts with capped backoff. Every retry sends the immutable payload with the same job ID. On `main`, the retry change is in Alembic revision `0005_showcase_delivery`. Apply migrations through the merged head and the updated Agent runtime grant before deploying these workers. [Shared database follow-up](../phase-10/phase10.md#shared-database-follow-up-on-main)
- Set `ESTATEFLOW_AGENT_EXECUTOR=showcase` to register both specialist workflows. Enable live showcase calls with `ESTATEFLOW_SHOWCASE_LIVE_ENABLED=1` and configure `ANTHROPIC_API_KEY` and the optional `ESTATEFLOW_SHOWCASE_MODEL_ID`. Browser review remains part of Phase 9.3.

## Verification

- `python -m unittest project.tests.integration.jobs_acceptance -v` passed all four Compose job tests on the working tree. The disposable stack ran PostgreSQL 17 through Alembic revision `0003`, the fixture OIDC and S3 services, RabbitMQ, Agent API, dispatcher, worker and Property.
- The showcase case verified unknown road width, approximate area, compatible and unrelated inspections, rejected unsupported claims and photo selections, an empty gallery, and a superseded revision. The worker exited after Property committed. Two subsequent deliveries lost acknowledgement, then the fourth attempt recovered the first showcase ID. One model call produced the checkpoint used by all attempts.
- The provider used a deterministic HTTP transport fixture for acceptance.
- The Property suite passed 55 tests and the Agent suite passed 41 tests. The disposable Compose stack was removed after verification.
