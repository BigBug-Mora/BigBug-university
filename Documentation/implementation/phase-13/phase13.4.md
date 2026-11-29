# Phase 13.4 · Frontend integration and stack acceptance

[Phase 13](phase13.md) · [Frontend data and service calls](../../mvp/containers/frontend/frontend.md#data-and-service-calls) · [MVP acceptance examples](../../mvp/agent-details/agent-details.md#8-acceptance-examples) · [CI design](../../mvp/ci/cd/ci.md#github-actions-workflow)

## Progress

- [ ] Replace the Phase 13 placeholder in `project/frontend/src/components/chat/property-chat.tsx` with confirmation of the saved offer. Bind the action to its message and conversation, keep the same action identity on retry, and reload the authoritative state after submission. Show waiting, answered, declined, and already-available outcomes. Preserve prior answers across refresh and Back to Search navigation. Keep the Phase 14 phone and location controls on their existing request path.
- [ ] Add ordinary inquiry groups to `/seller/workspace` and listing detail in `/seller/workspace/[listingId]`. Reuse a review card and server action for the inbox and listing-scoped Seller Chat under `assist/`. Display the exact wording and explain that **Share answer** makes the fact available to all buyers in that listing’s Property Chat. Show clarification, pending, decline, stale review and retry states. After sharing an applied change, offer the existing showcase regeneration and separate publication actions. Keep Auth.js sessions and backend credentials in the Next.js server layer.
- [ ] Add a Playwright stack scenario under `project/frontend/tests/` with deterministic responses at the existing model adapter. Extend `oidc-fixture.mjs` and `stack-identity.ts` to supply three distinct buyer subjects and use isolated browser contexts. Add a same-fact concurrency and rollback check at the service boundary, with browser coverage focused on the signed-in user journeys. Verify the current stack Playwright configuration discovers the scenario and the existing CI harness runs it.

## Acceptance check

Run `python project/tests/integration/identity_acceptance.py` with Docker, the project Python and frontend dependencies, and Playwright Chromium. Use fictional fixtures and the existing PostgreSQL 17 runtime roles.

1. Publish a listing without an approved access-road width. Buyers A and B ask differently worded width questions. Verify the first offer is visible without an inbox item, then confirm both and verify a single pending group. Confirm a distinct truck-turning inquiry and verify it has its own group.
2. Review “about 15 feet” in Seller Chat or the inbox. Refresh and verify the wording survives and both buyers still see pending. Share and retry the action. Refresh both original chats and verify the same approved wording and one delivery per inquiry. Sign in as buyer C and ask for the current width without having submitted an inquiry.
3. Verify the public listing still omits the width. Approve the width for public display, prepare the matching showcase, and explicitly publish. Verify the public page changes at publication. Verify the earlier chat deliveries retain their original wording after a later correction or publish.
4. Decline the distinct inquiry, verify a status-only delivery and confirm a later equivalent offer can reopen the question. Run the existing private disclosure, buyer chat, seller assistant, and publication regressions, plus the 13.3 rollback check, through the same harness.

## Verification evidence

- [ ] Record the tested revision, harness results, and CI run. Link the evidence from the main phase plan.
