# Phase 8.2 · Inspector workflow and provider adapter

[Phase 8](phase8.md) · [Inspector review and output](../../mvp/containers/agent-worker/property-inspector-agent.md#review) · [Agent guardrails](../../mvp/containers/agent-api/agent-api.md#guardrails-and-operations)

## Work

- [ ] Register the inspection handler behind the existing Agent executor registry. Keep the Anthropic client reusable in the Agent image and its credentials on the worker. Coordinate evidence loading, review, and validation with a small LangGraph workflow. Check the job lease around external work and set an overall deadline below the worker soft timeout. Keep provider retries under the existing durable attempt policy.
- [ ] Add deterministic checks for absent applicable facts and zero photos. Validate and bound image decoding, dimensions, per-request bytes, and overall model work for the existing attachment limit. Strip image metadata before sending image bytes. Track reviewed and unreadable photo IDs. Distinguish confirmed missing views from views that could not be assessed because an image was unavailable.
- [ ] Validate typed findings with category, photo or field references where applicable, observation, uncertainty, and suggested action. Bind references to the supplied evidence. Treat listing and image content as untrusted. A photo can support an observation about access and cannot establish width, legal access, boundaries, ownership, or permissions. Use safe failure codes and record permitted model latency and usage.
- [ ] Return the validated result with its source revision through the existing fenced completion path. Retry temporary storage or provider failures. Report a missing or undecodable attached object against its photo ID. Stop on invalid job inputs or malformed model output. Record only the resolved model ID, token counts, and provider latency in the existing run fields under the claim fence. Preserve the deterministic executor for existing job smoke tests.

## Result contract

Within `validated_output`, version 1 carries `schema_version`, `input_revision_id`, `reviewed_photo_ids`, `unavailable_photo_ids`, and `findings`. Each finding contains a category, associated photo IDs or field key where applicable, an observation, uncertainty, and a suggested action. Photo IDs must come from the inspected revision. Visual observations require reviewed photo IDs, and unavailable attachments get their own processing findings. Keep model output within the existing result size limit. Phase 09 checks the job kind, successful status, output version, and exact source revision before using findings.

## Acceptance

Run the Agent suite through the disposable acceptance runner with a mocked Anthropic boundary. Check dark and repeated images, type-specific gaps across houses, apartments, and land, unavailable images, zero-photo findings, and missing road width. Assert that wrong photo IDs, unsupported field references, and malformed output fail validation. Verify transient and permanent failure paths through the normal worker entry point.
