"""Validate and apply a reviewed patch to one owned draft revision."""

from decimal import Decimal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import ValidationError

from project.shared.seller_proposals import APPLY_PROPOSAL_PATH, VALIDATE_PROPOSAL_PATH, AppliedProposal, ProposedChanges

from .actor import NO_STORE
from .database import owned_listing, transaction
from .drafts import persist_revision
from .inspection import FIELDS_BY_TYPE, COMMON_FIELDS
from .models import Draft


def merged_draft(row, changes):
    # Omit photo IDs and unchanged versioned facts so the normal writer inherits them.
    fields = {name: row[name] for name in Draft.model_fields if name in row}
    fields["standard_fact_evidence"] = row["standard_fact_evidence"].copy()
    allowed = (*COMMON_FIELDS, *FIELDS_BY_TYPE[row["property_type"]],
               "access_road_width", "entered_price", "price_negotiable")
    for change in changes:
        key = change.field
        if key not in allowed or (change.per_area_unit and row["property_type"] != "land"):
            raise HTTPException(422, "Proposed field does not apply to this property")
        value = Decimal(change.value) if change.unit else change.value
        evidence = {"source_kind": change.source, "approximate": change.approximate}
        if key == "access_road_width":
            fields[key] = {"number_value": value, "unit": change.unit, **evidence}
            continue
        fields[key] = value
        fields["standard_fact_evidence"][key] = evidence
        if key in ("floor_area", "land_area"):
            fields[f"{key}_unit"] = change.unit
            fields[f"{key}_approximate"] = change.approximate
        if key == "entered_price":
            fields.update(price_basis="per_unit" if change.per_area_unit else "total",
                          currency=change.unit, price_area_unit=change.per_area_unit)

    try:
        draft = Draft.model_validate(fields)
    except ValidationError:
        raise HTTPException(422, "Check the proposed values and units") from None
    for part, total in (("covered_parking_spaces", "parking_spaces"),
                        ("attached_bathroom_count", "bathroom_count"),
                        ("ground_floor_bedrooms", "bedroom_count")):
        count, maximum = getattr(draft, part), getattr(draft, total)
        if count is not None and maximum is not None and count > maximum:
            raise HTTPException(422, "Check the proposed counts against the draft totals")
    return draft


def proposal_routes(authentication):
    router = APIRouter()

    def require_agent(request):
        if authentication is None:
            raise HTTPException(503, "Service unavailable", headers=NO_STORE)
        return authentication.require(request, {"agent"})

    def load_patch(db, listing_id, current_id, command):
        if current_id != command.base_revision_id:
            raise HTTPException(409, "Draft changed. Review a new proposal.")
        row = db.execute("SELECT * FROM property.listing_revisions WHERE listing_id=%s AND id=%s",
                         (listing_id, current_id)).fetchone()
        return row["revision_no"], merged_draft(row, command.changes)

    @router.post(VALIDATE_PROPOSAL_PATH)
    def validate(listing_id: UUID, command: ProposedChanges, request: Request):
        actor = require_agent(request)
        with transaction() as db:
            listing = owned_listing(db, listing_id, actor.account_id)
            load_patch(db, listing_id, listing["current_draft_revision_id"], command)
        return None

    @router.post(APPLY_PROPOSAL_PATH)
    def apply(listing_id: UUID, proposal_id: UUID, command: ProposedChanges, request: Request) -> AppliedProposal:
        actor = require_agent(request)
        with transaction() as db:
            listing = owned_listing(db, listing_id, actor.account_id, lock=True)
            existing = db.execute("""
                SELECT id, parent_revision_id FROM property.listing_revisions
                WHERE listing_id=%s AND seller_proposal_id=%s
            """, (listing_id, proposal_id)).fetchone()
            if existing:
                if existing["parent_revision_id"] != command.base_revision_id:
                    raise HTTPException(409, "Proposal revision does not match")
                return AppliedProposal(revision_id=existing["id"])
            current_id = listing["current_draft_revision_id"]
            number, draft = load_patch(db, listing_id, current_id, command)
            revision_id = persist_revision(db, listing_id, actor.account_id, uuid4(), current_id,
                                           number + 1, draft, proposal_id=proposal_id)
        return AppliedProposal(revision_id=revision_id)

    return router
