# Phase 10.1 · Listing-scoped seller turns

[Phase 10](phase10.md) · [Seller preparation and handoffs](../../mvp/containers/agent-api/seller-agent.md#listing-preparation-and-specialist-handoffs) · [Interactive execution](../../mvp/containers/agent-api/agent-api.md#interactive-execution) · [Seller workspace](../../mvp/containers/frontend/frontend.md)

## Work

- [ ] Engagement owns seller_listing history. Agent API owns authenticated interactive execution for a verified seller draft.
- [ ] Inspect existing account, conversation, turn and message tables and runtime grants. Agree any shared turn interfaces and migration order with the Phase 12 owner before changing common files. Keep seller-specific routes and fixtures independently testable.
- [ ] Bind every turn to the signed-in account and Property-authorized listing. Persist stable client turn IDs, ordered messages and recoverable completion state. Resolve retries with the same content to the saved reply and reject conflicting reuse. Bound execution and recover interrupted turns.
- [ ] Load only seller-preparation context. Keep phone, precise address and coordinates out of model inputs and traces, including when typed into chat. Direct private-detail entry to the existing protected editor.

## Acceptance

With disposable PostgreSQL and two test identities, submit and reload a seller turn, retry after a lost response, and attempt cross-owner and cross-listing reads. Expect one durable reply and denial outside the authorized scope. Inspect captured mock requests and safe traces for private fixture values.
