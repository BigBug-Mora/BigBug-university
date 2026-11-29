BEGIN;
GRANT USAGE ON SCHEMA agent TO estateflow_agent;
GRANT SELECT, INSERT ON agent.jobs, agent.dispatches, agent.job_attempts,
    agent.job_results, agent.runs TO estateflow_agent;
GRANT UPDATE (status, available_at, failure_code, finished_at) ON agent.jobs TO estateflow_agent;
GRANT UPDATE (saved_property_showcase_id) ON agent.job_results TO estateflow_agent;
GRANT UPDATE (available_at, publish_attempts, last_attempt_at, last_error_code, sent_at)
    ON agent.dispatches TO estateflow_agent;
GRANT UPDATE (status, heartbeat_at, lease_expires_at, finished_at, failure_code)
    ON agent.job_attempts TO estateflow_agent;
GRANT UPDATE (status, finished_at, failure_code, model_id, input_tokens, output_tokens, provider_ms)
    ON agent.runs TO estateflow_agent;
COMMIT;
