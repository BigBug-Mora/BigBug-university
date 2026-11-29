-- Run as the migration owner after Alembic has created account.accounts and engagement tables.
BEGIN;
GRANT USAGE ON SCHEMA account TO estateflow_engagement;
GRANT SELECT (id, cognito_issuer, cognito_subject, status),
      INSERT (id, cognito_issuer, cognito_subject)
ON account.accounts TO estateflow_engagement;
GRANT USAGE ON SCHEMA engagement TO estateflow_engagement;
GRANT SELECT, INSERT, UPDATE (updated_at) ON engagement.conversations TO estateflow_engagement;
GRANT SELECT, INSERT, UPDATE (status, finished_at, claim_token, claim_expires_at, attempt_no, failure_code,
                              seller_follow_up)
    ON engagement.turns TO estateflow_engagement;
GRANT SELECT, INSERT ON engagement.messages TO estateflow_engagement;
GRANT SELECT, INSERT, UPDATE (status, applied_revision_id)
    ON engagement.seller_proposals TO estateflow_engagement;
GRANT SELECT, INSERT, UPDATE (status) ON engagement.disclosure_requests TO estateflow_engagement;
GRANT SELECT, INSERT ON engagement.disclosure_decisions, engagement.disclosure_grants TO estateflow_engagement;
GRANT SELECT, UPDATE (status) ON engagement.inquiry_groups TO estateflow_engagement;
GRANT SELECT ON engagement.inquiries TO estateflow_engagement;
GRANT INSERT (id, listing_id, fact_key) ON engagement.inquiry_groups TO estateflow_engagement;
GRANT INSERT (id, listing_id, group_id, buyer_conversation_id, confirmation_action_id, original_question, offer_message_id)
    ON engagement.inquiries TO estateflow_engagement;
GRANT USAGE ON SCHEMA property TO estateflow_engagement;
GRANT EXECUTE ON FUNCTION property.lock_published_listing_for_inquiry(uuid),
                          property.resolve_inquiry_fact(uuid, text, jsonb, text[])
TO estateflow_engagement;
GRANT SELECT (fact_key, display_name) ON property.fact_definitions TO estateflow_engagement;
GRANT SELECT, INSERT ON engagement.answer_proposals, engagement.shared_answers,
                       engagement.inquiry_resolutions, engagement.inquiry_deliveries
    TO estateflow_engagement;
GRANT SELECT, INSERT, UPDATE (answer_id) ON engagement.current_answers TO estateflow_engagement;
GRANT EXECUTE ON FUNCTION property.inquiry_answer_context(uuid, uuid, text),
                          property.stage_inquiry_answer(uuid, uuid, uuid, text, jsonb, uuid),
                          property.lock_owned_listing_for_inquiry(uuid, uuid),
                          property.apply_inquiry_answer(uuid, uuid, uuid, text, uuid, jsonb)
TO estateflow_engagement;
COMMIT;
