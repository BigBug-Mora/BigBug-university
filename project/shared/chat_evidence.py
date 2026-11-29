"""Property's internal buyer-visible evidence contract for Property Chat."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt


BUYER_EVIDENCE_PATH = "/internal/listings/{listing_id}/buyer-evidence"


class ChatEvidenceModel(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class BuyerFact(ChatEvidenceModel):
    fact_key: str
    display_name: str
    value_kind: Literal["number", "boolean", "text"]
    storage_kind: Literal["dedicated", "versioned"]
    state: Literal["known", "unknown", "disputed"]
    value: StrictBool | StrictInt | str | None = None
    unit: str | None = None
    approximate: StrictBool | None = None
    source_kind: str | None = None
    qualifier: str | None = None
    certainty: str | None = None


class CatalogFact(ChatEvidenceModel):
    fact_key: str
    display_name: str
    value_kind: Literal["number", "boolean", "text"]
    canonical_unit: str | None = None
    storage_kind: Literal["dedicated", "versioned"]


class BuyerListingEvidence(ChatEvidenceModel):
    listing_id: UUID
    published_revision_id: UUID
    property_type: Literal["house", "apartment", "land"]
    district: str
    town: str
    price_basis: Literal["total", "per_unit"]
    entered_price: str
    currency: str
    price_area_unit: str | None = None
    total_asking_price: str
    total_derived_from_approximate_area: StrictBool = False
    facts: dict[str, BuyerFact]
    catalog: list[CatalogFact]
