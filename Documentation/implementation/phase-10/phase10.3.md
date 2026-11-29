# Phase 10.3 · Workspace and specialist handoffs

[Phase 10](phase10.md) · [Seller preparation and handoffs](../../mvp/containers/agent-api/seller-agent.md#listing-preparation-and-specialist-handoffs) · [Interactive execution](../../mvp/containers/agent-api/agent-api.md#interactive-execution) · [Seller workspace](../../mvp/containers/frontend/frontend.md)

## Work

- [x] Frontend owns seller conversation, proposal review and navigation back to the existing editor.
- [x] Start from the create/open seller draft flow. Show follow-ups and confirmed results, restore conversation and pending review after refresh, and preserve manual editing.
- [x] Submit inspection for the saved revision and render its optional photo and field checklist. Label older findings by revision. Route generation and retries through Phase 9 and open the editable showcase for separate review and explicit publication.
- [x] Recover pending job status after refresh. Let a seller retry a failed specialist job from the saved draft or continue with available work.

## Acceptance

Run `python project/tests/integration/identity_acceptance.py` with the disposable Compose stack and fixture model responses. The seller browser scenarios exercise a house with a dark entrance, an apartment with an unknown field and a plot with approximate area. Ignore an optional suggestion, review a generated showcase and publish through the existing Property rules. Interrupt the browser responses for a seller turn and an inspection, reload the page, then verify that review and the original job are recoverable. Check a stale proposal after a manual edit and verify that another account cannot open the assistant.

## Decisions

- The manual listing editor links to `/seller/workspace/{listingId}/assist`. The assistant has its own page and uses the same verified seller session. Confirmation creates a saved draft revision and refreshes that page. The editor continues to own manual edits, photo transfer, showcase review and explicit publication.
- Engagement includes the client action ID on each seller message so the browser can reconcile a disputed submission with saved history. The browser keeps the pending action ID and a fingerprint in account- and listing-scoped session storage. It can restore submitted text from authorized history after reload. A message that never reached Engagement can be re-entered and retried with the same action ID.
- Inspector and Showcase Creator share polling and request recovery in the frontend. Agent exposes the latest compatible inspection checklist to the requesting account in its execution scope. The assistant labels results from earlier revisions and can submit another inspection against the current saved draft. The showcase link returns to the Phase 9 generation controls, which reuse compatible inspection results when available.
- Browser acceptance exposed an existing Celery task registration collision when one process created two apps. Each worker now registers the task on its own app, and a regression check verifies that the two tasks retain their respective settings.

## Verification

- On 2026-11-29, the worktree based on `3afdfc2` passed disposable PostgreSQL 17 migration and role checks through head `0005`, 55 Property tests, 9 Engagement tests and 50 Agent tests. The seven POSIX worker tests ran in the Linux Agent image on Windows.
- All five Compose HTTP checks passed, including scoped inspection status and report recovery. Frontend lint, type checking, the production build and 14 standalone Playwright checks passed.
- The 11 Compose browser scenarios passed across the acceptance run and the focused rerun with the corrected selector. The two Seller Assistant cases cover all three property types, an unknown apartment floor, approximate land area, stale review, a second account, lost-response recovery and explicit publication after optional advice.
- GitHub Actions and live provider and shared RDS verification remain pending. The disposable acceptance stack uses fixture identities and model responses.
