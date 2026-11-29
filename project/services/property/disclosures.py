"""Internal Property verification and protected resolution for Engagement private disclosures."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from .actor import NO_STORE, ActorAuthentication
from .database import owned_listing, transaction
from .private_details import KeyRing


REQUEST_KIND_DETAILS: dict[str, frozenset[str]] = {
    "phone": frozenset({"phone"}),
    "exact_location": frozenset({"written_address", "map_pin"}),
}


class VerifyGrantRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_kind: Literal["phone", "exact_location"]
    private_detail_ids: list[UUID] = Field(min_length=1, max_length=10)


class GrantRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    private_detail_id: UUID
    detail_kind: Literal["phone", "written_address", "map_pin"]


class ResolveGrantsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_kind: Literal["phone", "exact_location"]
    grants: list[GrantRef] = Field(min_length=1, max_length=10)


def _listing_summary(db, listing_id: UUID) -> dict | None:
    return db.execute(
        """SELECT l.id AS listing_id, r.property_type, r.district, r.town,
                  COALESCE(v.headline, s.headline) AS headline,
                  (cp.listing_id IS NOT NULL) AS published
           FROM property.listings l
           JOIN property.listing_revisions r ON r.id = l.current_draft_revision_id
           LEFT JOIN property.showcase_revisions s ON s.id = l.current_showcase_id
           LEFT JOIN property.current_publications cp ON cp.listing_id = l.id
           LEFT JOIN property.public_listings v ON v.listing_id = cp.listing_id
           WHERE l.id = %s""",
        (listing_id,),
    ).fetchone()


def disclosure_routes(authentication: ActorAuthentication | None) -> APIRouter:
    router = APIRouter(prefix="/internal/disclosures")

    def require_engagement(request: Request):
        if authentication is None:
            raise HTTPException(503, "Service unavailable", headers=NO_STORE)
        return authentication.require(request, {"engagement"})

    @router.get("/listings/{listing_id}/published")
    def published_summary(listing_id: UUID, request: Request, response: Response):
        require_engagement(request)
        with transaction() as db:
            row = db.execute(
                """SELECT v.listing_id, v.property_type, v.district, v.town, v.headline
                   FROM property.current_publications cp
                   JOIN property.public_listings v ON v.listing_id = cp.listing_id
                   WHERE cp.listing_id = %s""",
                (listing_id,),
            ).fetchone()
            if row is None:
                raise HTTPException(404, "Listing unavailable", headers=NO_STORE)
        response.headers.update(NO_STORE)
        return row

    @router.get("/seller-listings")
    def seller_listings(request: Request, response: Response):
        actor = require_engagement(request)
        with transaction() as db:
            rows = db.execute(
                """SELECT l.id AS listing_id, r.property_type, r.district, r.town,
                          COALESCE(v.headline, s.headline) AS headline,
                          (cp.listing_id IS NOT NULL) AS published
                   FROM property.listings l
                   JOIN property.listing_revisions r ON r.id = l.current_draft_revision_id
                   LEFT JOIN property.showcase_revisions s ON s.id = l.current_showcase_id
                   LEFT JOIN property.current_publications cp ON cp.listing_id = l.id
                   LEFT JOIN property.public_listings v ON v.listing_id = cp.listing_id
                   WHERE l.seller_account_id = %s
                   ORDER BY r.created_at DESC, l.id DESC""",
                (actor.account_id,),
            ).fetchall()
        response.headers.update(NO_STORE)
        return {"listings": rows}

    @router.get("/listings/{listing_id}/seller-details")
    def seller_details(listing_id: UUID, request: Request, response: Response):
        actor = require_engagement(request)
        with transaction() as db:
            owned_listing(db, listing_id, actor.account_id)
            summary = _listing_summary(db, listing_id)
            details = db.execute(
                """SELECT id, detail_kind, slot_no, updated_at, retired_at
                   FROM property.private_details
                   WHERE listing_id = %s
                   ORDER BY detail_kind, slot_no, updated_at""",
                (listing_id,),
            ).fetchall()
        response.headers.update(NO_STORE)
        return {"listing": summary, "details": details}

    @router.post("/listings/{listing_id}/verify-grant")
    def verify_grant(listing_id: UUID, command: VerifyGrantRequest, request: Request, response: Response):
        actor = require_engagement(request)
        unique_ids = list(dict.fromkeys(command.private_detail_ids))
        allowed_kinds = REQUEST_KIND_DETAILS[command.request_kind]
        with transaction() as db:
            owned_listing(db, listing_id, actor.account_id, lock=True)
            rows = db.execute(
                """SELECT id, detail_kind, slot_no, retired_at
                   FROM property.private_details
                   WHERE listing_id = %s AND id = ANY(%s)""",
                (listing_id, unique_ids),
            ).fetchall()
        by_id = {row["id"]: row for row in rows}
        verified = []
        for detail_id in unique_ids:
            row = by_id.get(detail_id)
            if row is None or row["detail_kind"] not in allowed_kinds:
                raise HTTPException(422, "Selected private details are unavailable for this request.", headers=NO_STORE)
            if row["retired_at"] is not None:
                raise HTTPException(409, "A selected private detail was removed. Refresh and choose active details.",
                                    headers=NO_STORE)
            verified.append({"id": row["id"], "detail_kind": row["detail_kind"], "slot_no": row["slot_no"]})
        response.headers.update(NO_STORE)
        return {"listing_id": listing_id, "request_kind": command.request_kind, "details": verified}

    @router.post("/listings/{listing_id}/resolve")
    def resolve_grants(listing_id: UUID, command: ResolveGrantsRequest, request: Request, response: Response):
        require_engagement(request)
        allowed_kinds = REQUEST_KIND_DETAILS[command.request_kind]
        deduped: list[GrantRef] = []
        seen: set[UUID] = set()
        for grant in command.grants:
            if grant.detail_kind not in allowed_kinds:
                raise HTTPException(422, "Granted detail kind does not match request kind.", headers=NO_STORE)
            if grant.private_detail_id not in seen:
                seen.add(grant.private_detail_id)
                deduped.append(grant)

        with transaction() as db:
            listing_row = _listing_summary(db, listing_id)
            if listing_row is None:
                raise HTTPException(404, "Listing unavailable", headers=NO_STORE)
            rows = db.execute(
                """SELECT id, detail_kind, slot_no, encrypted_value, encryption_key_ref, updated_at, retired_at
                   FROM property.private_details
                   WHERE listing_id = %s AND id = ANY(%s)""",
                (listing_id, [g.private_detail_id for g in deduped]),
            ).fetchall()

        by_id = {row["id"]: row for row in rows}
        keys = KeyRing() if any(by_id.get(g.private_detail_id, {}).get("retired_at") is None
                                and g.private_detail_id in by_id for g in deduped) else None
        items = []
        for grant in deduped:
            row = by_id.get(grant.private_detail_id)
            if row is None or row["detail_kind"] != grant.detail_kind:
                raise HTTPException(404, "Granted detail unavailable", headers=NO_STORE)
            if row["retired_at"] is not None:
                items.append({
                    "private_detail_id": row["id"],
                    "detail_kind": row["detail_kind"],
                    "slot_no": row["slot_no"],
                    "status": "unavailable",
                    "updated_at": row["updated_at"],
                    "retired_at": row["retired_at"],
                    "value": None,
                })
            else:
                assert keys is not None
                items.append({
                    "private_detail_id": row["id"],
                    "detail_kind": row["detail_kind"],
                    "slot_no": row["slot_no"],
                    "status": "active",
                    "updated_at": row["updated_at"],
                    "retired_at": None,
                    "value": keys.decrypt(row),
                })

        response.headers.update(NO_STORE)
        return {
            "listing_id": listing_id,
            "listing": listing_row,
            "request_kind": command.request_kind,
            "items": items,
        }

    return router
