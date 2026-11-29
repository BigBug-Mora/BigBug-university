"""Contracts for seller preparation and durable chat."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException, Request
from pydantic import Field, ValidationError, model_validator

from .inspection_context import InspectionFact
from .seller_proposals import FollowUp, Proposal, ProposedChanges, SellerModel


PREPARATION_PATH = "/internal/listings/{listing_id}/seller-preparation"
HISTORY_PAGE_SIZE = 8
Cursor = Annotated[int, Field(gt=0, le=2**63 - 1)]
Text = Annotated[str, Field(min_length=1, max_length=1000)]
TurnState = Literal["pending", "running", "completed", "failed"]


ChatModel = SellerModel


class Preparation(ChatModel):
    listing_id: UUID
    revision_id: UUID
    property_type: Literal["house", "apartment", "land"]
    facts: dict[str, InspectionFact]
    price_area_unit: str | None = None


class Conversation(ChatModel):
    conversation_id: UUID


class Message(ChatModel):
    turn_id: UUID
    sequence_no: Cursor
    kind: Literal["user_text", "agent_reply"]
    turn_status: TurnState
    body: Text = Field(repr=False)
    client_action_id: UUID | None = None
    proposal: Proposal | None = None
    follow_up: FollowUp | None = None
    answer_proposal_id: UUID | None = None


class History(Conversation):
    messages: list[Message] = Field(max_length=HISTORY_PAGE_SIZE)
    next_before: Cursor | None


class SubmitTurn(ChatModel):
    client_action_id: UUID
    text: Text = Field(repr=False)


class TurnResult(ChatModel):
    turn_id: UUID
    status: Literal["running", "completed"]
    reply: Text | None = Field(default=None, repr=False)
    proposal: Proposal | None = None
    follow_up: FollowUp | None = None


class Claim(TurnResult):
    claim_token: UUID | None = Field(default=None, repr=False)
    previous_follow_up: FollowUp | None = None


class FinishTurn(ChatModel):
    claim_token: UUID = Field(repr=False)
    reply: Text | None = Field(default=None, repr=False)
    proposal: ProposedChanges | None = None
    follow_up: FollowUp | None = None

    @model_validator(mode="after")
    def completed_metadata(self):
        if self.reply is None and (self.proposal is not None or self.follow_up is not None):
            raise ValueError("Review metadata requires a saved reply")
        return self


async def read_chat_body(request: Request, model):
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise HTTPException(415, "Expected JSON")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 16_384:
            raise HTTPException(413, "Chat message is too large")
        body.extend(chunk)
    try:
        value = model.model_validate_json(body)
    except ValidationError:
        raise HTTPException(422, "Check the chat parameters") from None
    if isinstance(value, SubmitTurn) and (not value.text.strip() or "\x00" in value.text):
        raise HTTPException(422, "Enter a chat message")
    return value
