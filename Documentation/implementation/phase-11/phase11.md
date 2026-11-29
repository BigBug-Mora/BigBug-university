# Phase 11 · Buyer Agent search

Let a signed-in buyer describe a property in their own words. Apply hard requirements to published listings, rank confirmed preferences, and explain the evidence behind returned matches and unknowns.

[Roadmap](../roadmap.md) · [Buyer Agent search](../../mvp/containers/agent-api/buyer-agent.md#search-mode) · [MVP behavior](../../mvp/agent-details/agent-details.md#6-buyer-agent) · [Phase 5 search](../phase-05/phase5.md)

## Dependencies and progress

Baseline is main at `66ce1c1`. Phase 5 supplies the typed Property search, tri-state access matching, canonical search URL, cards, and Back to Search behavior. Reuse the Phase 2 actor verification and the Agent API and receiver-scoped credentials already in main from Phase 7.

- [ ] [11.1 · Published search and preferences](phase11.1.md). Extend the Property query and return grounded preference outcomes.
- [ ] [11.2 · Buyer Agent interpretation](phase11.2.md). Interpret a bounded query through a replaceable model adapter and execute it through Property.
- [ ] [11.3 · Buyer Search UI and acceptance](phase11.3.md). Wire the signed-in entry point, carry structured criteria through navigation, and verify the stack.

## Decisions and Phase 12 compatibility

- Property remains authoritative for filtering, normalized area and price comparisons, preference outcomes, and published listing IDs. The Agent interprets the query and uses Property results as evidence.
- Keep hard and preferred criteria separate. Unknown required vehicle access remains a candidate that needs confirmation. Confirmed hard matches rank ahead of those candidates. Preferences can change order within each group.
- Put interpreted criteria in the existing relative search path. Keep the buyer's original text out of URLs and logs. Use the existing published listing path and search context, which Phase 12 can carry into its future chat route. Phase 12 still owns listing-scoped evidence and conversations. Neither workflow requires the other or Phase 8.
- Use the configured direct Anthropic model behind an adapter. Exercise acceptance with fictional data and a deterministic interpretation fixture. The interactive search path runs with the background consumers stopped.

## Phase acceptance

Run `python project/tests/integration/identity_acceptance.py`. From the signed-in search page, submit a query with a budget, town, and required vehicle access. Verify returned IDs are actual published listings, known false access is excluded, and unknown access is identified as needing confirmation. Verify preferences change ranking without excluding listings, and Back to Search restores the structured criteria and results. Preserve the existing identity, publication, structured search, photos, and job acceptance checks.
