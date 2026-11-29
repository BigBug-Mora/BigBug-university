-- Run as the migration owner after Alembic has applied the current head.
BEGIN;
GRANT USAGE ON SCHEMA account TO estateflow_engagement;
GRANT SELECT (id, cognito_issuer, cognito_subject, status),
      INSERT (id, cognito_issuer, cognito_subject)
ON account.accounts TO estateflow_engagement;
GRANT USAGE ON SCHEMA engagement TO estateflow_engagement;
GRANT SELECT, INSERT ON engagement.conversations, engagement.messages TO estateflow_engagement;
GRANT SELECT, INSERT, UPDATE (status, finished_at, claim_token, lease_until)
ON engagement.turns TO estateflow_engagement;
COMMIT;
