# Phase 8.3 · Durable acceptance and live model verification

[Phase 8](phase8.md) · [CI design](../../mvp/ci/cd/ci.md#github-actions-workflow) · [Model configuration](../../mvp/teach-stack/tech-stack.md#1-technology-stack)

## Work

- [x] Extend the Compose acceptance harness with a mocked provider and fictional listings and photos. Submit an authenticated inspection through `POST /jobs` and poll the seller-scoped result through `GET /jobs/{job_id}`.
- [x] Cover dark entrance plus unknown road width, no attached photos, and an attached object that cannot be read. Change a revision and photo set while an earlier job is pending, then verify the result remains linked to its original revision. Replay submission and delivery, verify one durable result, and check the listing and publication remain intact.
- [x] Run a separate live smoke using server-side project credentials and the configured Anthropic model. Send one text request and one representative fictional dark entrance photo through the shared adapter. Verify successful responses and a validated image finding grounded in the photo. Record model ID, outcome, latency, and usage with safe identifiers.
- [x] Record the GitHub Actions acceptance run for the Phase 8.3 changes after the owner commits them.

## Acceptance

Run `python project/tests/integration/identity_acceptance.py` and capture the corresponding GitHub Actions result. CI uses only the mocked provider. Verify that another seller cannot retrieve the inspection and that previous job resilience tests still pass. Record the separate live model check before enabling live execution. If the project credential or provider is unavailable, record the blocker and leave the live-gate checkbox open.

## Verification setup

- The disposable `ci-inspection` scope uses a real Celery worker and the production `inspection` executor. Its startup fixture replaces the Anthropic HTTP transport with a deterministic in-process response. The worker still loads and normalizes the revision's authorized photos. The regular Compose tests retain their deterministic worker and separate scope.
- The acceptance test queues the published revision before saving a newer draft. It checks the original finding and photo IDs, submits the newer revision with an unavailable object version, and verifies access with a second seller. A later job on the same queue gives the single-slot worker time to consume the redelivered message before the test checks the attempt and result counts.
- Run the separate live check with the project `ANTHROPIC_API_KEY` set in the local environment and optional `ESTATEFLOW_INSPECTION_MODEL_ID`. `python -m project.tests.integration.inspection_live_smoke` uses a generated fictional entrance scene and prints safe telemetry. It uses the production adapter and validates the image through the same classification and finding code as the worker.

## Live verification

Both requests passed on 2026-11-29 with `claude-haiku-5-5`. The image response identified the entrance and generated a validated darkness finding for the supplied photo ID.

| Check | Outcome | Provider latency | Input tokens | Output tokens |
| --- | --- | ---: | ---: | ---: |
| Text | Passed | 2,393 ms | 237 | 9 |
| Fictional dark entrance | Passed | 2,833 ms | 1,340 | 269 |

Before deployment, verify the [Agent runtime grants](../../../infra/aws/grant-agent-runtime.sql) on the target database. The disposable stack applies these grants during setup.

## Local and CI verification

- Local acceptance passed on 2026-11-29 using `python project/tests/integration/identity_acceptance.py`. The run passed frontend lint, build, and type checks, database migrations and role assertions, 54 Property tests, 9 Engagement tests, 39 Agent tests, 3 Compose job checks, 14 standalone browser checks, and 8 Compose browser checks.
- On Windows, the acceptance harness ran the POSIX Celery tests inside the Linux Agent image and built the shared image once for Docker Desktop. The harness removed the disposable stack after verification.
- The Inspector returned the older revision's dark photo and missing width findings after a draft edit. The run verified known width on the newer revision, unavailable photo coverage, zero-photo findings without model use, seller isolation, a single durable result after replay, and preservation of the draft and publication.
- GitHub Actions run #46 passed on pull request #9 on 2026-11-29. The `EstateFlow CI` job, `Database, identity, listings, photos and durable jobs acceptance`, succeeded, including the Phase 8.3 mocked-provider acceptance. [Pull request #9](https://github.com/BigBug-Mora/BigBug-university/pull/9).
- CI uses the mocked provider; the separate live text and image verification is recorded above. Live worker enablement remains an explicit runtime configuration decision. Verify the Agent runtime grants on the target database before deployment.
- GitHub Actions `EstateFlow CI` passed on PR #11 ([run 46233069111](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46233069111)) and on `main` ([run 46234025877](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46234025877)). Phase 8.3 is complete.
