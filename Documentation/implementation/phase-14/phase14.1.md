# Phase 14.1 · Property internal disclosure verification and resolution

[Phase 14](phase14.md) · [Property service](../../mvp/containers/property-service/property-service.md) · [Private disclosures contract](../../mvp/database/contracts.md#private-disclosures)

## Progress

- [x] Register `ESTATEFLOW_ENGAGEMENT_TO_PROPERTY_TOKEN` (`"engagement"`) in `project/services/property/app.py` while preserving existing `frontend`, `agent`, and `inspection-worker` caller checks.
- [x] Add `project/services/property/disclosures.py` with internal routes authenticated via `authentication.require(request, {"engagement"})` and `Cache-Control: no-store`:
  - `GET /internal/disclosures/listings/{listing_id}/published` — verify the listing is currently published in `property.current_publications` and return listing summary (`listing_id`, `property_type`, `district`, `town`, `headline`).
  - `GET /internal/disclosures/seller-listings` — return owned listings for the verified seller (`listing_id`, `property_type`, `district`, `town`, `headline`, `published`).
  - `GET /internal/disclosures/listings/{listing_id}/seller-details` — verify `owned_listing` and return listing summary plus `private_details` metadata (`id`, `detail_kind`, `slot_no`, `updated_at`, `retired_at`) without decrypted values.
  - `POST /internal/disclosures/listings/{listing_id}/verify-grant` — verify `owned_listing`, validate `request_kind` and non-empty unique `private_detail_ids`, and confirm every detail belongs to `listing_id`, matches the allowed `detail_kind` for `request_kind`, and has `retired_at IS NULL`.
  - `POST /internal/disclosures/listings/{listing_id}/resolve` — verify the acting buyer and resolve only the requested `(private_detail_id, detail_kind)` grants against `listing_id` and `request_kind`, decrypting active rows via `KeyRing` and returning `status: "unavailable"` with `value: None` for retired rows.
- [x] Add `project/services/property/tests/test_disclosure_internal.py` covering caller auth, published checks, ownership checks, grant validation (wrong listing, wrong kind, retired detail, empty selection), in-place edit reflection, and retirement/slot-reuse isolation.

## Acceptance check

Run `python -W error::ResourceWarning -m unittest discover -s project/services/property/tests -v` against disposable PostgreSQL 17 using `estateflow_property` and confirm all existing and new Property tests pass.

## Verification

- Passed all 59 tests (`python -W error::ResourceWarning -m unittest discover -s project/services/property/tests -v`) against PostgreSQL 17 with the `estateflow_property` runtime role.
