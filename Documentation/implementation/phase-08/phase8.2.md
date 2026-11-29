# Phase 8.2 · Inspector workflow and provider adapter

[Phase 8](phase8.md) · [Inspector review and output](../../mvp/containers/agent-worker/property-inspector-agent.md#review) · [Agent guardrails](../../mvp/containers/agent-api/agent-api.md#guardrails-and-operations)

## Work

- [x] Register the inspection handler behind the existing Agent executor registry. Keep the Anthropic client reusable in the Agent image and its credentials on the worker. Coordinate evidence loading, review, and validation with a small LangGraph workflow. Check the job lease around external work and set an overall deadline below the worker soft timeout. Keep provider retries under the existing durable attempt policy.
- [x] Add deterministic checks for absent applicable facts and zero photos. Validate and bound image decoding, dimensions, per-request bytes, and overall model work for the existing attachment limit. Strip image metadata before sending image bytes. Track reviewed and unreadable photo IDs. Distinguish confirmed missing views from views that could not be assessed because an image was unavailable.
- [x] Validate typed findings with category, photo or field references where applicable, observation, uncertainty, and suggested action. Bind references to the supplied evidence. Treat listing and image content as untrusted. A photo can support an observation about access and cannot establish width, legal access, boundaries, ownership, or permissions. Use safe failure codes and record permitted model latency and usage.
- [x] Return the validated result with its source revision through the existing fenced completion path. Retry temporary storage or provider failures. Report a missing or undecodable attached object against its photo ID. Stop on invalid job inputs or malformed model output. Record only the resolved model ID, token counts, and provider latency in the existing run fields under the claim fence. Preserve the deterministic executor for existing job smoke tests.

## Result contract

Within `validated_output`, version 1 carries `schema_version`, `input_revision_id`, `reviewed_photo_ids`, `unavailable_photo_ids`, and `findings`. Each finding contains a category, associated photo IDs or field key where applicable, an observation, uncertainty, and a suggested action. Photo IDs must come from the inspected revision. Visual observations require reviewed photo IDs, and unavailable attachments get their own processing findings. Keep model output within the existing result size limit. Phase 09 checks the job kind, successful status, output version, and exact source revision before using findings.

## Acceptance

Run the Agent suite through the disposable acceptance runner with a mocked Anthropic boundary. Check dark and repeated images, type-specific gaps across houses, apartments, and land, unavailable images, zero-photo findings, and missing road width. Assert that wrong photo IDs, unsupported field references, and malformed output fail validation. Verify transient and permanent failure paths through the normal worker entry point.

## Implementation decisions

- The `inspection` executor uses a four-step LangGraph to load evidence, prepare images, review, and validate. It accepts an empty `input_snapshot`. The durable claim provides the revision and the worker checks its lease throughout the attempt. The deadline is the lesser of 90 seconds and 90 percent of the worker soft timeout. The graph runs in memory with tracing disabled.
- The Inspector sends normalized image pixels and photo IDs. Code builds checklist wording from validated view and quality classifications and authorized facts. It detects exact repeats after normalization, suggests applicable facts and views, and distinguishes missing views from coverage it could not confirm. Zero usable photos produce local findings without a model call.
- Image preparation checks the declared format, rejects animated or oversized inputs, caps decoding at 24 megapixels and 8,192 pixels per edge, and re-encodes as metadata-free JPEGs with a longest edge of at most 1,280 pixels. Each JPEG is at most 256 KiB. Review uses one structured Messages API request per attempt under an 8 MiB payload limit. [Anthropic Messages API](https://platform.claude.com/docs/en/api/messages/create)
- Live model use is gated by `ESTATEFLOW_INSPECTION_LIVE_ENABLED` in the worker. Its other settings are `ANTHROPIC_API_KEY` and `ESTATEFLOW_INSPECTION_MODEL_ID`, which defaults to `claude-haiku-5-5`. Phase 8.3 owns the live smoke test and enablement. The deterministic executor stays available for the existing job checks.
- The existing `agent.runs` columns store the resolved model ID, token counts, and provider latency for responses with valid usage, including completed responses rejected during output validation. Result and telemetry writes use the same attempt fence. Apply the updated [runtime grants](../../../infra/aws/grant-agent-runtime.sql) before enabling live inspection in a shared environment.

## Verification

- Local acceptance passed on 2026-11-29 using `python project/tests/integration/identity_acceptance.py`. It passed frontend lint, build, and type checks, PostgreSQL migration and role checks, 54 Property tests, 9 Engagement tests, 39 Agent tests, 2 Compose job checks, 14 standalone browser checks, and 8 Compose browser checks.
- On Windows, the Agent suite ran in the Linux Agent image for POSIX Celery coverage. Docker Desktop built the shared Agent image once. The remaining checks ran through the existing acceptance harness, which removed the disposable stack.
- The new tests exercised the normal worker entry point with fictional evidence and a mocked Messages API. A rate limit retried into a single result. Malformed output ended the attempt with recorded usage, and an expired claim could write neither results nor metrics. The tests also covered all three property types, dark and repeated photos, a full 20-photo set, unreadable photos, zero photos, rejected references, and the attempt deadline.
- GitHub Actions verification is pending for the uncommitted changes. Phase 8.3 owns the end-to-end inspection check and live model verification.
