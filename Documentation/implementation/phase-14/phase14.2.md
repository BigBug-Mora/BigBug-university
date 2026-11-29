# Phase 14.2 · Schema migration, chat notice linking, and Engagement disclosure API

[Phase 14](phase14.md) · [Database schema](../../mvp/database/schema.md) · [Engagement service](../../mvp/containers/engagement-service/engagement-service.md#protected-disclosures) · [Private disclosures contract](../../mvp/database/contracts.md#private-disclosures)

## Progress

- [x] Add forward Alembic migration `project/migrations/versions/0004_disclosure_chat_links.py` (`down_revision = "0003"`):
  - Add `UNIQUE (request_id, id)` on `engagement.disclosure_decisions`.
  - Add `disclosure_request_id uuid REFERENCES engagement.disclosure_requests(id)` and `disclosure_decision_id uuid` to `engagement.messages` with composite `FOREIGN KEY (disclosure_request_id, disclosure_decision_id) REFERENCES engagement.disclosure_decisions(request_id, id)`.
  - Enforce `CHECK ((message_kind = 'disclosure_status' AND disclosure_request_id IS NOT NULL) OR (message_kind <> 'disclosure_status' AND disclosure_request_id IS NULL AND disclosure_decision_id IS NULL))`.
  - Add partial unique indexes preventing duplicate pending or decision notices per conversation.
- [x] Update `Documentation/mvp/database/schema.md` and `infra/aws/grant-engagement-runtime.sql` with the `0004` schema additions and `engagement.disclosure_requests`, `engagement.disclosure_decisions`, and `engagement.disclosure_grants` runtime privileges for `estateflow_engagement`.
- [x] Add `project/services/engagement/property_client.py` to call Property's internal disclosure endpoints using `ESTATEFLOW_ENGAGEMENT_TO_PROPERTY_TOKEN` and the acting user's `Authorization` bearer token.
- [x] Add `project/services/engagement/disclosures.py` and mount routes in `project/services/engagement/app.py` (plus update `project/services/engagement/Dockerfile`):
  - `POST /disclosures/requests` — verify published listing via Property, enforce `action_id` replay/conflict rules and `pending_slot` uniqueness, ensure `buyer_property` conversation exists, and append an immutable `disclosure_status` notice linked to `disclosure_request_id`.
  - `GET /disclosures/listings/{listing_id}` — return the signed-in buyer's disclosure requests and latest status summary for `listing_id`.
  - `GET /disclosures/requests/{request_id}` — check signed-in buyer ownership; return status only when `pending`/`declined`, or resolve granted detail IDs through Property when `granted`.
  - `GET /seller/disclosures` and `GET /seller/disclosures/listings/{listing_id}` — verify seller listings/ownership through Property and return requests grouped/scoped to owned listings.
  - `POST /seller/disclosures/requests/{request_id}/decide` — check `action_id` replay/conflict, verify seller ownership (and active detail selections for `granted`) via Property, commit `disclosure_decisions`, `disclosure_grants`, `disclosure_requests.status`, and the decision `disclosure_status` chat notice atomically in one transaction.
- [x] Extend `ConversationStore` (`project/services/engagement/conversations.py`) so `MessageOut` returns typed `disclosure_notice` metadata (`request_id`, `request_kind`, `notice_status`, `current_status`, `decision_id`) for `disclosure_status` messages while keeping `body = None` and excluding private values.
- [x] Add `project/services/engagement/tests/test_disclosures.py` using `estateflow_engagement` against PostgreSQL 17 and a mocked Property client.

## Acceptance check

Run Alembic `upgrade head` and `current --check-heads`, apply `infra/aws/grant-engagement-runtime.sql`, and run `python -W error::ResourceWarning -m unittest discover -s project/services/engagement/tests -v` against PostgreSQL 17 using `estateflow_engagement`. Verify idempotent replay, `action_id` conflict, pending uniqueness, FK grant validation, cross-buyer isolation, decline + resubmission notice linking, and runtime privilege restrictions.

## Verification

- `alembic -c project/alembic.ini upgrade head` and `current --check-heads` reached `0004 (head)`.
- Applied `infra/aws/grant-engagement-runtime.sql` as `estateflow_migrator`.
- Passed all 13 tests (`python -W error::ResourceWarning -m unittest discover -s project/services/engagement/tests -v`) against PostgreSQL 17 using the `estateflow_engagement` runtime role.
