# Phase 12.4 · Buyer chat UI and stack acceptance

[Phase 12](phase12.md) · [Frontend behavior](../../mvp/containers/frontend/frontend.md) · [Phase 5 navigation](../phase-05/phase5.3.md) · [CI design](../../mvp/ci/cd/ci.md)

## Progress

- [x] Link Property Chat from `project/frontend/src/app/buyer/listings/[listingId]/page.tsx` and keep the selected listing visible on a nested chat route. Extend `project/frontend/src/lib/search-navigation.ts` and the sign-in destination checks for the relative chat route and the existing allowlisted `search` context. Preserve links to the listing and Back to Search.
- [x] Load history server-side through Engagement. Open the conversation and submit turns through the server-side Agent client using the current Auth.js session and receiver-scoped service credentials. Keep all credentials out of browser code. Use no-store responses and render loading, empty, forbidden and temporary failure states.
- [x] Keep one stable action ID for a submission until its outcome is known. Retain enough pending action information to resume a retry after a disconnect or refresh, scoped to the signed-in account and conversation. Clear it after reconciliation or sign-out. Prevent duplicate sends, render the saved reply and any offer, and explain availability of the later seller and disclosure flows.
- [x] Wire Agent origin and credentials into the existing Compose/frontend configuration and disposable acceptance stack. Preserve the default health-only and identity behavior. Ensure the interactive API can run without starting RabbitMQ or the job consumers. Keep test provider selection server-side and isolated to disposable configuration.
- [x] Add a Compose Playwright scenario to the existing acceptance runner and record local and CI outcomes. Keep earlier identity, listing, search, photo, and durable-job tests in the gate.

## Acceptance check

Run `python project/tests/integration/identity_acceptance.py`. With Playwright, sign in as a fixture buyer, filter search, open a published listing and enter chat. Ask about parking, refresh, and ask “Is it covered?” Simulate a lost submit response and retry the same action. Confirm exactly one saved buyer message and reply for that action. Ask about a missing ordinary fact and a private detail, refresh, and verify the typed actions remain visible without exposing a protected value or creating a seller request. Verify Back to Search restores filters and results, an expired session can return to the same chat, and a second buyer cannot read the first buyer's history. Exercise the chat route with background processes and RabbitMQ stopped, then restore them for the existing job checks.

## Verification

- `npm run lint`, `npm run build`, `npm run typecheck`, and standalone `npm run test:e2e` (14 tests) passed in `project/frontend`.
- With `rabbitmq`, `agent-dispatcher`, and `agent-worker` stopped, `tests/buyer-chat-stack.spec.ts` passed against the disposable Compose stack.
- With the full disposable Compose stack restored, `jobs_acceptance` passed all 3 checks and `npm run test:e2e` passed all 10 Compose Playwright specs.
- GitHub Actions `EstateFlow CI` passed on commit `7ddfcb3` (PR #13): [CI run 46239411483](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46239411483).
