# Phase 12.1 · Buyer-visible listing evidence

[Phase 12](phase12.md) · [Buyer-visible values](../../mvp/database/contracts.md#which-value-a-buyer-sees) · [Standard and flexible facts](../../mvp/database/contracts.md#standard-fields-and-flexible-facts) · [Phase 4 publication](../phase-04/phase4.md)

## Progress

- [x] Add a Property-owned internal read for one published listing, using the existing Agent-to-Property caller credential and verified buyer bearer. Check the current publication before returning facts. Keep this buyer path separate from the owner-only saved-revision authorization introduced in Phase 07.
- [x] Return a consistent snapshot of allowlisted dedicated facts and approved versioned facts with stable keys, typed values, units, evidence state, source, and qualifiers where applicable. Use the shared revision pointer for mapped dedicated fields and the live published field as fallback. Resolve versioned facts via the buyer-visible pointer for the same listing and key. Reuse the dedicated mappings and evidence normalization in `project/services/property/publication_facts.py`.
- [x] Keep unknown or disputed evidence explicit. Preserve known zero, false, and precision qualifiers. Project public district and town. Exclude raw revision rows, private details, drafts, showcase text, and media links from model evidence. Return a bounded typed response and define a safe dependency error if complete evidence cannot be delivered.
- [x] Cover the route with scoped PostgreSQL integration tests using the existing Property runtime role. Verify that publication updates still follow the normal published page and search contracts.

## Acceptance check

Run the Property suite through `python project/tests/integration/identity_acceptance.py`. Use two published listings, an unpublished draft, a public road-width value, a later private edit, and a disposable fixture with an independently approved chat pointer. The evidence read follows only the selected listing and current approved pointer, the public page still shows its published value, and access fails for a draft or invalid credentials. Include a dedicated-field override and fallback, a known zero and false, an unknown or disputed value, and an approximate measurement. Verify fixture private values are absent from the response.

## Verification

- Added `project/shared/chat_evidence.py`, `project/services/property/buyer_evidence.py` (`GET /internal/listings/{listing_id}/buyer-evidence`), and `project/services/property/tests/test_buyer_evidence.py`.
- `python -W error::ResourceWarning -m unittest discover -s project/services/property/tests -v` passed all 57 tests against PostgreSQL 17 using the `estateflow_property` runtime role.
