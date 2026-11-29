"""HTTP contracts for confirming a saved ordinary Property Chat offer."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


FactKey = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")]
InquiryStatus = Literal["pending", "answered", "declined"]
PropertyType = Literal["house", "apartment", "land"]
RESERVED_KEYS = frozenset({
    "phone", "phone_number", "contact_number", "seller_phone", "written_address",
    "exact_address", "address", "street_address", "map_pin", "gps", "gps_pin",
    "coordinates", "latitude", "longitude", "exact_location", "location_pin",
    "district", "town", "asking_price", "entered_price", "total_asking_price",
    "currency", "price_basis", "price_area_unit", "property_type",
})


class InquiryModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, hide_input_in_errors=True)


class ProposedFactDefinition(InquiryModel):
    display_name: Annotated[str, Field(min_length=2, max_length=100)]
    value_kind: Literal["number", "boolean", "text"]
    canonical_unit: Annotated[str, Field(min_length=1, max_length=24)] | None = None
    applicable_property_types: Annotated[list[PropertyType], Field(min_length=1, max_length=3)]

    @model_validator(mode="after")
    def validate_definition(self):
        if self.value_kind != "number" and self.canonical_unit is not None:
            raise ValueError("Only numeric facts can declare a unit")
        if len(set(self.applicable_property_types)) != len(self.applicable_property_types):
            raise ValueError("Property types must be unique")
        return self


class InquiryOffer(InquiryModel):
    action_kind: Literal["offer_inquiry"]
    fact_key: FactKey
    key_status: Literal["existing", "proposed"]
    proposed_definition: ProposedFactDefinition | None = None
    question_summary: Annotated[str, Field(min_length=3, max_length=300)]
    cited_fact_keys: Annotated[list[FactKey], Field(max_length=12)] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_offer(self):
        if self.fact_key in RESERVED_KEYS:
            raise ValueError("Reserved fact key")
        if (self.key_status == "proposed") != (self.proposed_definition is not None):
            raise ValueError("Expected a definition only for a proposed fact")
        return self


class ConfirmInquiry(InquiryModel):
    action_id: UUID


class InquiryProgress(InquiryModel):
    inquiry_id: UUID
    status: InquiryStatus


class SavedInquiryOffer(InquiryModel):
    listing_id: UUID
    offer: InquiryOffer
    inquiry: InquiryProgress | None = None


class CatalogResolution(InquiryModel):
    fact_key: FactKey
    catalog_keys: list[FactKey]
    matched_existing: bool = False


class ResolvedInquiryConfirmation(ConfirmInquiry):
    resolution: CatalogResolution | None = None


class InquiryConfirmationState(InquiryModel):
    outcome: Literal["available", "catalog_changed"]


class InquiryConfirmed(InquiryProgress):
    outcome: Literal["confirmed"] = "confirmed"
