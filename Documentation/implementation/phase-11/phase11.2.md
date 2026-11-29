# Phase 11.2 · Buyer Agent interpretation

[Phase 11](phase11.md) · [Agent API](../../mvp/containers/agent-api/agent-api.md#interactive-execution) · [Buyer Agent search](../../mvp/containers/agent-api/buyer-agent.md#search-mode)

- [x] Add an authenticated interactive search endpoint. Use a bounded, structured model call to separate requirements and preferences and surface unsupported criteria or ambiguity for clarification.
- [x] Validate interpreted criteria against the shared Property search contract. Forward the verified actor and call the real published search operation. Keep listing IDs and outcomes sourced from Property. Return a safe failure so buyers can continue with structured search when inference is unavailable or its output is invalid.
- [x] Add an isolated fixture provider and cover actor verification, query validation, unsupported criteria, malformed provider output, service failures, and grounded responses.

## Acceptance

Exercise the Agent HTTP endpoint with an injected model and authenticated Property response. Confirm it forwards the interpreted criteria and relays real results. Verify failure cases and existing job API tests.

## Decisions and evidence

- One bounded Anthropic tool call selects criteria or a clarification. Local validation and the Property HTTP request run in deterministic order. A graph would add no orchestration benefit to this single model step. The transport adapter can serve other workflows with their own output schema. [Anthropic Messages API](https://platform.claude.com/docs/en/api/messages)
- Agent records workflow outcome, model ID, timing and token usage in its existing run table. Search requires no new migration, queue or conversation. Its fixture interpreter is gated to the disposable identity issuer.
- `python -W error::ResourceWarning -m unittest discover -s project/services/agent/tests -v` passed all 31 tests in the Linux Agent image against disposable PostgreSQL and RabbitMQ before commit. This includes the HTTP search, a full page of multibyte descriptions, provider adapter tests, and the existing prefork worker recovery and job checks.
