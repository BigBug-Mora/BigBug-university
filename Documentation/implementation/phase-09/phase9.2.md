# Phase 9.2 · Generation and durable recovery

[Phase 9](phase9.md) · [Creator inputs and validation](../../mvp/containers/agent-worker/property-showcase-creator-agent.md) · [Photo and publication contracts](../../mvp/database/contracts.md#showcase-photos) · [Phase 8 handoff](../phase-08/phase8.md#ownership-and-handoff)

## Work

- [ ] Agent owns the generate_showcase executor, validation and recovery through its existing job registry.
- [ ] Resolve an optional successful Inspector result against the same owner, listing, revision and supported result version. Proceed without findings when none qualify. Use findings for photo selection and seller-facing gaps.
- [ ] Use the shared model adapter with bounded calls and structured output. Check each claim against allowed evidence, including qualifiers. Validate headline, short description, highlights, full ordered gallery, first-photo cover and up to three distinct gallery features with titles and one- or two-sentence descriptions. Support an empty gallery.
- [ ] Checkpoint validated output and apply through Property using the stable job ID. Reconcile a committed Property write after a lost response or expired claim before retrying or marking failure. Surface superseded and validation failures to the seller.

## Acceptance

Exercise project/services/agent/executors.py through the Compose jobs path with a deterministic provider. Cover missing width, approximate area, an unrelated inspection, invented claims, foreign media, duplicate features and zero photos. Interrupt after Property commits and verify recovery returns the same showcase ID.
