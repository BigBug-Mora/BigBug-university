# Phase 9.3 · Seller editor and publication

[Phase 9](phase9.md) · [Creator inputs and validation](../../mvp/containers/agent-worker/property-showcase-creator-agent.md) · [Photo and publication contracts](../../mvp/database/contracts.md#showcase-photos) · [Phase 8 handoff](../phase-08/phase8.md#ownership-and-handoff)

## Work

- [x] Frontend owns generation, status recovery and review in the existing seller workspace.
- [x] Wire Save and generate showcase to save edits first and submit the returned revision. Retry failed submission against the saved revision with a stable action ID. Offer regeneration after edits. Recover owner-scoped job status after refresh and show pending, running, ready, failed or superseded outcomes.
- [x] Open the existing showcase and gallery editors for the resulting draft. Preserve seller edits and reuse preview and explicit publication for the matching pair.

## Acceptance

Extend project/frontend/tests/showcase-stack.spec.ts. Start with a published listing, change a fact, generate, refresh, edit the generated text, preview and publish. Read the signed-in buyer page before and after publication. Delay a second job while editing the showcase and verify the seller's edit survives.

## Implementation decisions

- The frontend calls Agent through its server runtime using `ESTATEFLOW_AGENT_BASE_URL` and the existing frontend-to-Agent credential. Agent returns the latest generation status for the signed-in owner, listing and execution scope. The frontend polls while a job is active and uses the same read after a refresh.
- A retry after an unconfirmed submission reuses the saved revision and request action ID held in the seller's browser session. Regeneration can also start from the currently saved revision in the editor.
- Generation status updates leave the open showcase form intact. The seller opens the generated copy in the existing editor to review it. Manual showcase saves retain their original parent ID so concurrent changes are handled by Property's existing conflict check.

## Verification

- `npm run test:e2e -- showcase-stack.spec.ts` passed both browser tests on the disposable Compose identity stack with the deterministic provider. The generation test retried an interrupted submission with the same saved revision and action ID, recovered status after refresh, kept in-progress copy intact while polling, and opened the generated copy for review.
- The signed-in buyer saw the original publication before explicit Publish and the seller-edited copy afterward. A second, delayed generation became superseded after the seller saved a manual showcase edit.
- Frontend lint, type checking and the production Docker build passed.
- `python -m unittest project.tests.integration.jobs_acceptance -v` passed all four Compose jobs tests, including generation status isolation by owner and execution scope. The disposable stack was removed after verification.
