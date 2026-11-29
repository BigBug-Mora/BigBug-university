# Phase 8.3 · Durable acceptance and live model verification

[Phase 8](phase8.md) · [CI design](../../mvp/ci/cd/ci.md#github-actions-workflow) · [Model configuration](../../mvp/teach-stack/tech-stack.md#1-technology-stack)

## Work

- [ ] Extend the Compose acceptance harness with a mocked provider and fictional listings and photos. Submit an authenticated inspection through `POST /jobs` and poll the seller-scoped result through `GET /jobs/{job_id}`.
- [ ] Cover dark entrance plus unknown road width, no attached photos, and an attached object that cannot be read. Change a revision and photo set while an earlier job is pending, then verify the result remains linked to its original revision. Replay submission and delivery, verify one durable result, and check the listing and publication remain intact.
- [ ] Run a separate live smoke using server-side project credentials and the configured Anthropic model. Send one text request and one representative fictional dark entrance photo through the shared adapter. Verify successful responses and a validated image finding grounded in the photo. Record model ID, outcome, latency, and usage with safe identifiers.

## Acceptance

Run `python project/tests/integration/identity_acceptance.py` and capture the corresponding GitHub Actions result. CI uses only the mocked provider. Verify that another seller cannot retrieve the inspection and that previous job resilience tests still pass. Record the separate live model check before enabling live execution. If the project credential or provider is unavailable, record the blocker and leave the live-gate checkbox open.
