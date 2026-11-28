# Phase 6 · Photos and galleries

Define photo file rules, implement authorized direct-to-S3 transfers and upload verification in Property service, attach verified photos to draft revisions, store showcase galleries and up-to-three-photo featured stories atomically, render real photos on preview, published listing, and search cards, and verify a real S3 round trip separately from CI. [Roadmap](../roadmap.md) · [Repository layout](../repository-layout.md) · [Phase 5 handoff](../phase-05/phase5.md#downstream-handoff)

## Progress and order

- [x] [6.1 · Photo rules, S3 presigned transfers, and upload verification](phase6.1.md). Extend `estateflow_property` grants, define allowed image types and size limits, implement `boto3` S3 presigned upload/read adapters (with a deterministic local S3 fixture for offline/CI tests), and add seller-owned upload-initiation and verification endpoints.
- [x] [6.2 · Revision photo attachments, showcase galleries, and published reads](phase6.2.md). Attach verified photos to `property.revision_photos`, save `property.showcase_photos` and `property.showcase_featured_photos` atomically in `SaveShowcase`, enforce `Publish` verified-media checks, and return short-lived presigned read URLs on preview, published listing, and search (`cover_photo`).
- [x] [6.3 · Seller photo manager, showcase story editor, and buyer photo UI](phase6.3.md). Add direct-browser S3 upload with per-file progress/retry and metadata verification in `/seller/workspace/[listingId]`, add gallery/caption/featured-story authoring in `ShowcaseEditor`, and render `cover_photo` thumbnails on `/buyer/search` cards alongside existing `ListingShowcase` photo rendering.
- [x] [6.4 · CI and end-to-end photo acceptance plus real S3 round trip](phase6.4.md). Add `project/frontend/tests/photos-stack.spec.ts` exercising browser upload → verify → draft attach → showcase gallery + featured story → publish → buyer/search rendering with a local S3 fixture in Compose/CI, and separately verify a real S3 round trip against the shared Mumbai bucket (`estateflow-dev-photos-bigbug-mumbai`).

## Scope and ownership

| Owner | Deliverable |
| --- | --- |
| Property | Owns `property.photos`, `property.revision_photos`, `property.showcase_photos`, and `property.showcase_featured_photos`. Enforces file rules, authorizes scoped S3 uploads/reads, verifies uploaded bytes via S3 `HeadObject` + image header inspection, binds revision attachments to verified photos only, saves showcase gallery + featured story atomically, and issues short-lived read URLs for authorized preview/published/search responses. |
| Frontend | Owns direct browser-to-S3 PUT upload progress/failure/retry state, verification handoff, draft photo ordering, showcase gallery & featured story inputs, and `cover_photo` rendering in buyer search cards while preserving the Phase 04 no-photo fallback when a listing has zero photos. |
| AWS grants / Infrastructure / CI | Extends `infra/aws/grant-property-runtime.sql` for `property.photos`, `property.revision_photos`, `property.showcase_photos`, and `property.showcase_featured_photos`, configures `boto3` + local S3 test fixture in Compose/CI, and documents + executes the separate real S3 round-trip check. |

Use the existing PostgreSQL 17 schema (`0001_initial_schema.sql`), Phase 3 draft revisions, Phase 4 showcase/publish pipeline, and Phase 5 search cards. AI photo inspection belongs to Phase 08 and AI showcase photo selection belongs to Phase 09.

[Property service spec](../../mvp/containers/property-service/property-service.md) · [Showcase photos contract](../../mvp/database/contracts.md#showcase-photos) · [Frontend spec](../../mvp/containers/frontend/frontend.md) · [UI design](../../mvp/containers/frontend/ui.md) · [CI design](../../mvp/ci/cd/ci.md)

## Phase acceptance

1. An authenticated seller can request an authorized upload, upload a valid image directly to the presigned S3 target, verify it, and attach it in display order to the intended draft revision.
2. Unfinished (`pending`) or `rejected` uploads (wrong MIME type, oversized, corrupt/non-image header, or missing S3 object) cannot appear on any revision or showcase gallery.
3. Saving a showcase writes `showcase_revisions`, `showcase_photos`, and `showcase_featured_photos` (up to 3 distinct gallery photos in story order) in one transaction, with the first gallery photo acting as cover.
4. Publishing freezes the published showcase's own gallery and featured photos: later draft photo edits or new uploads stay out of the published listing and search `cover_photo` until the updated `(revision, showcase)` pair is explicitly published.
5. An unauthorized user cannot request upload URLs, verify, attach, or read draft-only photo URLs for another seller's listing, and a separate real S3 round trip against `estateflow-dev-photos-bigbug-mumbai` succeeds outside CI.

## Decisions and open questions

- **Sequential prerequisite:** Planning commit `894d74e2f0678fb23dbf42a9f5a8f30f60b07dcb` was pushed to `main` and [CI passed](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46172629943) before 6.1 began (2026-11-28, Asia/Colombo). Each subsequent subphase remains gated on its predecessor's full local acceptance and successful pushed CI.
- **Immutable upload bytes (6.1):** Sign `If-None-Match: *` on browser PUTs to prevent reuse of an upload URL from overwriting verified bytes. Missing uploads can retry their action; rejected existing objects need a new action/key. Bucket CORS must allow `Content-Type` and `If-None-Match`. Verification compares exact declared metadata and pins its Range read to the HEAD ETag/version.

- **File rules (confirmed for Phase 06):** Allow `image/jpeg`, `image/png`, and `image/webp`; enforce size `1 byte <= size_bytes <= 10 MiB` (`10_485_760` bytes) and at most `20` verified photos attached per draft revision. On verification, inspect both S3 `HeadObject` metadata (`ContentLength`, `ContentType`, `ETag`/`VersionId`) and magic-byte header bytes (`Range="bytes=0-31"`) so spoofed `Content-Type` headers are marked `rejected`.
- **Direct browser upload & local S3 fixture for CI:** The browser receives a presigned S3 `PUT` URL from Frontend (server-proxied initiation from Property) and uploads directly to S3, then calls Property's `verify` endpoint before attaching the photo to a revision. For deterministic CI and Compose runs without AWS credentials (`ci.md`), run a lightweight local S3 HTTP fixture container in `compose.identity-test.yaml` implementing presigned `PUT`/`GET`/`HEAD` against `ESTATEFLOW_S3_ENDPOINT_URL` / `ESTATEFLOW_S3_PUBLIC_ENDPOINT_URL` (separate internal service origin vs browser-reachable origin).
- **Revision photo replacement semantics:** Mirror the Phase 3 `access_road_width` rule on `Draft`: omitting `photo_ids` preserves the parent revision's `revision_photos`, while supplying `photo_ids` (including `[]`) replaces the attachment list in that exact display order on the new revision after verifying all IDs belong to `listing_id` and have `upload_status = 'verified'`.
- **S3 bucket CORS for browser direct PUT:** For real shared AWS S3 uploads from `http://localhost:3000`, the S3 bucket requires a scoped CORS rule permitting `PUT` from the frontend origin; document the exact CORS configuration and verify it during the separate real S3 round trip (`6.4`).

## Downstream handoff

Phase 08 (Property Inspector Agent) reads verified `revision_photos` and short-lived authorized S3 URLs/objects for a specific listing revision. Phase 09 (Property Showcase Creator Agent) chooses gallery order, captions, and up to 3 featured photo stories using the exact same `showcase_photos` and `showcase_featured_photos` transaction. Phase 17 configures the final hosted origin in the S3 bucket CORS policy.

## Completion evidence

Completed sequentially on **2026-11-28–29 (Asia/Colombo)**. Planning commit `894d74e` [passed CI](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46172629943) before implementation. Each subphase passed full local acceptance and pushed CI before its successor began.

| Subphase | Implementation / evidence | Property / Engagement / standalone / Compose | CI |
| --- | --- | --- | --- |
| 6.1 | `17cc8fc` / `0a6c4cc` | 47 / 9 / 14 / 7 | [Passed 2026-11-28](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46173827332) |
| 6.2 | `a076447` / `2e9783f` | 51 / 9 / 14 / 7 | [Passed 2026-11-28](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46174751152) |
| 6.3 | `eae1c79` / `f426c36` | 51 / 9 / 14 / 7 | [Passed 2026-11-28](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46175711055) |
| 6.4 | `9bcb039` / `a33c206`; live harness/CORS `7e0ec7d` | 51 / 9 / 14 / 8 | [Passed 2026-11-29](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46177171349) |

Every local gate ran `python project/tests/integration/identity_acceptance.py` using Ubuntu WSL Docker Engine + Compose, including frontend lint/build/typecheck, standalone OIDC/navigation, disposable PostgreSQL 17 migration/role/fixture checks, Property/Engagement suites and full-stack browser checks. Six desktop/mobile photo screenshots were visually reviewed without overflow; rendered images had positive `naturalWidth`. Full commands, test timings and full Git SHAs are recorded in the individual subphase plans and [6.4 closeout](phase6.4.md#sequential-closeout).

**Separate live S3 passed on 2026-11-29**, outside CI, against the requested Mumbai bucket/profile: localhost CORS preflight → Property presigned PUT → HEAD/ETag/version-pinned Range verification → presigned GET with matching SHA-256 (**68 bytes**) → object/version deletion with subsequent HEAD confirming absence. The initially missing CORS rule was applied with existing profile permissions using `infra/aws/property-photos-cors.json`, then rechecked. No owner console step, IAM change, credential or signed-URL disclosure was required. The local profile needed the optional `botocore[crt]==1.44.13` dependency. Disposable database resources were removed. [Exact anonymized evidence](phase6.4.md#separate-real-s3-round-trip-result)

Phase 6 and the roadmap are ticked only after the local, pushed-CI and live-S3 gates passed. The final completion update is pushed separately, with its newly triggered final CI checked before handoff and linked in the final reply.
