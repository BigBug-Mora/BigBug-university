# Phase 12.3 · Interactive Buyer Agent workflow

[Phase 12](phase12.md) · [Agent API execution](../../mvp/containers/agent-api/agent-api.md#interactive-execution) · [Buyer Agent chat](../../mvp/containers/agent-api/buyer-agent.md#property-chat) · [Ordinary inquiries](../../mvp/database/contracts.md#ordinary-seller-questions-and-answers) · [Private disclosures](../../mvp/database/contracts.md#private-disclosures)

## Progress

- [x] Add authenticated open and turn routes to the existing FastAPI Agent process and extend the HTTP clients for typed Engagement and Property calls with explicit timeouts and body bounds. For a turn, resolve Engagement membership and listing before reading evidence or calling the model. Recheck published access through Property. Serve a completed replay from Engagement without creating another model run or reply.
- [x] Build the bounded LangGraph chat workflow using the latest approved evidence for that listing and recent authorized history. Use history to resolve references such as “Is it covered?” Read fresh evidence for the current answer. Treat facts and transcript text as data and constrain any listing-scoped tool inputs in code. Keep credentials and private values out of the prompt and ordinary application traces. Handle private-detail intents and redact sensitive input before forwarding eligible history or text to the model.
- [x] Validate a structured decision before rendering or storing the reply. Bind cited fact keys to the current evidence and render factual claims from typed values or verify them against those values and qualifiers. Offer to ask the seller for missing evidence, preserve existing keys when appropriate, and keep materially different questions distinct. Use a separate action kind for phone and exact location. Preserve validated offer metadata through refresh and replay. Malformed or unsupported model output gets a safe fallback or a recoverable failure.
- [x] Record safe identifiers, outcome, model ID, usage and latency in Agent-owned run records. Check the column grants in `infra/aws/grant-agent-runtime.sql` when deciding which run fields need updating after inference. Cover route and workflow failures with a deterministic provider injected at the adapter boundary. Preserve the existing job routes and worker behavior.

## Acceptance check

Run Agent tests through `python project/tests/integration/identity_acceptance.py`. Drive the authenticated HTTP turn route with a fixture provider and check that a follow-up uses the selected listing's current facts after a refresh and fact update. Reject foreign conversation IDs and model output that cites another listing or invents a value. Confirm unknown or disputed evidence yields an offer, private questions produce typed request intents, completed retries avoid additional inference, and provider timeouts allow recovery using the original action. Inspect the provider input and run records for fixture private values and credentials.

## Verification

- Added `project/services/agent/buyer_chat.py`, `project/services/agent/chat_fixture.py`, and `project/services/agent/tests/test_buyer_chat.py`, and extended `project/services/agent/clients.py` and `project/services/agent/app.py`.
- `python -W error::ResourceWarning -m unittest discover -s project/services/agent/tests -v` passed all 49 tests in the Linux Agent container against disposable PostgreSQL 17 and RabbitMQ.
