# Phase 6.3 · Seller photo manager, showcase story editor, and buyer photo UI

Build the seller photo uploader and revision attachment UI, showcase gallery and featured-story authoring controls, and buyer search cover-photo rendering in `project/frontend/`.

[Phase 6](phase6.md) · [Frontend spec](../../mvp/containers/frontend/frontend.md) · [UI design](../../mvp/containers/frontend/ui.md)

## Progress

- [ ] Extend `project/frontend/src/server/property.ts` and `project/frontend/src/app/seller/workspace/actions.ts` with server actions for initiating S3 photo uploads (`POST /listings/{id}/photos/uploads`), verifying completed uploads (`POST /listings/{id}/photos/{photoId}/verify`), and listing photos (`GET /listings/{id}/photos`), keeping AWS credentials and service tokens strictly server-side.
- [ ] Build a seller photo management section in `project/frontend/src/app/seller/workspace/[listingId]/`:
  - Allow selecting one or more JPEG/PNG/WebP files (`<= 10 MiB`), request an authorized presigned PUT URL per file with a stable `upload_action_id`, upload directly from the browser via `PUT` (tracking per-file `uploading`, `verifying`, `verified`, and `failed` states with explicit **Retry**), and call `verify` once transfer completes.
  - Display verified photos with previews and include/reorder controls wired into `Save draft` (`photo_ids`) so sellers explicitly attach and order verified photos on a draft revision (while unfinished/failed uploads remain excluded).
- [ ] Extend `ShowcaseEditor` (`project/frontend/src/app/seller/workspace/[listingId]/showcase-editor.tsx`) and `ListingShowcase` / `preview/page.tsx`:
  - Let the seller choose which attached revision photos appear in `gallery_photos` (with display order and optional captions, first photo = cover) and select up to `3` distinct gallery photos for `featured_photos` with `title` and `body` write-ups.
  - Keep zero-photo listings working identically with `"No photos published yet"`, and render cover + alternating 3-photo story + 2-column gallery when photos are present.
- [ ] Update `SearchResultCard` (`project/frontend/src/components/search/result-card.tsx` and `types.ts`) and `styles.css`:
  - Render `cover_photo.url` at a consistent aspect ratio (`aspect-[4/3]` / `object-cover`) at the top of search cards when present, while preserving the `"No photos published yet"` header when `cover_photo` is `null`.
- [ ] Verify `npm --prefix project/frontend run lint`, `typecheck`, `build`, and standalone `test:e2e` pass with zero warnings/errors.

## Acceptance check

Verify frontend static checks and photo UI rendering locally.

| Scenario | Expected result |
| --- | --- |
| `lint`, `typecheck`, `build`, standalone `test:e2e` | All pass with zero warnings or errors; existing Phase 2–5 checks stay green. |
| Browser upload progress & failed upload isolation | Shows per-file status/error and **Retry**; failed or unverified upload never enters draft `photo_ids`. |
| Showcase gallery + featured story authoring | Seller sets gallery order, captions, and up to 3 featured stories; preview shows cover, alternating story rows, and bottom gallery. |
| Search card with and without `cover_photo` | Consistent card proportions on desktop (`1280×800`) and mobile (`390×844`) with zero horizontal overflow. |
