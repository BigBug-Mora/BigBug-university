# Phase 14 · Private disclosures

Allow signed-in buyers to request phone numbers or exact locations separately from either the published listing page or Property Chat, let sellers review requests and grant selected private details (or decline or leave pending), and resolve granted details dynamically for only the granted buyer while reflecting edits and detail retirement.

[Roadmap](../roadmap.md) · [Repository layout](../repository-layout.md) · [Private disclosures contract](../../mvp/database/contracts.md#private-disclosures) · [Engagement spec](../../mvp/containers/engagement-service/engagement-service.md#protected-disclosures) · [Property spec](../../mvp/containers/property-service/property-service.md) · [Frontend spec](../../mvp/containers/frontend/frontend.md)

## Dependencies and progress

Plan baseline is `main` at `56cd2e2`. Phase 02 supplies Cognito verification, Auth.js session handling, stable account mapping, and receiver-scoped service credentials. Phase 03 supplies encrypted `property.private_details`, in-place edits, and permanent ID retirement. Phase 04 supplies the signed-in published listing route. Phase 12 supplies listing-scoped `buyer_property` conversations, ordered immutable transcripts, and typed `request_phone` / `request_exact_location` chat intents. Phase 14 is independent of Phases 08–10 and 13.

- [x] [14.1 · Property internal disclosure verification and resolution](phase14.1.md). Verify published listing eligibility, seller ownership, active selected detail IDs, and buyer-authorized decryption/retirement state through `ESTATEFLOW_ENGAGEMENT_TO_PROPERTY_TOKEN`.
- [x] [14.2 · Schema migration, chat notice linking, and Engagement disclosure API](phase14.2.md). Add forward migration `0004` linking `disclosure_status` chat messages to specific request and decision rows, update Engagement runtime grants, and implement buyer and seller disclosure endpoints.
- [x] [14.3 · Frontend buyer and seller disclosure UI and chat integration](phase14.3.md). Connect the published listing page and Property Chat to the same request flow, add dedicated per-request protected result pages, and add seller disclosure review and selective grant controls.
- [x] [14.4 · Compose wiring, Playwright acceptance, and verification](phase14.4.md). Wire Engagement-to-Property configuration in Compose and CI runner, add end-to-end Playwright coverage for all disclosure rules, and run all Phase 14 and existing stack checks.

## Ownership

| Owner | Deliverable |
| --- | --- |
| Property | Verify published listing status for requests, seller ownership and active detail state for grants, and decrypt only active granted detail IDs for the verified listing and kind while marking retired IDs unavailable. |
| Engagement | Own `disclosure_requests`, `disclosure_decisions`, `disclosure_grants`, seller inbox queries, and immutable `disclosure_status` chat notices linked to specific requests/decisions. |
| Frontend | Provide identical buyer request actions on `/buyer/listings/[listingId]` and in Property Chat, render `/buyer/listings/[listingId]/disclosures/[requestId]` protected results, and provide seller disclosure review and selection on `/seller/workspace` and `/seller/workspace/[listingId]`. |

## Decisions and chat notice linking

- **Chat notice linking in persisted history:** `engagement.messages` remains append-only for `estateflow_engagement` (`SELECT, INSERT` only, no `UPDATE`). Forward migration `0004_disclosure_chat_links.py` adds nullable `disclosure_request_id` (referencing `engagement.disclosure_requests(id)`) and `disclosure_decision_id` (referencing `engagement.disclosure_decisions(request_id, id)` as a composite FK with `disclosure_request_id`) to `engagement.messages`, with `CHECK` constraints requiring `disclosure_request_id IS NOT NULL` when `message_kind = 'disclosure_status'` and `NULL` for all other kinds, plus partial unique indexes on `(conversation_id, disclosure_request_id)` (where `disclosure_decision_id IS NULL`) and `(conversation_id, disclosure_decision_id)` (where `disclosure_decision_id IS NOT NULL`) so retries never duplicate notices. Each persisted notice in chat history therefore links directly to `/buyer/listings/[listingId]/disclosures/[requestId]` for its specific request—preserving historical links to declined requests even after a buyer submits a subsequent request of the same kind.
- **Conversation creation on property-page requests:** When a buyer submits a disclosure request (from either the property page or Property Chat), Engagement resolves or creates the buyer's `(listing_id, buyer_account_id, 'buyer_property')` conversation and appends the initial `disclosure_status` notice. When the seller decides (`granted` or `declined`), Engagement appends a decision `disclosure_status` notice to that conversation in the same transaction.
- **Cross-service authorization boundary:** Engagement calls Property over internal HTTP routes authenticated with `ESTATEFLOW_ENGAGEMENT_TO_PROPERTY_TOKEN` and the acting user's Cognito bearer token. Neither service queries the other's schema directly. Private values never enter `engagement.*` tables, `engagement.messages.body`, `agent.*` logs, or LLM context.
- **Seller detail display:** On `/seller/workspace/[listingId]`, the seller views decrypted private detail labels/values fetched from Property's existing seller `GET /listings/{listing_id}/private-details` route alongside pending/decided disclosure requests fetched from Engagement, keeping Engagement free of plaintext private detail values.

## Phase acceptance

Run `python project/tests/integration/identity_acceptance.py` with a disposable PostgreSQL 17 database, runtime database roles, and fixture identities. Verify:
1. Both the published listing page and Property Chat submit phone and exact-location requests through the same request flow, producing one pending request per `(listing_id, buyer_account_id, request_kind)` and retry-safe `action_id` handling.
2. Seller views phone and exact-location requests independently, grants selected active detail IDs (for example Phone 1 but not Phone 2, or Written address without Map pin), declines or leaves another request pending.
3. Only the granted buyer can open `/buyer/listings/[listingId]/disclosures/[requestId]`, seeing only the selected details; another buyer receives `404` and has independent request status.
4. Seller edits to a shared phone, written address, or map pin appear immediately on the granted buyer's next read without re-publishing.
5. Retiring a shared detail makes that detail show as unavailable on the existing result; adding a replacement detail in the same slot gets a new ID that requires a new request and grant.
6. Declining a request keeps its chat notice linked to the declined request ID while allowing a subsequent request to create its own notice linked to the new request ID.

## Verification evidence

- Verified locally on 2026-11-29 on branch `codex/phase-14-private-disclosures` against PostgreSQL 17 and the disposable Compose stack:
  - Frontend `npm run lint`, `npm run typecheck`, `npm run build`, and standalone `npm run test:e2e` (14 passed) passed after the final edit.
  - Alembic `upgrade head` (`0004 (head)`), `current --check-heads`, runtime SQL grants (`grant-engagement-runtime.sql`, `grant-property-runtime.sql`, `grant-agent-runtime.sql`), `listings.sql`, and `assert_database.sql` passed.
  - Property suite: 59 passed (`estateflow_property`); Engagement suite: 13 passed (`estateflow_engagement`); Agent suite: 49 passed in the Linux `estateflow-agent-test` container (`test_resilience_and_isolation.py` uses POSIX `prefork`/`SIGKILL`).
  - No-broker `tests/buyer-chat-stack.spec.ts` passed, `jobs_acceptance` (3 checks) passed, and all 11 Compose Playwright specs (including `tests/disclosures-stack.spec.ts`) passed.
- GitHub Actions `EstateFlow CI` passed on `main` ([run 46247791731](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46247791731)).
