# Phase 6.2 · Revision photo attachments, showcase galleries, and published reads

Wire verified photos into `property.revision_photos`, atomic `property.showcase_photos` + `property.showcase_featured_photos` writes, publication validation, and short-lived presigned read URLs across preview, published listings, and search.

[Phase 6](phase6.md) · [Phase 6.1](phase6.1.md) · [Showcase photos contract](../../mvp/database/contracts.md#showcase-photos) · [Property service](../../mvp/containers/property-service/property-service.md)

## Progress

- [x] Extend `Draft` (`models.py`) and `drafts.py` (`write`, `revision`) to support `photo_ids: list[UUID] | None = None`:
  - Omitting `photo_ids` preserves `parent_revision_id`'s `property.revision_photos` in order.
  - Supplying `photo_ids` (max `20`, no duplicates) validates every `photo_id` exists in `property.photos` for `listing_id` with `upload_status = 'verified'` (`422` if `pending`, `rejected`, missing, or owned by another listing), and inserts `property.revision_photos` with sequential `display_order` (`0..n-1`).
  - `drafts.revision()` returns `photos` (with short-lived presigned S3 GET URLs) ordered by `display_order`.
- [x] Extend `SaveShowcase` (`models.py`) and `publication.py` (`save_showcase`, `preview`, `publish`) for showcase galleries and featured stories:
  - Accept optional `gallery_photos: list[{ photo_id: UUID, caption?: str }]` and `featured_photos: list[{ photo_id: UUID, title: str, body: str }]` (defaulting cleanly to empty lists for zero-photo listings).
  - Validate no duplicate `photo_id`s, at most `3` featured photos, every featured `photo_id` exists in `gallery_photos`, non-empty `title`/`body` on featured items, and every gallery `photo_id` belongs to `property.revision_photos` of `source_revision_id` with `upload_status = 'verified'`.
  - Write `property.showcase_revisions`, `property.showcase_photos`, and `property.showcase_featured_photos` in **one PostgreSQL transaction**, preserving the last valid showcase on validation error.
  - On `publish`, re-verify that every photo in `showcase_photos` still exists in `property.photos` with `upload_status = 'verified'` (`422` otherwise).
- [x] Update `published.py` (`read`) and `search.py` (`search`) to populate short-lived presigned GET URLs (`url`) for `gallery_photos`, `featured_photos`, and `cover_photo` (first gallery photo in `display_order` from `property.showcase_photos`, or `null` when empty), reading strictly from `property.current_publications`'s `showcase_id`.
- [x] Extend `project/services/property/tests/test_photos.py` (and/or `test_publication.py`, `test_search.py`) to verify:
  - Pending/rejected photos cannot be attached to a revision or showcase (`422`).
  - Updating draft `photo_ids` creates a new revision and preserves the earlier revision's photo set.
  - Featured photos outside `gallery_photos` or `> 3` featured photos are rejected (`422`), and failed showcase saves leave the previous showcase intact.
  - Published listing and search `cover_photo` return the published showcase's own gallery/featured photos even after the seller attaches new photos or edits gallery order in a newer unpublished draft.

## Acceptance check

Run `python -W error::ResourceWarning -m unittest discover -s project/services/property/tests -v` against disposable PostgreSQL 17 with `estateflow_property`.

| Scenario | Expected result |
| --- | --- |
| Attach `pending` or `rejected` photo to revision | Returns `422`; revision is not created. |
| Attach verified photos to rev 2 and publish | Published listing returns `gallery_photos` + `featured_photos` with presigned URLs; search returns `cover_photo` with presigned URL. |
| Attach extra/different photos on rev 3 without publishing | Seller preview sees rev 3 photos; buyer published listing and search still return rev 2's published gallery and cover. |
| Featured photo not in gallery or > 3 featured photos | Returns `422` and leaves `current_showcase_id` unchanged. |

## Implementation decisions and verification

- Previous gate: implementation `17cc8fc` / evidence `0a6c4cc` passed the full local suite (47 Property / 9 Engagement / 14 standalone / 7 stack) and [CI](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46173827332) before 6.2 began on 2026-11-28 (Asia/Colombo).
- `media.py` owns attachment snapshots, gallery/story writes and safe URL projection. Database transactions and listing locks remain in the owning draft/showcase operation. No schema migration or broader database grants are needed.
- Omitted `photo_ids` preserves parent order; `[]` clears it. Explicit `null` is rejected to keep replacement intent unambiguous. All preserved and replacement attachments must still be verified. Publication rechecks the entire revision photo set, which includes every gallery member by schema foreign key.
- Gallery captions are limited to 500 characters; featured titles to 160 and bodies to 1000. Text remains plain seller-authored text; there is no unreliable punctuation-based sentence counter.
- Only verified rows receive read URLs, including in the seller upload inventory. Pending/rejected inventory metadata supports recovery without granting object reads. Empty galleries do not initialize S3, preserving earlier no-photo startup and test behavior.
- Search selects the cover from the exact published showcase inside its existing single-statement snapshot. Storage locators are removed after signing; draft, preview, detail and search reads remain `no-store`.

Full local command (WSL working copy `/home/sandaru/estateflow-phase04`):

```sh
export PATH=/home/sandaru/.nvm/versions/node/v24.22.3/bin:/usr/local/bin:/usr/bin:/bin
source /home/sandaru/.venvs/estateflow/bin/activate
python project/tests/integration/identity_acceptance.py
```

Implementation **`a0764479d0d3f40eecffb3125ec62e0ca777a6f8`**. Full runner exited **0** on **2026-11-28 (Asia/Colombo)**: frontend lint/build/typecheck passed; **14 standalone checks passed (24.1 s)**; original SQL fixtures/assertions and Alembic **0001 (head)** passed on PostgreSQL 17; **51 Property tests passed (26.760 s)**; **9 Engagement tests passed (3.053 s)**; **7 Compose browser checks passed (57.4 s)**. Disposable containers/network were removed. CI must pass on the pushed implementation/evidence before 6.3 begins.

CI gate: evidence head **`2e9783fde9226033e49a8e4f4488efdd5c981b91`**, containing implementation **`a0764479d0d3f40eecffb3125ec62e0ca777a6f8`**, [passed GitHub Actions](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46174751152) on 2026-11-28 (Asia/Colombo). The API confirmed `status=completed`, `conclusion=success` before 6.3 began.
