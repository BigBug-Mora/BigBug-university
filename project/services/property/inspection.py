"""Read the minimum evidence for one authorized listing revision."""

from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request

from project.shared.inspection_context import (
    INSPECTION_ACCOUNT_HEADER, INSPECTION_CONTEXT_PATH, InspectionContext, InspectionFact,
    InspectionPhoto,
)

from .actor import NO_STORE, ActorAuthentication
from .database import owned_listing, transaction
from .storage import get_storage


COMMON_FIELDS = (
    "vehicle_access", "parking_spaces", "covered_parking_spaces", "has_mains_water",
    "has_electricity",
)
BUILDING_FIELDS = (
    "floor_area", "bedroom_count", "bathroom_count", "attached_bathroom_count",
    "separate_toilet_count", "construction_status", "year_built", "furnishing_status",
)
PLOT_FIELDS = ("land_area", "has_well_water", "has_garden", "has_boundary_wall")
FIELDS_BY_TYPE = {
    "house": BUILDING_FIELDS + PLOT_FIELDS + ("house_storey_count", "ground_floor_bedrooms"),
    "apartment": BUILDING_FIELDS + ("apartment_floor_no",),
    "land": PLOT_FIELDS,
}


def standard_facts(revision, *, additional_fields=()):
    result = {}
    for field in COMMON_FIELDS + FIELDS_BY_TYPE[revision["property_type"]] + additional_fields:
        value = revision[field]
        if value is None:
            result[field] = InspectionFact(state="unknown")
            continue
        evidence = revision["standard_fact_evidence"].get(field) or {}
        approximate = revision.get(f"{field}_approximate")
        result[field] = InspectionFact(
            state="known", value=str(value) if isinstance(value, Decimal) else value,
            source_kind="seller" if evidence.get("source_kind") == "seller" else None,
            unit=revision.get(f"{field}_unit"),
            approximate=evidence.get("approximate") if approximate is None else approximate,
        )
    return result


def road_width(db, listing_id, revision_id):
    row = db.execute(
        """SELECT f.evidence_state, f.number_value, f.source_kind, f.unit, f.approximate
           FROM property.revision_facts r JOIN property.fact_versions f ON f.id=r.fact_version_id
           WHERE r.listing_id=%s AND r.revision_id=%s AND r.fact_key='access_road_width'""",
        (listing_id, revision_id),
    ).fetchone()
    if row is None:
        return InspectionFact(state="unknown")
    return InspectionFact(
        state=row["evidence_state"],
        value=str(row["number_value"]) if row["number_value"] is not None else None,
        source_kind="seller" if row["source_kind"] == "seller" else None,
        unit=row["unit"], approximate=row["approximate"],
    )


def read_revision_facts(db, listing_id, revision_id):
    revision = db.execute(
        """SELECT property_type, standard_fact_evidence, vehicle_access, parking_spaces,
                  covered_parking_spaces, has_mains_water, has_electricity, floor_area,
                  floor_area_unit, floor_area_approximate, bedroom_count, bathroom_count,
                  attached_bathroom_count, separate_toilet_count, construction_status, year_built,
                  furnishing_status, land_area, land_area_unit, land_area_approximate,
                  has_well_water, has_garden, has_boundary_wall, house_storey_count,
                  ground_floor_bedrooms, apartment_floor_no
           FROM property.listing_revisions WHERE listing_id=%s AND id=%s""",
        (listing_id, revision_id),
    ).fetchone()
    if revision is None:
        raise HTTPException(404, "Revision unavailable", headers=NO_STORE)
    facts = standard_facts(revision)
    facts["access_road_width"] = road_width(db, listing_id, revision_id)
    return revision["property_type"], facts


def read_evidence(account_id, listing_id, revision_id):
    with transaction() as db:
        owned_listing(db, listing_id, account_id)
        property_type, facts = read_revision_facts(db, listing_id, revision_id)
        attachments = db.execute(
            """SELECT p.id, p.content_type, p.size_bytes, p.object_key, p.object_version, p.upload_status
               FROM property.revision_photos r JOIN property.photos p ON p.id=r.photo_id
               WHERE r.listing_id=%s AND r.revision_id=%s ORDER BY r.display_order""",
            (listing_id, revision_id),
        ).fetchall()

    photos = [InspectionPhoto(
        photo_id=row["id"], content_type=row["content_type"], size_bytes=row["size_bytes"],
        url=get_storage().read(row, internal=True) if row["upload_status"] == "verified" else None,
    ) for row in attachments]
    return InspectionContext(listing_id=listing_id, input_revision_id=revision_id,
                             property_type=property_type, facts=facts, photos=photos)


def inspection_routes(authentication: ActorAuthentication | None) -> APIRouter:
    router = APIRouter()

    @router.get(INSPECTION_CONTEXT_PATH)
    def inspection_context(listing_id: UUID, revision_id: UUID, request: Request) -> InspectionContext:
        if authentication is None:
            raise HTTPException(503, "Service unavailable", headers=NO_STORE)
        authentication.require_caller(request, {"inspection-worker"})
        accounts = request.headers.getlist(INSPECTION_ACCOUNT_HEADER)
        try:
            if len(accounts) != 1:
                raise ValueError
            account_id = UUID(accounts[0])
        except ValueError:
            raise HTTPException(422, "Check the inspection account.", headers=NO_STORE) from None
        return read_evidence(account_id, listing_id, revision_id)

    return router
