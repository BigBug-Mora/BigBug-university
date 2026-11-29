# Phase 10.1 · Listing-scoped seller turns

[Phase 10](phase10.md) · [Seller preparation and handoffs](../../mvp/containers/agent-api/seller-agent.md#listing-preparation-and-specialist-handoffs) · [Interactive execution](../../mvp/containers/agent-api/agent-api.md#interactive-execution) · [Agent guardrails](../../mvp/containers/agent-api/agent-api.md#guardrails-and-operations) · [Seller workspace](../../mvp/containers/frontend/frontend.md) · [Database schema](../../mvp/database/schema.md) · [Authorization](../../mvp/database/contracts.md#ownership-and-authorization)

Deliver an authenticated API that opens a seller conversation for an owned draft, accepts a turn, and reloads its ordered history. A retry after a disconnect returns the same saved reply. Phase 10.2 supplies fact proposals and confirmation. Phase 10.3 connects the workflow to the seller workspace and the Inspector and Showcase Creator actions.

## Starting point

- Phase 3 supplies saved drafts and the protected private-detail editor. Phase 9 supplies the seller's showcase generation and review path. The latest Phase 9 implementation is `bf9195e`, with local verification recorded in [Phase 9.3](../phase-09/phase9.3.md#verification).
- Before 10.1, migration `0001` already defined `engagement.conversations`, `engagement.turns` and `engagement.messages`. The merged migration `0003_chat_turns_and_actions` provides the shared claim token and expiry fields used by both seller and buyer turns.
- The existing Engagement account resolver supplies the service caller and Cognito bearer checks. The Engagement grant script now also grants access to the seller chat tables. Agent reuses the existing frontend-to-Agent check and forwards the bearer with receiver-specific credentials.
- Property's existing internal revision lookup verifies owner and revision membership for job submission. Seller turns need an owner check against the current saved draft and a dedicated, narrower context response.

## Work

1. [x] **Record the shared Engagement contract.** Keep the migration order and store interface aligned with [Phase 12.2](../phase-12/phase12.2.md). Reuse the shared claim token and expiry fields for lease recovery and attempt fencing. Preserve the existing conversation kinds, status values and message constraints. Add the minimal schema and table privileges to `infra/aws/grant-engagement-runtime.sql`. Agent and Property access transcript data only through Engagement's authorized interface where needed. Record the resulting migration and grants in the [Phase 10 handoff](phase10.md#shared-database-follow-up-on-main).
2. [x] **Implement Engagement history and turn transactions.** Add routes and a store under `project/services/engagement/` using its existing account resolution and psycopg conventions. Limit seller history and lifecycle operations to the authorized Agent caller. Derive the account from the bearer and scope every read and write to the account, listing and `seller_listing` conversation. Open or reuse the scoped conversation with the existing unique key. Return bounded history pages in sequence order.
3. [x] **Make submission and recovery atomic.** Under a short conversation lock, reserve the client action ID, save the user message and allocate its sequence number in the same transaction. Scope action IDs to the conversation. An identical completed replay returns the saved reply, different content for the same action returns `409`, and a matching in-flight replay returns a retryable in-progress state. Allow one active turn per conversation. Commit the claim before running the reply handler. Complete by saving the reply and final state together, conditional on the current unexpired claim. Let the same action recover a failed or expired latest turn under a fresh claim. Define how a newer action supersedes an expired or failed turn so an old attempt can never append a reply after newer work begins.
4. [x] **Add Property's owner-scoped preparation read.** Reuse `ActorAuthentication` and `owned_listing` in `project/services/property/` for an Agent-only read. Return the listing ID, property type, current revision ID and an explicit allowlist of preparation facts from one consistent snapshot. Keep typed values and preserve zero, false and unknown. Exclude private-detail rows, precise location, unrestricted notes and raw revision payloads. Keep this route read-only and return `Cache-Control: no-store`.
5. [x] **Wire the Agent API and bound the reply handler.** Add listing-scoped seller history and turn routes to the existing FastAPI process. Run Property's owner check before opening history, replaying a result or executing a new turn. Derive actor identity from verified credentials and validate scope on every Engagement call. Pass bounded typed requests and responses through the existing client, with explicit retryable states and generic errors. Check for a durable replay before invoking the reply handler. Use a deterministic preparation reply in this subphase to prove the full HTTP-to-database lifecycle without an external model. Set an execution deadline shorter than the claim lease and keep the interactive path independent of RabbitMQ.
6. [x] **Protect private input and diagnostics.** Reject input recognized as a phone number, precise address or coordinates before reserving the action or saving a message. Return a generic response directing the seller to the protected editor. Keep raw turn bodies out of logs, validation responses and traces. Only allowlisted structured context may cross the future provider boundary. Phase 10.2 must verify how seller text is transformed before it can send model input, including ambiguous location text that pattern matching alone cannot reliably classify.

## API handoff for Phase 10.3

Call Agent from the authenticated frontend server with the existing frontend-to-Agent credential and the seller's Cognito bearer.

| Request | Result |
| --- | --- |
| `POST /listings/{listing_id}/seller-chat` | Opens or returns the seller's conversation ID. |
| `GET /listings/{listing_id}/seller-chat/{conversation_id}` | Returns the latest page in ascending sequence order. Send `before=next_before` to load an older page. |
| `POST /listings/{listing_id}/seller-chat/{conversation_id}/turns` | Accepts `client_action_id` and `text` (1–1,000 characters). Returns a completed turn or `202` with `Retry-After` while the same action is active. |

Reuse the action ID and exact submitted text until the outcome is known. A conflicting action or concurrent submission returns `409`. Recognized private details return `422` with a direction to the protected editor. History includes each message's turn status so a refresh can show work in progress or a failed attempt.

## Acceptance

Run `python project/tests/integration/identity_acceptance.py` from the repository root. The Agent suite covers all three service routes and the database transactions using fixture identities, two listings for one owner and a deterministic reply handler. The Compose HTTP smoke also exercises the packaged services with the fixture identity provider.

| Check | Expected result |
| --- | --- |
| Concurrent opens, then submit and reload | One conversation per account and listing. History returns one user message and one complete reply in order. |
| Drop the response after completion and retry with the same action and input | The exact saved reply comes back. The handler runs once. Reusing the ID with different input returns `409`. |
| Race submissions, interrupt a claim, then retry and deliver a late completion | At most one active turn. A recovered claim yields one reply. The previous claim cannot append a reply or mark the recovered turn failed. |
| Use another owner, a conversation from another listing owned by the same seller, a buyer chat ID or the wrong service credential | Requests are denied before reply execution. No transcript or context is returned. |
| Submit private fixture values and malformed input | The reply directs the seller to the protected editor when private input is recognized. Captured preparation inputs, responses and traces contain no private fixture values. The handler has no external model dependency. |
| Run with the Engagement runtime role on the migrated database | Conversation and turn operations succeed with the declared grants. Agent and Property roles cannot query the transcript tables directly. Existing draft, publication and specialist job checks pass. |

### Verification

- On 2026-11-29, the Phase 10.1 worktree based on `bf9195e` passed the PostgreSQL 17 migration and grant checks through head `0004`. All 55 Property, 9 Engagement and 45 Agent tests passed. The four seller chat tests cover replay after a lost response, pagination, access scope, private input, lease recovery and supersession.
- The acceptance harness passed all five live HTTP tests in `python -m project.tests.integration.jobs_acceptance`, including seller chat with the packaged services and Compose OIDC fixture. Frontend lint, build, type checking, 14 standalone browser tests and 9 Compose browser tests passed.
- On Windows, the initial native invocation timed out in the existing Celery prefork tests. Running those seven tests in the Linux Agent image passed. The remaining acceptance steps used the existing harness, with the shared Agent image built once for Docker Desktop.
- GitHub Actions verification is pending the first push. Shared RDS is deferred to the [Phase 10 handoff](phase10.md#shared-database-follow-up-on-main).

## Decisions and handoff

- Seller turns use a transaction-scoped advisory lock keyed by the conversation ID. Engage the same lock convention for Phase 12.2 writers when they add published-listing eligibility and buyer-specific reply metadata. The lock keeps the conversation identity columns read-only for the runtime role.
- Claims use a 30-second lease. The deterministic preparation handler has a five-second deadline. A new action can move past a failed or expired turn. A completed action stays replayable after newer turns.
- Keep the current draft context read separate from the revision-specific authorization used by jobs. Phase 10.2 will use the returned revision to bind each proposal to the draft that produced it.
- Use disposable PostgreSQL for implementation and acceptance. Apply shared RDS migrations and the updated Engagement runtime grants through the Phase 10 handoff on `main`.
