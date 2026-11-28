# Phase 6.4 · CI and end-to-end photo acceptance plus real S3 round trip

Verify the complete Phase 6 photo upload, verification, revision attachment, showcase gallery/story, and buyer/search photo rendering flow in Docker Compose + CI using a local S3 fixture, and verify a real S3 round trip separately against the shared Mumbai bucket.

[Phase 6](phase6.md) · [CI design](../../mvp/ci/cd/ci.md) · [Shared AWS development](../../../infra/runbooks/shared-aws-development.md)

## Progress

- [ ] Add a lightweight deterministic local S3 HTTP fixture service in `project/compose.identity-test.yaml` (and `project/tests/fixtures/`) implementing presigned `PUT`, `HEAD`, and `GET` (including byte-range reads and `404` on missing objects) so the browser and `property-service` exercise real HTTP S3 transfers in Compose and GitHub Actions without AWS credentials.
- [ ] Add `project/frontend/tests/photos-stack.spec.ts` running against the full local Compose stack:
  - Seller signs in, creates/saves a ready draft, uploads valid images via the UI (direct browser `PUT` to the presigned URL → `verify` → attach to draft revision), and sees them in `ShowcaseEditor` and `/preview`.
  - Simulate a failed/unfinished upload (aborted/missing PUT or spoofed non-image bytes) and verify it stays out of the draft revision and gallery, while retrying succeeds.
  - Seller builds a showcase gallery (with cover + captions + 2–3 featured story write-ups), previews, and publishes.
  - Buyer opens `/buyer/search` (sees `cover_photo` `<img>` loaded with `naturalWidth > 0`) and `/buyer/listings/{id}` (sees cover, alternating featured story, and bottom gallery all loaded cleanly).
  - Seller attaches a different photo order on a new unpublished draft revision; buyer reloads `/buyer/listings/{id}` and `/buyer/search` and confirms the published gallery and cover remain isolated until re-published.
  - Verify `1280×800` desktop and `390×844` mobile screenshots for overflow and accessibility.
- [ ] Run the full local acceptance suite (`python project/tests/integration/identity_acceptance.py`) and verify GitHub Actions CI passes.
- [ ] Document and run a **separate real S3 round-trip check** (outside CI) against `estateflow-dev-photos-bigbug-mumbai` in `ap-south-1` using the `estateflow-dev` profile (confirming bucket CORS for `http://localhost:3000`, presigned PUT upload via Property/S3, `HeadObject` + `Range` verification, presigned GET download matching SHA-256, and test object cleanup), recording anonymized results without credentials or signed URLs.
- [ ] Record exact commands, Git revisions, CI links, and S3 round-trip evidence in **Evidence** below before ticking Phase 6 in [roadmap.md](../roadmap.md).

## Acceptance check

1. Clean checkout starts disposable PostgreSQL 17 and the Compose stack with the deterministic identity and S3 fixtures.
2. All Property tests, Engagement tests, Frontend static checks, standalone checks, and Compose browser tests (including `photos-stack.spec.ts`) pass locally and in GitHub Actions CI.
3. Real S3 presigned upload → verify → presigned download round trip passes separately against `estateflow-dev-photos-bigbug-mumbai`.

## Evidence

*(To be recorded after verification runs.)*
