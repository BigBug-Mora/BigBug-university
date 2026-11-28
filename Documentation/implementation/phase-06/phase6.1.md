# Phase 6.1 · Photo rules, S3 presigned transfers, and upload verification

Define image validation rules, extend `estateflow_property` grants, add `boto3` S3 presigned transfer and verification support in `project/services/property/`, and implement seller-owned upload initiation and verification routes.

[Phase 6](phase6.md) · [Property service](../../mvp/containers/property-service/property-service.md) · [Photos schema](../../mvp/database/schema.md#4-photos-and-editable-showcases)

## Progress

- [x] Update `infra/aws/grant-property-runtime.sql` so `estateflow_property` has `SELECT, INSERT, UPDATE (object_version, content_type, size_bytes, upload_status, verified_at)` on `property.photos`, `SELECT, INSERT` on `property.revision_photos`, and `SELECT, INSERT` on `property.showcase_photos` and `property.showcase_featured_photos` (zero `DELETE` privileges and zero cross-schema grants).
- [x] Add `boto3` to `project/services/property/requirements.txt` and configure S3 settings via environment variables (`ESTATEFLOW_S3_BUCKET`, `ESTATEFLOW_S3_REGION`, optional `ESTATEFLOW_S3_ENDPOINT_URL` for local S3 fixtures, optional `ESTATEFLOW_S3_PUBLIC_ENDPOINT_URL` for browser-facing presigned URLs, and URL TTL settings).
- [x] Implement `project/services/property/storage.py` + `project/services/property/photos.py`:
  - Enforce file rules (`image/jpeg`, `image/png`, `image/webp`; `1 <= size_bytes <= 10_485_760`; magic-byte header validation for JPEG, PNG, and WebP RIFF/WEBP).
  - `POST /listings/{listing_id}/photos/uploads` — seller-owned (`owned_listing(..., lock=True)`), idempotent by `(listing_id, upload_action_id)`, validates declared `content_type`, `size_bytes`, and safe filename extension, generates `photo_id = uuid4()` and scoped key `listings/{listing_id}/photos/{photo_id}.{ext}`, inserts `property.photos` with `upload_status = 'pending'`, and returns `{ photo, upload_url, required_headers, expires_in }`.
  - `POST /listings/{listing_id}/photos/{photo_id}/verify` — seller-owned (`owned_listing(..., lock=True)`), idempotent when already `verified`, checks S3 `HeadObject` and `Range="bytes=0-31"` header bytes:
    - If valid, updates `upload_status = 'verified'`, `verified_at = now()`, `object_version`, `content_type`, `size_bytes` and returns the verified photo metadata.
    - If missing in S3, leaves `pending` (with `422` so the seller can finish or retry upload); if present in S3 but violates size, content-type, or image magic bytes, marks `upload_status = 'rejected'` and returns `422`.
  - `GET /listings/{listing_id}/photos` — seller-owned list of listing photos (showing `verified` and `pending`/`rejected` statuses so the seller UI can recover or retry).
- [x] Wire `ESTATEFLOW_S3_*` settings in `project/compose.yaml` (preserving existing health-only and identity startup behavior when S3 is unconfigured for non-photo routes, while failing closed with `503` on photo routes if S3 config is missing).
- [x] Add unit and PostgreSQL 17 integration tests in `project/services/property/tests/test_photos.py` using a mocked/stubbed S3 client covering valid JPEG/PNG/WebP uploads, magic-byte spoofing rejection, size/type enforcement, idempotent `upload_action_id` replay, unverified `pending`/`rejected` isolation, cross-account `404` / unauthenticated `401`, and `estateflow_property` privilege checks.

## Acceptance check

Run `python -W error::ResourceWarning -m unittest discover -s project/services/property/tests -v` against disposable PostgreSQL 17 with `estateflow_property`.

| Scenario | Expected result |
| --- | --- |
| Initiate upload with allowed MIME + size | Creates `pending` row, issues scoped presigned PUT URL, and replays idempotently on duplicate `upload_action_id`. |
| Initiate upload with disallowed type or `> 10 MiB` | Returns `422` without inserting `property.photos`. |
| Verify missing S3 object | Returns `422` without marking `verified`. |
| Verify spoofed/corrupt header bytes | Marks row `rejected` and returns `422`. |
| Verify valid uploaded image | Marks row `verified` with `object_version`, `size_bytes`, `content_type`, `verified_at` and replays idempotently. |
| Cross-account or unauthenticated photo call | Returns `404` (other seller) or `401` (unauthenticated). |

## Implementation decisions

- Planning prerequisite: `894d74e2f0678fb23dbf42a9f5a8f30f60b07dcb` was pushed to `main`; [planning CI passed](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46172629943) before 6.1 implementation began on 2026-11-28 (Asia/Colombo).
- Presigned PUTs require signed `If-None-Match: *` as well as the declared `Content-Type`. This prevents a still-valid upload URL from replacing an already verified/published object. A rejected object requires a new upload action/key. A missing PUT can retry the original action; an ambiguous successful PUT can proceed directly to verification. Real bucket CORS must allow both headers.
- Verification requires exact agreement with the declared size and MIME, allowed image magic bytes, and an ETag-matched Range read pinned to `VersionId` when available. Store that version for subsequent reads. Application-issued uploads are create-only even on an unversioned fixture.
- Return `422` only after committing a rejected upload's state. Missing objects remain pending; transient/permission/storage failures return a redacted `503` without rejecting the image. Object keys, SDK exception messages and signed URLs are never logged.
- S3 configuration is lazy; existing non-photo routes and health startup do not require AWS settings. Upload/read TTLs default to 300 seconds and must be in `1..900`. Separate internal and browser endpoints are signed independently rather than rewriting signed URLs.

## Local verification evidence

The full gate runs in the existing Ubuntu WSL copy `/home/sandaru/estateflow-phase04`, with disposable PostgreSQL 17 and the scoped runtime role. Command order:

```sh
export PATH=/home/sandaru/.nvm/versions/node/v24.22.3/bin:/usr/local/bin:/usr/bin:/bin
source /home/sandaru/.venvs/estateflow/bin/activate
python -m pip install -r project/services/property/requirements.txt -r project/services/property/tests/requirements.txt
python project/tests/integration/identity_acceptance.py
```

Implementation: `17cc8fcb580e7f9b49c91dd3dbbbeaaa09ef352c`. Full runner exited **0** on **2026-11-28 (Asia/Colombo)**. Frontend lint, build and typecheck passed; **14 standalone checks passed (24.1 s)**; Alembic **0001 (head)** and the original SQL fixture/assertions passed; **47 Property tests passed (22.108 s)** under PostgreSQL 17 / `estateflow_property`; **9 Engagement tests passed (2.381 s)**; **7 Compose browser tests passed (57.4 s)**. The runner removed its disposable containers/network. Existing Phase 1–5 tests and no-photo/no-store behavior remain green. CI must pass on the pushed implementation/evidence before 6.2 begins.

CI gate: evidence head **`0a6c4cc7a09a115d786a3f186a4c615ce5c3ed6f`**, containing implementation **`17cc8fcb580e7f9b49c91dd3dbbbeaaa09ef352c`**, [passed GitHub Actions](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46173827332) on 2026-11-28 (Asia/Colombo). The API confirmed `status=completed`, `conclusion=success` before 6.2 began.
