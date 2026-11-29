# Phase 10 · Seller Agent onboarding

Let a signed-in owner describe a house, apartment or plot, review typed proposals, confirm draft changes and continue through inspection and showcase review. Depends on Phase 3 draft saves, Phase 8 Inspector results and Phase 9 generation and review.

[Roadmap](../roadmap.md) · [Seller preparation and handoffs](../../mvp/containers/agent-api/seller-agent.md#listing-preparation-and-specialist-handoffs) · [Interactive execution](../../mvp/containers/agent-api/agent-api.md#interactive-execution) · [Seller workspace](../../mvp/containers/frontend/frontend.md)

## Progress and ownership

- [x] [10.1 · Listing-scoped seller turns](phase10.1.md). Engagement owns seller_listing history. Agent API owns authenticated interactive execution for a verified seller draft.
- [x] [10.2 · Fact proposals and confirmation](phase10.2.md). Agent API owns a bounded LangGraph seller workflow. Property owns typed draft validation and saving confirmed changes.
- [x] [10.3 · Workspace and specialist handoffs](phase10.3.md). Frontend owns seller conversation, proposal review and navigation back to the existing editor.

## Decision log

- Seller turns use complete replies and owner-scoped status polling for background jobs. Reuse compatible Engagement turn primitives with the teammate working on Phases 11–12. Buyer search and Property Chat remain owned by those phases.
- Phase 13 owns grouped inquiries and Share answer. Phase 14 owns disclosure requests and grants. Onboarding writes seller-confirmed draft changes through Property.

## Shared database follow-up on main

- [ ] After Phase 10 is finished and its changes are on `main`, use the migration-owner connection to apply Alembic through the merged head on shared RDS. The linear chain includes `0003_chat_turns_and_actions`, `0004_disclosure_chat_links`, `0005_showcase_delivery`, and `0006_seller_proposals`. Reapply `infra/aws/grant-agent-runtime.sql` for saved showcase IDs and `infra/aws/grant-engagement-runtime.sql` for seller turns. Check the target database with `python -m alembic -c project/alembic.ini current --check-heads` and verify the merged runtime grants before enabling the shared workflows. [Database and runtime setup](../../../infra/runbooks/background-jobs-cutover.md#database-and-runtime-setup)

The owner deferred this shared operation until the Phase 10 handoff on `main`. Use disposable PostgreSQL for phase acceptance.

## Phase acceptance

Run `python project/tests/integration/identity_acceptance.py` with fictional fixtures for all three property types. Verify the seller can describe a property, confirm a proposed edit, reopen the saved revision, inspect or skip suggestions, and review a generated showcase. Check a stale proposal and another owner's session through the same service boundaries.

Local acceptance passed on 2026-11-29 on the worktree based on `3afdfc2`. The disposable identity acceptance harness exercised all three property types and the house flow through explicit publication. [Commands and results](phase10.3.md#verification)

GitHub Actions verification is pending the first push. The shared database follow-up remains scheduled after merge to `main`.
