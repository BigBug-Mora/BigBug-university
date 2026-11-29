"""Property's internal evidence contract with the inspection worker."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt


MAX_PHOTO_BYTES = 10_485_760
MAX_REVISION_PHOTOS = 20
INSPECTION_ACCOUNT_HEADER = "X-EstateFlow-Inspection-Account"
INSPECTION_CONTEXT_PATH = "/internal/listings/{listing_id}/revisions/{revision_id}/inspection-context"


class EvidenceModel(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class InspectionFact(EvidenceModel):
    state: Literal["known", "unknown", "disputed"]
    value: StrictBool | StrictInt | str | None = None
    source_kind: str | None = None
    unit: str | None = None
    approximate: StrictBool | None = None


PhotoContentType = Literal["image/jpeg", "image/png", "image/webp"]


class InspectionPhoto(EvidenceModel):
    photo_id: UUID
    content_type: PhotoContentType
    size_bytes: Annotated[StrictInt, Field(ge=1, le=MAX_PHOTO_BYTES)]
    url: Annotated[str, Field(min_length=1, max_length=8192)] | None = Field(repr=False)


class InspectionContext(EvidenceModel):
    listing_id: UUID
    input_revision_id: UUID
    property_type: Literal["house", "apartment", "land"]
    facts: dict[str, InspectionFact]
    photos: list[InspectionPhoto] = Field(max_length=MAX_REVISION_PHOTOS)
