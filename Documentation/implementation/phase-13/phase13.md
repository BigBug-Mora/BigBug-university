# Phase 13 · Ordinary inquiries and seller answers

Let a buyer confirm a request for a missing ordinary fact in Property Chat. Give the seller one inbox item for equivalent requests, and let them review and share an answer from the inbox or Seller Chat. Share the fact with every buyer in that listing’s Property Chat and deliver the approved wording to the original chats. Update the public page through explicit publication of a matching revision and showcase.

[Roadmap](../roadmap.md) · [Repository layout](../repository-layout.md) · [Ordinary answer contract](../../mvp/database/contracts.md#ordinary-seller-questions-and-answers) · [Engagement service](../../mvp/containers/engagement-service/engagement-service.md#conversations-and-missing-facts) · [MVP acceptance examples](../../mvp/agent-details/agent-details.md#8-acceptance-examples)

## Dependencies and progress

Plan baseline is `db7690b`. Phases 03–04 supply typed draft revisions, publication and buyer visibility. Phase 10 supplies listing-scoped Seller Chat and seller review patterns. Phase 12 supplies authenticated buyer conversations, saved `offer_inquiry` metadata, and Property’s typed buyer evidence read. Phase 14 supplies the independent phone and exact-location workflow and already uses append-only notices. The pre-Phase 13 migration chain ended at `0006_seller_proposals`, and Phase 13 extends it through `0007_inquiry_confirmation`, `0008_inquiry_answer_proposals`, and `0009_inquiry_answer_sharing` (`current` head). The initial schema already contains the ordinary inquiry, proposal, answer, resolution, and delivery tables. Phase 13 adds their runtime operations and grants.

- [x] [13.1 · Buyer confirmation and inquiry grouping](phase13.1.md). Resolve the saved offer, validate or register its canonical fact, and create a retry-safe inquiry in the pending group. [Local evidence](phase13.1.md#verification-evidence)
- [x] [13.2 · Seller inbox and answer proposals](phase13.2.md). Load scoped groups, interpret the seller’s reply, and persist exact reviewable wording with typed evidence and the reviewed revision. [Local evidence](phase13.2.md#verification-evidence)
- [x] [13.3 · Atomic sharing, decline, and delivery](phase13.3.md). Apply the approved fact through Property on Engagement’s transaction, resolve the group, and preserve the historical answer in each original chat. [Local evidence](phase13.3.md#verification-evidence)
- [x] [13.4 · Frontend integration and stack acceptance](phase13.4.md). Wire confirmation, seller review and chat states into the signed-in app and exercise the release-critical workflow in CI. [Local evidence](phase13.4.md#verification-evidence)

Land 13.1 first. The seller proposal checks in 13.2 can use seeded groups and revisions. Share and delivery in 13.3 build on the confirmation and proposal contracts. Agree on API payloads before wiring the final frontend in 13.4.

## Ownership

| Owner | Deliverable |
| --- | --- |
| Property | Own catalog validation and registration, typed evidence and revision writes, listing locks, buyer-visible pointers, and publication. Supply narrowly scoped database operations for Engagement’s transaction. |
| Engagement | Own confirmation, groups, inbox, proposals, approvals, current approved wording, resolutions, and chat delivery. Enforce conversation membership and coordinate the shared transaction. |
| Agent API | Resolve the meaning of buyer questions and draft seller answers. Validate typed decisions with scoped Property evidence and Engagement context. Submit reviewable proposals through Engagement. |
| Frontend | Render saved offers and outcomes in Property Chat, group and review inquiries in the seller workspace, and use the same review and share flow from Seller Chat. |

## Decisions and handoff

- Use the existing ordinary-answer tables and one ordered Alembic chain. Recheck the head before assigning a forward revision. Keep migrations, the schema reference, and runtime grants in sync. Treat Phase 10’s shared RDS updates as the [existing post-merge follow-up](../phase-10/phase10.md#shared-database-follow-up-on-main). Run Phase 13 acceptance on disposable PostgreSQL.
- Use the shared connection for the writes that must commit together. Expose Property-owned database functions with narrowly granted execution for those operations. Ordinary service reads use the existing authenticated HTTP boundaries. Keep model calls and remote requests outside the write transaction.
- Support the existing `bedroom_count` and `covered_parking_spaces` dedicated mappings and versioned facts, including `access_road_width`. A new chat fact is unchecked for public display by default. Use the existing road-width approval and publication path to prove a shared fact can later appear on the page.
- Property’s current buyer-visible evidence supplies fresh answers. Engagement’s `current_answers` tracks the latest approved wording. Publishing can supersede the Property value while immutable deliveries keep the exact wording approved for that inquiry.
- Phase 15 reuses the ordinary inquiry browser scenario in the overall release rehearsal. Phase 16 can reuse its fictional questions, scoped result IDs, and safe workflow traces for evaluation.

## Phase acceptance

Run `python project/tests/integration/identity_acceptance.py` with PostgreSQL 17, runtime roles, deterministic model fixtures, one seller, and three distinct buyers. Confirm that two equivalent access-road width questions produce one group and that a truck-turning question remains distinct. The seller reviews an approximate answer, shares it once, and both requesters receive its exact wording after refresh. A third buyer asks and gets the current typed fact. Preserve an unrelated private draft edit. Verify the old public value or absence until the seller explicitly publishes a matching revision and showcase.

Require the service checks to force a delivery failure and verify rollback of the draft, visibility and Engagement changes. Cover concurrent confirmations, retries, stale proposals, decline and reopening, and the dedicated covered-parking mapping. Run the existing chat, seller assistant, publication and private disclosure checks through the same harness. Record the tested revision, commands, outcomes and CI run before ticking Phase 13 in the roadmap.

## Verification evidence

- [x] Local acceptance and migration/grant check results recorded on 2026-11-29 (baseline `d738cb8`, branch `sithum/phase13`): PostgreSQL 17 migrated cleanly through `0009_inquiry_answer_sharing` with runtime grants and `assert_database.sql`; Property (60/60), Engagement (21/21 including 13.3 rollback/concurrency checks), Agent chat/proposal/search (21/21), frontend lint/typecheck/build/standalone E2E (14/14), and live Compose Playwright stack suite (15/15 including `ordinary-inquiries-stack.spec.ts`) all passed. See [13.1](phase13.1.md#verification-evidence), [13.2](phase13.2.md#verification-evidence), [13.3](phase13.3.md#verification-evidence), and [13.4](phase13.4.md#verification-evidence).
- [ ] Record the CI run after pushing `sithum/phase13` to GitHub Actions (Linux runner also executes POSIX `test_resilience_and_isolation.py` inside `identity_acceptance.py`).
