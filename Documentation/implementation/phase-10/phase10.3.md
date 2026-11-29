# Phase 10.3 · Workspace and specialist handoffs

[Phase 10](phase10.md) · [Seller preparation and handoffs](../../mvp/containers/agent-api/seller-agent.md#listing-preparation-and-specialist-handoffs) · [Interactive execution](../../mvp/containers/agent-api/agent-api.md#interactive-execution) · [Seller workspace](../../mvp/containers/frontend/frontend.md)

## Work

- [ ] Frontend owns seller conversation, proposal review and navigation back to the existing editor.
- [ ] Start from the create/open seller draft flow. Show follow-ups and confirmed results, restore conversation and pending review after refresh, and preserve manual editing.
- [ ] Submit inspection for the saved revision and render its optional photo and field checklist. Label older findings by revision. Route generation and retries through Phase 9 and open the editable showcase for separate review and explicit publication.
- [ ] Recover pending job status after refresh. Let a seller retry a failed specialist job from the saved draft or continue with available work.

## Acceptance

Add seller browser scenarios to the existing Compose acceptance path with mocked model calls. Exercise a house with a dark entrance, an apartment with an unknown field and a plot with approximate area. Ignore a suggestion, review a generated showcase, and verify publication eligibility follows the existing Property rules. Refresh during proposal review and job execution and resume without duplicate work.
