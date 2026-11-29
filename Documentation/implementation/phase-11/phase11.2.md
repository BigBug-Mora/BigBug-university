# Phase 11.2 · Buyer Agent interpretation

[Phase 11](phase11.md) · [Agent API](../../mvp/containers/agent-api/agent-api.md#interactive-execution) · [Buyer Agent search](../../mvp/containers/agent-api/buyer-agent.md#search-mode)

- [ ] Add an authenticated interactive search endpoint. Use a bounded, structured model call to separate requirements and preferences and surface unsupported criteria or ambiguity for clarification.
- [ ] Validate interpreted criteria against the shared Property search contract. Forward the verified actor and call the real published search operation. Keep listing IDs and outcomes sourced from Property. Fall back to structured search when inference is unavailable or its output is invalid.
- [ ] Add an isolated fixture provider and cover actor verification, query validation, unsupported criteria, malformed provider output, service failures, and grounded responses.

## Acceptance

Exercise the Agent HTTP endpoint with an injected model and authenticated Property response. Confirm it forwards the interpreted criteria and relays real results. Verify failure cases and existing job API tests.
