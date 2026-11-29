# Phase 10.2 · Fact proposals and confirmation

[Phase 10](phase10.md) · [Seller preparation and handoffs](../../mvp/containers/agent-api/seller-agent.md#listing-preparation-and-specialist-handoffs) · [Interactive execution](../../mvp/containers/agent-api/agent-api.md#interactive-execution) · [Seller workspace](../../mvp/containers/frontend/frontend.md)

## Work

- [ ] Agent API owns a bounded LangGraph seller workflow. Property owns typed draft validation and saving confirmed changes.
- [ ] Load permitted draft fields through Property. Ask type-specific follow-ups, preserve source, uncertainty, units, zero, false and unknown. Clarify ambiguous or conflicting descriptions. Validate structured model output against applicable draft fields.
- [ ] Persist the exact reviewable proposal with its source turn, listing and base revision. Display the proposed changes and qualifiers. Bind explicit confirmation to that proposal and use the existing draft save semantics and a stable operation ID. Reconcile retries after a successful save. On conflict reload and request fresh review.

## Acceptance

Use deterministic house, apartment and land turns. “Roughly 15 feet” retains seller attribution and approximation. Clarify main road versus access road. Check that rejection, malformed output and an unconfirmed turn cause no revision write. Confirm twice, then confirm an older proposal after a manual edit. Expect one intended save and preservation of the newer edit.
