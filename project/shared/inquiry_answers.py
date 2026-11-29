"""Seller inquiry review and sharing contracts."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StrictBool, StrictInt

from .inquiries import FactKey, InquiryModel, PropertyType


Wording = Annotated[str, Field(min_length=1, max_length=500, pattern=r"^[^\x00]+$")]


class InboxItem(InquiryModel):
    id: UUID
    listing_id: UUID
    fact_key: FactKey
    display_name: str
    question: str
    request_count: int
    latest_proposal_id: UUID | None = None


class AnswerContext(InquiryModel):
    fact_key: FactKey
    display_name: str
    revision_id: UUID
    property_type: PropertyType
    value_kind: Literal["number", "boolean", "text"]
    storage_kind: Literal["dedicated", "versioned"]
    canonical_unit: str | None


class AnswerInput(InquiryModel):
    action_id: UUID
    text: Wording


class ChatAnswerInput(AnswerInput):
    fact_key: FactKey | None = None
    group_id: UUID | None = None


class AnswerEvidence(InquiryModel):
    value: StrictBool | StrictInt | Wording
    unit: Annotated[str, Field(min_length=1, max_length=24)] | None = None
    approximate: StrictBool | None = None
    qualifier: Wording | None = None
    certainty: Wording | None = None
    source_kind: Literal["seller"] = "seller"


class StageAnswer(InquiryModel):
    action_id: UUID
    group_id: UUID | None = None
    conversation_id: UUID | None = None
    reviewed_revision_id: UUID
    fact_key: FactKey
    wording: Wording
    evidence: AnswerEvidence


class AnswerProposal(StageAnswer):
    id: UUID
    listing_id: UUID
    fact_version_id: UUID | None = None
    shared_answer_id: UUID | None = None
    applied_revision_id: UUID | None = None
    visibility: Literal["listing_property_chat"] = "listing_property_chat"


class ClarifyAnswer(InquiryModel):
    clarification: Wording


class SellerDecisionAction(InquiryModel):
    action_id: UUID


class SharedAnswerOut(InquiryModel):
    id: UUID
    listing_id: UUID
    fact_key: FactKey
    proposal_id: UUID
    applied_revision_id: UUID
    supersedes_answer_id: UUID | None = None
    shared_at: datetime
    group_id: UUID | None = None
    resolution_id: UUID | None = None
    delivered_count: int = 0
    visibility: Literal["listing_property_chat"] = "listing_property_chat"


class DeclinedInquiryOut(InquiryModel):
    resolution_id: UUID
    listing_id: UUID
    group_id: UUID
    fact_key: FactKey
    outcome: Literal["declined"] = "declined"
    resolved_at: datetime
    delivered_count: int = 0


class CurrentAnswerOut(InquiryModel):
    fact_key: FactKey
    answer_id: UUID
    applied_revision_id: UUID
    fact_version_id: UUID | None = None
    wording: Wording
    evidence: AnswerEvidence
    shared_at: datetime
