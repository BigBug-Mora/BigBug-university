# Phase 12 · Property Chat

Let a signed-in buyer open a chat for a published listing, ask questions about it, and resume the conversation after refresh. Answer from current buyer-approved evidence. Offer to request missing ordinary facts, and identify phone or exact-location questions as private-detail requests.

[Roadmap](../roadmap.md) · [Repository layout](../repository-layout.md) · [Buyer Agent workflow](../../mvp/containers/agent-api/buyer-agent.md#property-chat) · [MVP behavior and examples](../../mvp/agent-details/agent-details.md#6-buyer-agent)

## Dependencies and progress

Plan baseline is main at `cdac6d9`. Phase 02 supplies the Auth.js session, Cognito verification, stable account mapping, and receiver-scoped service credentials. Phase 04 supplies the signed-in published detail route and publication-time fact pointers. Phase 05 supplies URL-backed search and Back to Search. The existing Phase 07 Agent API provides an HTTP entry point and authenticated Property and Engagement clients. Chat can run with RabbitMQ, dispatcher, and worker stopped. It requires neither the Phase 08 Inspector nor Phase 11 natural-language search.

- [x] [12.1 · Buyer-visible listing evidence](phase12.1.md). Add the Property-owned, listing-scoped read for approved typed evidence.
- [x] [12.2 · Conversations and durable turns](phase12.2.md). Add the Engagement-owned history and retry-safe turn lifecycle.
- [x] [12.3 · Interactive Buyer Agent workflow](phase12.3.md). Resolve scope, load fresh evidence, validate the model decision, and save the reply and any offer.
- [x] [12.4 · Buyer chat UI and stack acceptance](phase12.4.md). Open chat from the published listing, preserve the search return path, and verify the full flow in CI.

12.1 and 12.2 can be implemented and verified independently. 12.3 integrates both service contracts. 12.4 verifies the combined flow through the signed-in browser.

## Ownership

| Owner | Deliverable |
| --- | --- |
| Property | Determine published listing eligibility and project current buyer-visible facts. Keep published page reads and publication behavior intact. |
| Engagement | Own buyer/listing membership, ordered transcripts, turn claiming and completion, and saved offer metadata. |
| Agent API | Run the interactive Buyer Agent, call authorized service APIs, validate answers and offers, and record safe run metadata. |
| Frontend | Link from the published listing, load authorized history, submit and retry turns, render saved results, and preserve the Phase 05 search destination. |

## Decisions and downstream handoff

- Build on the existing tables in `project/migrations/versions/0001_initial_schema.sql` and the current ordered Alembic history. Add a forward migration for any required new turn lifecycle or reply metadata. Recheck the current head before assigning its revision and update the schema reference when the migration lands.
- Keep service-to-service HTTP with the buyer's verified bearer and the receiving service's caller credential. Only the owning service reads or writes its data. Preserve the existing Health, identity, published listing, search, and job routes.
- Use the direct Anthropic provider behind a replaceable Agent adapter. Develop and accept with deterministic model responses. Match the shared provider interface if it has landed when work begins. Keep chat-specific retry state with Engagement and leave background executor configuration with the job runtimes.
- Phase 13 owns confirmation, new canonical fact registration at the confirmed inquiry boundary, grouping, seller answers and deliveries. Phase 12 saves an existing canonical key or a typed proposal for a new ordinary fact. A saved offer carries no inquiry ID until confirmation exists.
- Phase 14 owns creating phone and exact-location requests, grant checks, and result links. Save a typed request intent for either category. Protected values never enter the ordinary Agent evidence projection.

## Phase acceptance

Run `python project/tests/integration/identity_acceptance.py` with a disposable PostgreSQL database, fixture identities, and deterministic responses at the model adapter. Open a published listing from filtered search, ask a fact question and a follow-up after refresh, and verify answers use the current buyer-visible evidence. Replay a submission and verify one saved user message and one saved reply. Test another buyer, a mismatched listing, and a private draft edit. Verify that a missing ordinary fact creates a durable offer and that phone and exact-location questions take separate private-request paths. Return to the prior search filters and results. Verify the existing publication, search, identity, and job checks remain green.

Record the local command, tested revision, outcomes, and CI run here before closing Phase 12.

## Verification evidence

- Local acceptance passed on 2026-11-29 on `codex/phase-12-property-chat` (merged with `main` at `0679833`) with frontend `lint`, `build`, `typecheck`, 14 standalone Playwright checks, Alembic `0003 (head)`, 57 Property tests, 12 Engagement tests, 49 Agent tests in the Linux Agent container, the no-broker Property Chat Compose Playwright check (`tests/buyer-chat-stack.spec.ts`), 3 `jobs_acceptance` checks, and all 10 Compose Playwright specs.
- Disposable stack checks use fictional identities and `decide_chat_fixture`. Live Anthropic chat inference remains unverified pending a workspace-scoped API key.
- GitHub Actions `EstateFlow CI` passed on commit `7ddfcb3` (PR #13): [CI run 46239411483](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46239411483).
