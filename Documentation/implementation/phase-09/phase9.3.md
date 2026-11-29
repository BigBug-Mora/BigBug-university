# Phase 9.3 · Seller editor and publication

[Phase 9](phase9.md) · [Creator inputs and validation](../../mvp/containers/agent-worker/property-showcase-creator-agent.md) · [Photo and publication contracts](../../mvp/database/contracts.md#showcase-photos) · [Phase 8 handoff](../phase-08/phase8.md#ownership-and-handoff)

## Work

- [ ] Frontend owns generation, status recovery and review in the existing seller workspace.
- [ ] Wire Save and generate showcase to save edits first and submit the returned revision. Retry failed submission against the saved revision with a stable action ID. Offer regeneration after edits. Recover owner-scoped job status after refresh and show pending, running, ready, failed or superseded outcomes.
- [ ] Open the existing showcase and gallery editors for the resulting draft. Preserve seller edits and reuse preview and explicit publication for the matching pair.

## Acceptance

Extend project/frontend/tests/showcase-stack.spec.ts. Start with a published listing, change a fact, generate, refresh, edit the generated text, preview and publish. Read the signed-in buyer page before and after publication. Delay a second job while editing the showcase and verify the seller's edit survives.
