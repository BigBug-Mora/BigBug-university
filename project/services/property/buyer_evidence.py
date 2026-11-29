"""Project buyer-visible facts for one currently published listing."""

from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from psycopg import sql

from project.shared.chat_evidence import (
    BUYER_EVIDENCE_PATH, BuyerFact, BuyerListingEvidence, CatalogFact,
)

from .actor import NO_STORE, ActorAuthentication
from .database import transaction
from .publication_facts import DEDICATED_FIELDS, field_value


COMMON_DEDICATED = (
    "land_area", "vehicle_access", "parking_spaces", "covered_parking_spaces",
    "has_mains_water", "has_well_water", "has_electricity", "has_garden",
    "has_boundary_wall", "construction_status", "price_negotiable",
)
BUILDING_DEDICATED = (
    "floor_area", "bedroom_count", "bathroom_count", "attached_bathroom_count",
    "separate_toilet_count", "ground_floor_bedrooms", "year_built", "furnishing_status",
)
DEDICATED_BY_TYPE = {
    "house": COMMON_DEDICATED + BUILDING_DEDICATED + ("house_storey_count",),
    "apartment": COMMON_DEDICATED + BUILDING_DEDICATED + ("apartment_floor_no",),
    "land": COMMON_DEDICATED,
}
DEDICATED_META = {
    "land_area": ("Land area", "number"),
    "floor_area": ("Floor area", "number"),
    "bedroom_count": ("Number of bedrooms", "number"),
    "bathroom_count": ("Number of bathrooms", "number"),
    "attached_bathroom_count": ("Attached bathrooms", "number"),
    "separate_toilet_count": ("Separate toilets", "number"),
    "house_storey_count": ("Number of storeys", "number"),
    "apartment_floor_no": ("Apartment floor number", "number"),
    "ground_floor_bedrooms": ("Ground floor bedrooms", "number"),
    "parking_spaces": ("Parking spaces", "number"),
    "covered_parking_spaces": ("Number of covered parking spaces", "number"),
    "vehicle_access": ("Vehicle access", "boolean"),
    "construction_status": ("Construction status", "text"),
    "year_built": ("Year built", "number"),
    "furnishing_status": ("Furnishing status", "text"),
    "has_mains_water": ("Mains water", "boolean"),
    "has_well_water": ("Well water", "boolean"),
    "has_electricity": ("Electricity", "boolean"),
    "has_garden": ("Garden", "boolean"),
    "has_boundary_wall": ("Boundary wall", "boolean"),
    "price_negotiable": ("Price negotiable", "boolean"),
}
REVISION_COLUMNS = (
    "id", "property_type", "district", "town", "price_basis", "entered_price", "currency",
    "price_area_unit", "price_negotiable", "land_area", "land_area_unit", "land_area_approximate",
    "floor_area", "floor_area_unit", "floor_area_approximate", "bedroom_count", "bathroom_count",
    "attached_bathroom_count", "separate_toilet_count", "house_storey_count", "apartment_floor_no",
    "ground_floor_bedrooms", "parking_spaces", "covered_parking_spaces", "vehicle_access",
    "construction_status", "year_built", "furnishing_status", "has_mains_water", "has_well_water",
    "has_electricity", "has_garden", "has_boundary_wall", "standard_fact_evidence",
)


def _scalar(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    return None if value is None else str(value)


def _dedicated_fact(key: str, revision: dict) -> BuyerFact:
    display_name, value_kind = DEDICATED_META[key]
    value, evidence = field_value(revision, key)
    if value is None:
        return BuyerFact(
            fact_key=key, display_name=display_name, value_kind=value_kind,
            storage_kind="dedicated", state="unknown",
        )
    col_approx = revision.get(f"{key}_approximate")
    approximate = evidence.get("approximate") if col_approx is None else col_approx
    return BuyerFact(
        fact_key=key,
        display_name=display_name,
        value_kind=value_kind,
        storage_kind="dedicated",
        state="known",
        value=_scalar(value),
        unit=revision.get(f"{key}_unit"),
        approximate=approximate if isinstance(approximate, bool) else None,
        source_kind=evidence.get("source_kind"),
        qualifier=evidence.get("qualifier"),
        certainty=evidence.get("certainty"),
    )


def _versioned_fact(row: dict) -> BuyerFact:
    if row["evidence_state"] != "known":
        raw = None
    elif row["value_kind"] == "number":
        raw = _scalar(row["number_value"])
    elif row["value_kind"] == "boolean":
        raw = row["boolean_value"]
    else:
        raw = row["text_value"]
    return BuyerFact(
        fact_key=row["fact_key"],
        display_name=row["display_name"],
        value_kind=row["value_kind"],
        storage_kind="versioned",
        state=row["evidence_state"],
        value=raw,
        unit=row["unit"],
        approximate=row["approximate"],
        source_kind=row["source_kind"],
        qualifier=row["qualifier"],
        certainty=row["certainty"],
    )


def read_buyer_evidence(db, listing_id: UUID) -> BuyerListingEvidence:
    pub = db.execute(
        sql.SQL("""SELECT v.total_asking_price, v.total_derived_from_approximate_area, {}
                   FROM property.current_publications cp
                   JOIN property.public_listings v ON v.listing_id=cp.listing_id
                   JOIN property.listing_revisions r ON r.id=v.listing_revision_id
                   WHERE cp.listing_id=%s""").format(
            sql.SQL(",").join(sql.Identifier("r", col) for col in REVISION_COLUMNS)),
        (listing_id,),
    ).fetchone()
    if pub is None:
        raise HTTPException(404, "Listing unavailable", headers=NO_STORE)

    override_rows = db.execute(
        sql.SQL("""SELECT b.fact_key, {}
                   FROM property.buyer_visible_facts b
                   JOIN property.listing_revisions r ON r.id=b.field_revision_id
                   WHERE b.listing_id=%s AND b.field_revision_id IS NOT NULL""").format(
            sql.SQL(",").join(sql.Identifier("r", col) for col in REVISION_COLUMNS)),
        (listing_id,),
    ).fetchall()
    overrides = {row["fact_key"]: row for row in override_rows if row["fact_key"] in DEDICATED_FIELDS}

    versioned_rows = db.execute(
        """SELECT b.fact_key, d.display_name, f.value_kind, f.evidence_state,
                  f.number_value, f.boolean_value, f.text_value, f.unit,
                  f.approximate, f.source_kind, f.qualifier, f.certainty
           FROM property.buyer_visible_facts b
           JOIN property.fact_versions f ON f.id=b.fact_version_id
           JOIN property.fact_definitions d ON d.fact_key=b.fact_key
           WHERE b.listing_id=%s AND b.fact_version_id IS NOT NULL
           ORDER BY b.fact_key""",
        (listing_id,),
    ).fetchall()
    versioned = {row["fact_key"]: row for row in versioned_rows}

    catalog_rows = db.execute(
        """SELECT d.fact_key, d.display_name, d.value_kind, d.canonical_unit, d.storage_kind
           FROM property.fact_definitions d
           JOIN property.fact_applicability a ON a.fact_key=d.fact_key
           WHERE a.property_type=%s
           ORDER BY d.fact_key""",
        (pub["property_type"],),
    ).fetchall()
    catalog = [CatalogFact.model_validate(row) for row in catalog_rows]

    facts: dict[str, BuyerFact] = {}
    for key in DEDICATED_BY_TYPE[pub["property_type"]]:
        source_revision = overrides.get(key, pub)
        facts[key] = _dedicated_fact(key, source_revision)

    for entry in catalog:
        if entry.storage_kind != "versioned":
            continue
        if entry.fact_key in versioned:
            facts[entry.fact_key] = _versioned_fact(versioned[entry.fact_key])
        else:
            facts[entry.fact_key] = BuyerFact(
                fact_key=entry.fact_key,
                display_name=entry.display_name,
                value_kind=entry.value_kind,
                storage_kind="versioned",
                state="unknown",
                unit=entry.canonical_unit,
            )

    for key, row in versioned.items():
        if key not in facts:
            facts[key] = _versioned_fact(row)

    return BuyerListingEvidence(
        listing_id=listing_id,
        published_revision_id=pub["id"],
        property_type=pub["property_type"],
        district=pub["district"],
        town=pub["town"],
        price_basis=pub["price_basis"],
        entered_price=str(pub["entered_price"]),
        currency=pub["currency"],
        price_area_unit=pub["price_area_unit"],
        total_asking_price=str(pub["total_asking_price"]),
        total_derived_from_approximate_area=bool(pub["total_derived_from_approximate_area"]),
        facts=facts,
        catalog=catalog,
    )


def buyer_evidence_routes(authentication: ActorAuthentication | None) -> APIRouter:
    router = APIRouter()

    @router.get(BUYER_EVIDENCE_PATH)
    def buyer_evidence(listing_id: UUID, request: Request, response: Response) -> BuyerListingEvidence:
        if authentication is None:
            raise HTTPException(503, "Service unavailable", headers=NO_STORE)
        authentication.require(request, {"agent"})
        with transaction() as db:
            result = read_buyer_evidence(db, listing_id)
        response.headers.update(NO_STORE)
        return result

    return router
