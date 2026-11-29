"""Typed review and decision contracts shared by the seller services."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, model_validator


class SellerModel(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


FactKey = Literal[
    "bedroom_count", "bathroom_count", "parking_spaces", "covered_parking_spaces",
    "apartment_floor_no", "vehicle_access", "has_electricity", "has_mains_water", "has_well_water",
    "has_garden", "has_boundary_wall", "floor_area", "land_area", "access_road_width",
    "entered_price", "price_negotiable",
]
UNIT_BY_FIELD = {
    "floor_area": {"sq_ft", "sq_m"},
    "land_area": {"sq_ft", "sq_m", "perch", "acre", "hectare"},
    "access_road_width": {"ft", "m"},
    "entered_price": {"LKR"},
}
COUNTS = frozenset({
    "bedroom_count", "bathroom_count", "parking_spaces", "covered_parking_spaces", "apartment_floor_no",
})
AreaUnit = Literal["sq_ft", "sq_m", "perch", "acre", "hectare"]
FollowUp = FactKey | Literal["which_road", "choose_value"]
ProposalStatus = Literal["pending", "applying", "confirmed", "rejected", "stale"]
DecimalText = Annotated[str, Field(pattern=r"^[0-9]{1,18}(?:\.[0-9]{1,6})?$", max_length=25)]
APPLY_PROPOSAL_PATH = "/internal/listings/{listing_id}/seller-preparation/proposals/{proposal_id}/apply"
VALIDATE_PROPOSAL_PATH = "/internal/listings/{listing_id}/seller-preparation/proposals/validate"


class Change(SellerModel):
    field: FactKey
    value: StrictBool | StrictInt | DecimalText
    unit: Literal["sq_ft", "sq_m", "perch", "acre", "hectare", "ft", "m", "LKR"] | None = None
    approximate: StrictBool = False
    source: Literal["seller"] = "seller"
    per_area_unit: AreaUnit | None = None

    @model_validator(mode="after")
    def field_shape(self):
        if self.field in UNIT_BY_FIELD:
            if type(self.value) is not str or self.unit not in UNIT_BY_FIELD[self.field]:
                raise ValueError("Supply the field measurement and unit")
        elif (self.unit is not None
              or type(self.value) is not (int if self.field in COUNTS else bool)):
            raise ValueError("Check the field value type")
        if self.per_area_unit is not None and self.field != "entered_price":
            raise ValueError("Only price can be per unit area")
        return self


class ProposedChanges(SellerModel):
    base_revision_id: UUID
    changes: list[Change] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def distinct_fields(self):
        if len({change.field for change in self.changes}) != len(self.changes):
            raise ValueError("Each field can occur once")
        return self


class Proposal(ProposedChanges):
    id: UUID
    turn_id: UUID
    listing_id: UUID
    status: ProposalStatus
    applied_revision_id: UUID | None = None


class Decision(SellerModel):
    decision: Literal["confirm", "reject"]


class FinalizeProposal(SellerModel):
    status: Literal["confirmed", "stale"]
    applied_revision_id: UUID | None = None

    @model_validator(mode="after")
    def check_result(self):
        if (self.applied_revision_id is not None) != (self.status == "confirmed"):
            raise ValueError("A confirmed proposal needs a saved revision")
        return self


class AppliedProposal(SellerModel):
    revision_id: UUID
