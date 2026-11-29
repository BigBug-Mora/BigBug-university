# Phase 14.4 · Compose wiring, Playwright acceptance, and verification

[Phase 14](phase14.md) · [CI design](../../mvp/ci/cd/ci.md) · [MVP acceptance examples](../../mvp/agent-details/agent-details.md#8-acceptance-examples)

## Progress

- [x] Wire `ESTATEFLOW_PROPERTY_BASE_URL` and `ESTATEFLOW_ENGAGEMENT_TO_PROPERTY_TOKEN` into `project/compose.yaml`, `project/tests/integration/identity_acceptance.py`, and `.env.identity.example`.
- [x] Add `project/frontend/tests/disclosures-stack.spec.ts` verifying against the live disposable Compose stack:
  - Buyer asks for phone in Property Chat (clicking the chat request action) and requests exact location from the published listing page (same request flow).
  - Seller reviews requests from `/seller/workspace`, navigates to `/seller/workspace/[listingId]`, grants only selected Phone 1 (keeping Phone 2 hidden) and grants Written address without Map pin (or leaves location pending/declines and accepts a subsequent request).
  - Granted buyer opens `/buyer/listings/[listingId]/disclosures/[requestId]` via both the persisted chat notice link (after page refresh) and the listing page link, seeing only granted details and zero private values in chat.
  - A second buyer cannot read the first buyer's protected result and sees their own independent status.
  - Seller edits a shared phone/address in place; granted buyer sees the updated value on reload without re-publishing.
  - Seller retires a shared detail and adds a replacement in the same slot; the previous result shows the retired detail as unavailable and does not expose the replacement without a new request and grant.
  - Declining a request preserves its chat notice link to the declined request ID while a subsequent request creates a new notice linked to the new request ID.
- [x] Run the full `python project/tests/integration/identity_acceptance.py` suite and record results in `phase14.md` and `roadmap.md`.

## Acceptance check

`python project/tests/integration/identity_acceptance.py` completes with exit code 0, including Alembic checks, Property/Engagement/Agent unit suites, frontend lint/build/typecheck/standalone tests, `jobs_acceptance`, and all Compose Playwright specs including `tests/disclosures-stack.spec.ts`.

## Verification

- Wired `ESTATEFLOW_PROPERTY_BASE_URL` and `ESTATEFLOW_ENGAGEMENT_TO_PROPERTY_TOKEN` in `project/compose.yaml`, `project/tests/integration/identity_acceptance.py`, and `project/.env.identity.example`.
- Added `project/frontend/tests/disclosures-stack.spec.ts`.
- Verified locally on 2026-11-29 on `codex/phase-14-private-disclosures` against PostgreSQL 17 and the disposable Compose stack:
  - Alembic `upgrade head` (`0004 (head)`) and `assert_database.sql` passed.
  - Property unit/integration suite: 59 passed (`estateflow_property` role).
  - Engagement unit/integration suite: 13 passed (`estateflow_engagement` role).
  - Agent unit/integration suite: 49 passed in the Linux `estateflow-agent-test` container (`test_resilience_and_isolation.py` uses POSIX `prefork`/`SIGKILL` and requires Linux, as in CI).
  - No-broker `tests/buyer-chat-stack.spec.ts`: passed (with `rabbitmq`, `agent-dispatcher`, `agent-worker` stopped).
  - `project/tests/integration/jobs_acceptance.py`: 3 passed.
  - Compose Playwright `npm run test:e2e`: all 11 specs passed (including `tests/disclosures-stack.spec.ts`).
  - Frontend `npm run lint`, `npm run typecheck`, `npm run build`, and standalone `npm run test:e2e` (14 passed) passed after the final edit.
  - GitHub Actions `EstateFlow CI` passed on `main` ([run 46247791731](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46247791731)).
