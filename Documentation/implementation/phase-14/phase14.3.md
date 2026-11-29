# Phase 14.3 · Frontend buyer and seller disclosure UI and chat integration

[Phase 14](phase14.md) · [Frontend spec](../../mvp/containers/frontend/frontend.md) · [UI spec](../../mvp/containers/frontend/ui.md)

## Progress

- [x] Update `project/frontend/src/lib/search-navigation.ts` and `project/frontend/src/server/destinations.ts` to support and validate `/buyer/listings/[listingId]/disclosures/[requestId]` (with optional `?search=...` context) for sign-in return and Back to Search / Back to listing / Property Chat links.
- [x] Add `project/frontend/src/server/disclosures.ts` for authenticated server-side Engagement calls (`cache: "no-store"`), plus `project/frontend/src/app/api/buyer/listings/[listingId]/disclosures/route.ts` so both the listing page and Property Chat use the exact same request endpoint.
- [x] Add buyer request controls (`project/frontend/src/components/disclosures/buyer-disclosure-panel.tsx`) on `project/frontend/src/app/buyer/listings/[listingId]/page.tsx` with separate **Request phone number** and **Request exact location** buttons, retry-safe `action_id` state, status summaries, and links to `/buyer/listings/[listingId]/disclosures/[requestId]`.
- [x] Integrate the same request flow into `project/frontend/src/components/chat/property-chat.tsx` and `project/frontend/src/app/buyer/listings/[listingId]/chat/page.tsx`:
  - `request_phone` and `request_exact_location` reply action cards invoke `/api/buyer/listings/[listingId]/disclosures` and append the resulting persisted `disclosure_status` notice.
  - Persisted `disclosure_status` messages render status notices with direct links to `/buyer/listings/[listingId]/disclosures/[requestId]` for the specific request.
- [x] Add `project/frontend/src/app/buyer/listings/[listingId]/disclosures/[requestId]/page.tsx` to display `pending`, `declined`, or `granted` private details (active values or retired unavailable state) only for the granted buyer, plus a new-request button when declined or when a granted detail is unavailable.
- [x] Add seller disclosure review and selective grant UI on `project/frontend/src/app/seller/workspace/page.tsx` and `project/frontend/src/app/seller/workspace/[listingId]/page.tsx` (`disclosures.tsx` + actions in `project/frontend/src/app/seller/workspace/actions.ts`).

## Acceptance check

Run `npm run lint`, `npm run build`, `npm run typecheck`, and standalone `npm run test:e2e` in `project/frontend` and confirm zero errors or warnings.

## Verification

- `npm run lint`, `npm run typecheck`, `npm run build`, and standalone `npm run test:e2e` (14 passed) succeeded with 0 warnings/errors in `project/frontend`.
