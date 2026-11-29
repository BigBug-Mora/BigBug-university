# Phase 12.2 · Conversations and durable turns

[Phase 12](phase12.md) · [Engagement conversations](../../mvp/containers/engagement-service/engagement-service.md#conversations-and-missing-facts) · [Chat schema, section 7](../../mvp/database/schema.md) · [Authorization](../../mvp/database/contracts.md#ownership-and-authorization)

## Phase 10.1 dependency

Phase 10.1 adds the first Engagement turn lifecycle and migration `0004` for the claim token and lease. Build buyer handling on that transaction protocol and use the same conversation lock convention when writing turns. Add buyer-specific reply metadata in a follow-on migration as needed. [Seller turns](../phase-10/phase10.1.md#decisions-and-handoff)

## Progress

- [ ] Add a conversation store and routes under `project/services/engagement/`. Reuse its Cognito verification, account mapping, database connection conventions and caller allowlist. Resolve one `buyer_property` conversation per verified account and published listing using the existing unique key. Agent opens the conversation after Property confirms eligibility. Allow Frontend to read its authorized history and Agent to read history and write workflow results. Check the expected listing, participant, and chat kind on each operation.
- [ ] Use `engagement.turns.client_action_id` to deduplicate submissions. Insert the turn and buyer message together. Return the saved outcome on completed replay and report a conflict if the same action is reused for different submitted text. Allocate ordered `sequence_no` values under the conversation row lock. Keep locks and transactions local and short.
- [ ] Process one active turn per conversation so follow-ups have an unambiguous history. Commit the claim before the model call. Use a bounded claim with a fresh claim token on recovery, and require the current claim to save the reply or mark failure. Persist the reply, validated offer metadata if any, and completed state atomically. Let the buyer recover a failed or expired latest turn with the same action. If a new action supersedes an expired turn, fence the expired attempt before admitting the next turn. An old retry cannot insert a reply out of order after a newer turn begins.
- [ ] Reuse the claim metadata from Phase 10.1 and add a forward Alembic migration for typed buyer reply actions if required. Preserve existing rows, constraints, and seller chat, delivery, and disclosure message kinds. Add only privileges required beyond the existing Engagement grants and keep Agent and Property roles outside transcript tables. Document any shared migration and grant step for later controlled application.

## Acceptance check

Run Engagement tests through `python project/tests/integration/identity_acceptance.py` using the disposable PostgreSQL runtime role. Concurrent conversation opens resolve to one ID. Duplicate submissions yield one turn and one buyer message. Replaying completion returns one stored reply and offer. An expired claim can be recovered, its previous holder cannot complete it, and competing submissions preserve order. Simulate failure before commit and a lost response after commit. Verify history reload, conflicting action reuse, and rejection of another account, listing, or chat kind.
