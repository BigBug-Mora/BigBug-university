# Phase 13.2 · Seller inbox and answer proposals

[Phase 13](phase13.md) · [Seller Agent inbox](../../mvp/containers/agent-api/seller-agent.md#seller-inbox) · [Phase 10 proposal review](../phase-10/phase10.2.md) · [Answer proposal contract](../../mvp/database/contracts.md#ordinary-seller-questions-and-answers)

## Progress

- [ ] Add an Engagement inbox read for the verified seller’s owned listings, with a listing-scoped view for the seller workspace and Seller Chat. Verify ownership through Property and recheck listing and group IDs for each detail or mutation. Return one pending item per listing and canonical key with the fact label, question context and request count. Keep buyer conversation identifiers and private detail values out of the seller-facing response.
- [ ] Extend the listing-scoped Seller Agent in `project/services/agent/seller_chat.py` and the seller workflow to take an explicit group context. A seller can answer from that group in the inbox or from Seller Chat and can propose a correction to an ordinary fact from Seller Chat without a pending group. Keep the existing onboarding proposal and specialist paths available. Validate the answer against the group’s fact or the explicitly scoped correction, and preserve qualifiers, units, attribution and uncertainty. Ask for clarification when needed, including which road the seller means or how many covered spaces a bare “yes” refers to. Route phone and exact location through Phase 14.
- [ ] Persist exact reviewable wording in `engagement.answer_proposals` with its author, fact, optional group, reviewed draft revision, and source/card message references when entered in Seller Chat. Use an immutable versioned proposal or the dedicated JSON scalar. Add forward storage for reviewed dedicated evidence and a scoped idempotency key as needed. Bind proposal and source messages to the same seller/listing conversation. Replaying proposal creation returns the saved proposal. Editing creates a replacement proposal with a fresh review context and action identity.
- [ ] Use Property’s typed validation for the dedicated setter and versioned fact values. Stage a versioned value under the listing lock so its version allocation follows the same rules as existing draft writes. Keep proposal staging private. The review payload shows the exact wording, fact, evidence and visibility affected by a later share. Confirm and decline are explicit seller actions handled in [13.3](phase13.3.md).

## Acceptance check

On the disposable stack, run the Property and Engagement service suites with `python -m unittest discover -s project/services/property/tests -v` and `python -m unittest discover -s project/services/engagement/tests -v`. Use the existing Agent test container and deterministic reply fixtures for Seller Agent tests. Seed a grouped inquiry and a seller chat for the listing. Verify the owner sees the group and another seller receives no data. Stage “about 15 feet,” reload, and verify the same wording and approximate seller-provided evidence. Exercise a covered-space count, clarification for a bare “yes” and for the wrong road, invalid types or units, a retry, and a correction without a pending group. Verify an unshared proposal leaves the current draft and buyer visibility intact and the inquiry pending.

## Verification evidence

- [ ] Record the tested revision and Property, Engagement and Agent results.
