# Phase 11 · Buyer Agent search

Let a signed-in buyer describe a property in their own words. Apply hard requirements to published listings, rank confirmed preferences, and explain the evidence behind returned matches and unknowns.

[Roadmap](../roadmap.md) · [Buyer Agent search](../../mvp/containers/agent-api/buyer-agent.md#search-mode) · [MVP behavior](../../mvp/agent-details/agent-details.md#6-buyer-agent) · [Phase 5 search](../phase-05/phase5.md)

## Dependencies and progress

Baseline is main at `66ce1c1`. Phase 5 supplies the typed Property search, tri-state access matching, canonical search URL, cards, and Back to Search behavior. Reuse the Phase 2 actor verification and the Agent API and receiver-scoped credentials already in main from Phase 7.

- [x] [11.1 · Published search and preferences](phase11.1.md). Extend the Property query and return grounded preference outcomes.
- [x] [11.2 · Buyer Agent interpretation](phase11.2.md). Interpret a bounded query through a replaceable model adapter and execute it through Property.
- [x] [11.3 · Buyer Search UI and acceptance](phase11.3.md). Wire the signed-in entry point, carry structured criteria through navigation, and verify the stack.

## Decisions and Phase 12 compatibility

- Property remains authoritative for filtering, normalized area and price comparisons, preference outcomes, and published listing IDs. The Agent interprets the query and uses Property results as evidence.
- Keep hard and preferred criteria separate. Unknown required vehicle access remains a candidate that needs confirmation. Confirmed hard matches rank ahead of those candidates. Preferences can change order within each group.
- Put interpreted criteria in the existing relative search path. Keep the buyer's original text out of URLs and logs. Use the existing published listing path and search context, which Phase 12 can carry into its future chat route. Phase 12 still owns listing-scoped evidence and conversations. Neither workflow requires the other or Phase 8.
- Use the configured direct Anthropic model behind an adapter. Exercise acceptance with fictional data and a deterministic interpretation fixture. The interactive search path runs with the background consumers stopped.
- After Phase 08 landed on main at `c440c62`, the implementation branch adopted the same bounded Claude Messages client for search and inspection. The two workflows keep their own output contracts, time budgets and entry points. Search still runs independently of the Inspector worker.

## Phase acceptance

Run `python project/tests/integration/identity_acceptance.py`. From the signed-in search page, submit a query with a budget, town, and required vehicle access. Verify returned IDs are actual published listings, known false access is excluded, and unknown access is identified as needing confirmation. Verify preferences change ranking without excluding listings, and Back to Search restores the structured criteria and results. Preserve the existing identity, publication, structured search, photos, and job acceptance checks.

## Completion evidence

Local acceptance passed on 2026-11-29 (Asia/Colombo) with 54 Property, 9 Engagement, 31 Agent, 14 standalone Playwright, and 9 Compose Playwright checks. The durable-job HTTP smoke and frontend lint, build, and typecheck also passed. The running development stack kept its ports. The disposable stack used alternate host mappings, and the Agent prefork tests ran in the Linux Agent image. [Subphase 11.3 evidence](phase11.3.md#verification)

The follow-up run against the combined Phase 08 and 11 branch passed 55 Property, 9 Engagement, 46 Agent, 14 standalone Playwright, 9 Compose Playwright, and 3 job HTTP checks, including both Inspector smoke cases. Frontend lint, build, and typecheck passed again. The Buyer Agent browser test confirmed that the listing link still carries the structured search query Phase 12 needs.

The stack checks use fictional identities and a deterministic interpreter. Live Anthropic inference remains unverified.
