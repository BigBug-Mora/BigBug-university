# Phase 10.2 · Fact proposals and confirmation

[Phase 10](phase10.md) · [Seller preparation and handoffs](../../mvp/containers/agent-api/seller-agent.md#listing-preparation-and-specialist-handoffs) · [Interactive execution](../../mvp/containers/agent-api/agent-api.md#interactive-execution) · [Seller workspace](../../mvp/containers/frontend/frontend.md)

## Work

- [x] Agent API owns a bounded LangGraph seller workflow. Property owns typed draft validation and saving confirmed changes.
- [x] Load permitted draft fields through Property. Ask type-specific follow-ups, preserve source, uncertainty, units, zero, false and unknown. Clarify ambiguous or conflicting descriptions. Validate structured model output against applicable draft fields.
- [x] Persist the exact reviewable proposal with its source turn, listing and base revision. Return the proposed changes and qualifiers for the Phase 10.3 review UI. Bind explicit confirmation to that proposal and use the existing draft save semantics and a stable operation ID. Reconcile retries after a successful save. Report a stale result so the seller can reload and review the latest draft.

## API handoff for Phase 10.3

Turn responses and saved agent messages can contain `proposal` and `follow_up`. A proposal carries its ID, listing, source turn, base revision, exact typed changes and review status. Render each change's value, unit, seller source and approximation flag. Use **Confirm** and **Reject** actions that send only the choice for the saved proposal. Keep ordinary chat turns separate from those actions.

| Request relative to the conversation | Result |
| --- | --- |
| `GET /proposals/{proposal_id}` | Reloads the exact proposed changes and current review state. |
| `POST /proposals/{proposal_id}/decision` with `{"decision":"confirm"}` | Returns `confirmed` and the applied revision. Call again with the same proposal after a lost response or temporary failure. |
| `POST /proposals/{proposal_id}/decision` with `{"decision":"reject"}` | Records `rejected` without saving a draft. |

If an unsaved proposal's draft changed, confirmation returns `409` with the proposal's `stale` status. Reload the latest draft and ask the seller to describe the changes again. If the earlier confirmation saved before a disconnect, replay returns that originally applied revision even after a later manual edit.

## Decisions

- Agent extracts English-language typed candidates locally. The workflow supports room and parking counts, floor numbers, measurements, utilities, access, and explicit LKR prices. Town and district entry remains in the existing editor, where the seller can supply general location without sending unrestricted address text to a provider. Ambiguous measurements and changes that conflict with current facts trigger a follow-up.
- LangGraph applies the evidence rules and can ask the configured Anthropic provider to select candidate indices. Provider input contains only property type and typed candidates. Local execution selects the candidates deterministically. Turn execution has a 12-second deadline within the 30-second claim lease. Set `ESTATEFLOW_SELLER_LIVE_ENABLED=1`, `ANTHROPIC_API_KEY` and optionally `ESTATEFLOW_SELLER_MODEL_ID` on Agent API for live selection.
- Migration `0005` records follow-ups and creates the Engagement proposal table. Engagement commits the reply and proposal together. Property records the applied proposal ID on the immutable revision under the listing lock, using the normal draft writer to preserve untouched facts and photos. Reconciliation checks the proposal ID before the current draft pointer.

## Acceptance

Run `python project/tests/integration/identity_acceptance.py` with disposable PostgreSQL and the Compose identity fixture. Use deterministic house, apartment and land turns and a fake provider at the selection boundary. Verify approximation and seller attribution, road clarification, reject and validation without writes, concurrent and stale confirmation, and replay after Property saves but its reply is lost.

### Verification

- On 2026-11-29, the worktree based on `dcd635e` passed the PostgreSQL 17 migration and grant checks through head `0005`. All 55 Property, 9 Engagement and 49 Agent tests passed. The focused seller suite passed again with the final parser cases, and the final cross-field validation check passed.
- All five live HTTP tests passed, including creating, reloading, confirming and replaying a seller proposal through the packaged services. The acceptance harness used the Linux Agent image for the seven POSIX worker checks on Windows.
- Frontend lint, production build and type checks passed. Playwright passed 14 standalone and 9 Compose browser tests. The disposable stack was removed after verification.
- GitHub Actions, a live Anthropic request, and the shared RDS rollout remain unverified locally. Acceptance uses fictional data and a fixture provider. Phase 10.3 owns the seller review UI.
