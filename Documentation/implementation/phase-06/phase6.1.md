# Phase 6.1 · Photo rules, S3 presigned transfers, and upload verification

Define image validation rules, extend `estateflow_property` grants, add `boto3` S3 presigned transfer and verification support in `project/services/property/`, and implement seller-owned upload initiation and verification routes.

[Phase 6](phase6.md) · [Property service](../../mvp/containers/property-service/property-service.md) · [Photos schema](../../mvp/database/schema.md#4-photos-and-editable-showcases)

## Progress

- [ ] Update `infra/aws/grant-property-runtime.sql` so `estateflow_property` has `SELECT, INSERT, UPDATE (object_version, content_type, size_bytes, upload_status, verified_at)` on `property.photos`, `SELECT, INSERT` on `property.revision_photos`, and `SELECT, INSERT` on `property.showcase_photos` and `property.showcase_featured_photos` (zero `DELETE` privileges and zero cross-schema grants).
- [ ] Add `boto3` to `project/services/property/requirements.txt` and configure S3 settings via environment variables (`ESTATEFLOW_S3_BUCKET`, `ESTATEFLOW_S3_REGION`, optional `ESTATEFLOW_S3_ENDPOINT_URL` for local S3 fixtures, optional `ESTATEFLOW_S3_PUBLIC_ENDPOINT_URL` for browser-facing presigned URLs, and URL TTL settings).
- [ ] Implement `project/services/property/storage.py` + `project/services/property/photos.py`:
  - Enforce file rules (`image/jpeg`, `image/png`, `image/webp`; `1 <= size_bytes <= 10_485_760`; magic-byte header validation for JPEG, PNG, and WebP RIFF/WEBP).
  - `POST /listings/{listing_id}/photos/uploads` — seller-owned (`owned_listing(..., lock=True)`), idempotent by `(listing_id, upload_action_id)`, validates declared `content_type`, `size_bytes`, and safe filename extension, generates `photo_id = uuid4()` and scoped key `listings/{listing_id}/photos/{photo_id}.{ext}`, inserts `property.photos` with `upload_status = 'pending'`, and returns `{ photo, upload_url, required_headers, expires_in }`.
  - `POST /listings/{listing_id}/photos/{photo_id}/verify` — seller-owned (`owned_listing(..., lock=True)`), idempotent when already `verified`, checks S3 `HeadObject` and `Range="bytes=0-31"` header bytes:
    - If valid, updates `upload_status = 'verified'`, `verified_at = now()`, `object_version`, `content_type`, `size_bytes` and returns the verified photo metadata.
    - If missing in S3, leaves `pending` (with `422` so the seller can finish or retry upload); if present in S3 but violates size, content-type, or image magic bytes, marks `upload_status = 'rejected'` and returns `422`.
  - `GET /listings/{listing_id}/photos` — seller-owned list of listing photos (showing `verified` and `pending`/`rejected` statuses so the seller UI can recover or retry).
- [ ] Wire `ESTATEFLOW_S3_*` settings in `project/compose.yaml` (preserving existing health-only and identity startup behavior when S3 is unconfigured for non-photo routes, while failing closed with `503` on photo routes if S3 config is missing).
- [ ] Add unit and PostgreSQL 17 integration tests in `project/services/property/tests/test_photos.py` using a mocked/stubbed S3 client covering valid JPEG/PNG/WebP uploads, magic-byte spoofing rejection, size/type enforcement, idempotent `upload_action_id` replay, unverified `pending`/`rejected` isolation, cross-account `404` / unauthenticated `401`, and `estateflow_property` privilege checks.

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
