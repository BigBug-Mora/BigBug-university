# Phase 6.3 · Seller photo manager, showcase story editor, and buyer photo UI

Build the seller photo uploader and revision attachment UI, showcase gallery and featured-story authoring controls, and buyer search cover-photo rendering in `project/frontend/`.

[Phase 6](phase6.md) · [Frontend spec](../../mvp/containers/frontend/frontend.md) · [UI design](../../mvp/containers/frontend/ui.md)

## Progress

- [x] Extend `project/frontend/src/server/property.ts` and `project/frontend/src/app/seller/workspace/actions.ts` with server actions for initiating S3 photo uploads (`POST /listings/{id}/photos/uploads`), verifying completed uploads (`POST /listings/{id}/photos/{photoId}/verify`), and listing photos (`GET /listings/{id}/photos`), keeping AWS credentials and service tokens strictly server-side.
- [x] Build a seller photo management section in `project/frontend/src/app/seller/workspace/[listingId]/`:
  - Allow selecting one or more JPEG/PNG/WebP files (`<= 10 MiB`), request an authorized presigned PUT URL per file with a stable `upload_action_id`, upload directly from the browser via `PUT` (tracking per-file `uploading`, `verifying`, `verified`, and `failed` states with explicit **Retry**), and call `verify` once transfer completes.
  - Display verified photos with previews and include/reorder controls wired into `Save draft` (`photo_ids`) so sellers explicitly attach and order verified photos on a draft revision (while unfinished/failed uploads remain excluded).
- [x] Extend `ShowcaseEditor` (`project/frontend/src/app/seller/workspace/[listingId]/showcase-editor.tsx`) and `ListingShowcase` / `preview/page.tsx`:
  - Let the seller choose which attached revision photos appear in `gallery_photos` (with display order and optional captions, first photo = cover) and select up to `3` distinct gallery photos for `featured_photos` with `title` and `body` write-ups.
  - Keep zero-photo listings working identically with `"No photos published yet"`, and render cover + alternating 3-photo story + 2-column gallery when photos are present.
- [x] Update `SearchResultCard` (`project/frontend/src/components/search/result-card.tsx` and `types.ts`) and `styles.css`:
  - Render `cover_photo.url` at a consistent aspect ratio (`aspect-[4/3]` / `object-cover`) at the top of search cards when present, while preserving the `"No photos published yet"` header when `cover_photo` is `null`.
- [x] Verify `npm --prefix project/frontend run lint`, `typecheck`, `build`, and standalone `test:e2e` pass with zero warnings/errors.

## Acceptance check

Verify frontend static checks and photo UI rendering locally.

| Scenario | Expected result |
| --- | --- |
| `lint`, `typecheck`, `build`, standalone `test:e2e` | All pass with zero warnings or errors; existing Phase 2–5 checks stay green. |
| Browser upload progress & failed upload isolation | Shows per-file status/error and **Retry**; failed or unverified upload never enters draft `photo_ids`. |
| Showcase gallery + featured story authoring | Seller sets gallery order, captions, and up to 3 featured stories; preview shows cover, alternating story rows, and bottom gallery. |
| Search card with and without `cover_photo` | Consistent card proportions on desktop (`1280×800`) and mobile (`390×844`) with zero horizontal overflow. |

## Implementation decisions and verification

- Previous gate: 6.2 implementation `a076447` / evidence `2e9783f` passed full local acceptance (51 Property / 9 Engagement / 14 standalone / 7 stack) and [CI](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46174751152) before frontend implementation began on 2026-11-28 (Asia/Colombo).
- `photo-transfer.ts` owns browser XMLHttpRequest PUT/progress/timeouts; `photo-manager.tsx` owns each selected file's stable action, verification, failure and retry. Files and signed URLs are not persisted in browser storage. A retry first verifies an ambiguously completed object; rejected bytes get a fresh action/key while a missing transfer keeps its action. Conditional PUT `412` proceeds to verification.
- Verified inventory images can be explicitly included/reordered in the existing Save draft form, preserving its fact edits in the same revision. Pending/rejected objects receive no preview URLs and are never selectable. Refresh inventory recovers server-backed upload states; file bytes must be selected again after a full page reload.
- `gallery-editor.tsx` owns gallery membership, ordering, captions and independent featured-story order/text, with a three-photo selection limit. Its state is submitted with showcase copy in the existing atomic operation. Only attached current-revision IDs are submitted after later draft changes.
- Existing `ListingShowcase` already owns cover/story/gallery presentation. Preview now passes the backend gallery and story through `previewView`; signed image URLs use unoptimized Next Image to avoid server image proxy caching. Search covers use a consistent 4:3 crop while null covers retain the original typographic no-photo header.

Full local command (WSL working copy `/home/sandaru/estateflow-phase04`):

```sh
export PATH=/home/sandaru/.nvm/versions/node/v24.22.3/bin:/usr/local/bin:/usr/bin:/bin
source /home/sandaru/.venvs/estateflow/bin/activate
python project/tests/integration/identity_acceptance.py
```

Implementation **`eae1c794ce79aa95a995841a9a4b03e003fccb07`**. Full runner exited **0** on **2026-11-28 (Asia/Colombo)**: frontend lint/build/typecheck passed with no warnings/errors; **14 standalone checks passed (22.8 s)**; SQL fixtures/assertions and Alembic **0001 (head)** passed on PostgreSQL 17; **51 Property tests passed (23.906 s)**; **9 Engagement tests passed (2.587 s)**; **7 Compose browser checks passed (56.6 s)**. Containers/network were removed. Existing zero-photo showcase and search workflows passed. Real HTTP photo workflow and viewport screenshots follow only in 6.4 with its deterministic S3 fixture; CI must pass on the pushed implementation/evidence before 6.4 begins.

CI gate: evidence head **`f426c365be91b58eb5e0cb3ef990cd830ffd875f`**, containing implementation **`eae1c794ce79aa95a995841a9a4b03e003fccb07`**, [passed GitHub Actions](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46175711055). The API confirmed `status=completed`, `conclusion=success` before 6.4 began.
