# Phase 6.4 · CI and end-to-end photo acceptance plus real S3 round trip

Verify the complete Phase 6 photo upload, verification, revision attachment, showcase gallery/story, and buyer/search photo rendering flow in Docker Compose + CI using a local S3 fixture, and verify a real S3 round trip separately against the shared Mumbai bucket.

[Phase 6](phase6.md) · [CI design](../../mvp/ci/cd/ci.md) · [Shared AWS development](../../../infra/runbooks/shared-aws-development.md)

## Progress

- [x] Add a lightweight deterministic local S3 HTTP fixture service in `project/compose.identity-test.yaml` (and `project/tests/fixtures/`) implementing presigned `PUT`, `HEAD`, and `GET` (including byte-range reads and `404` on missing objects) so the browser and `property-service` exercise real HTTP S3 transfers in Compose and GitHub Actions without AWS credentials.
- [x] Add `project/frontend/tests/photos-stack.spec.ts` running against the full local Compose stack:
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

Implementation **`9bcb039a5333ec9100ee1f644af67eec65ee683d`**. Final full local verification on **2026-11-29 (Asia/Colombo)** exited **0**. Frontend lint/build/typecheck passed; **14 standalone checks passed (22.3 s)**; original SQL fixture/assertions and Alembic **0001 (head)** passed on PostgreSQL 17 / `estateflow_property`; **51 Property tests passed (29.554 s)**; **9 Engagement tests passed (2.308 s)**; **8 Compose browser tests passed (1.2 min)**. Disposable containers/network were removed. Separate live S3 and pushed CI gates remain pending.

## Implementation decisions

- Previous gate: 6.3 implementation `eae1c79` / evidence `f426c36` passed the full local suite (51 Property / 9 Engagement / 14 standalone / 7 stack) and [CI](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46175711055) before 6.4 implementation began. Local final verification continues on **2026-11-29 (Asia/Colombo)**.
- `s3_fixture.py` is a memory-only, unprivileged Python HTTP fixture. It verifies actual SigV4 query/SDK signatures against fixture-only keys, implements conditional immutable PUT, HEAD, versioned GET/Range with ETag checks, missing-object errors and scoped CORS, and suppresses request logging so signed URLs stay out of logs. Compose explicitly supplies disposable fixture credentials, independent of developer AWS settings.
- `photo-samples.ts` produces deterministic valid RGB PNGs using Node's zlib and PNG CRCs. No remote assets, S3 objects or AWS credentials are used by ordinary browser acceptance.
- `photos-stack.spec.ts` drives the seller's normal UI for direct browser PUT, failed-transfer retry, spoofed-byte rejection, draft inclusion/order, captions, three independently ordered featured stories, preview and publish. Buyer checks load all seven detail images and the search cover (`naturalWidth > 0`), exercise desktop/mobile layouts, verify create-only PUT replay and unchanged published gallery/story after newer private edits, and deny seller inventory to the buyer.
- `s3_roundtrip.py` is an explicit separate command, never invoked by CI. It uses the `estateflow-dev` profile and real Mumbai S3 with Property's normal photo endpoints, a fictional local test actor, and disposable PostgreSQL. It checks a real localhost CORS preflight, signed PUT, Property HEAD/Range verification, signed GET SHA-256 and deletion of the test object/version. It prints anonymized outcomes only.

Exact full local gate:

```sh
# cwd: /home/sandaru/estateflow-phase04 (Ubuntu WSL Docker Engine + Compose)
export PATH=/home/sandaru/.nvm/versions/node/v24.22.3/bin:/usr/local/bin:/usr/bin:/bin
source /home/sandaru/.venvs/estateflow/bin/activate
python project/tests/integration/identity_acceptance.py
```

Separate live command, after the ordinary suite finishes and outside CI:

```sh
python -m project.tests.integration.s3_roundtrip
```

Required real bucket CORS rule for the upload UI (preserve any other authorized origin rules):

```json
[
  {
    "AllowedOrigins": ["http://localhost:3000"],
    "AllowedMethods": ["PUT", "GET", "HEAD"],
    "AllowedHeaders": ["Content-Type", "If-None-Match"],
    "ExposeHeaders": ["ETag", "x-amz-version-id"],
    "MaxAgeSeconds": 300
  }
]
```

Final results, exact implementation/evidence SHAs, CI links, screenshots and live S3 outcome follow verification. Phase 6 and the roadmap remain incomplete until all gates pass.

## Screenshot and retry evidence

All six generated screenshots were visually inspected: `photo-editor-1280.png`, `photo-editor-390.png`, `published-photos-1280.png`, `published-photos-390.png`, `photo-search-1280.png`, `photo-search-390.png`. They remain in ignored `project/frontend/test-results/phase06-review/` for local review. Desktop gallery uses two columns and alternating story rows; mobile stacks both. File controls, captions, story inputs and buttons fit their viewport. Every image has alt text and a positive `naturalWidth`; the document overflow assertions passed at both viewport sizes. Rejected and pending objects received no image URL or attachment control.

The first full 6.4 run passed static/backend/standalone and seven existing stack checks, and completed real fixture transfers, verification, preview, publication and image loading. Its final isolation assertion ran before the second showcase save completed. The test now waits for the stale-showcase banner after the new draft and the explicit showcase-save confirmation before reading the new gallery. The entire suite then passed on the final source; no application behavior was bypassed.
