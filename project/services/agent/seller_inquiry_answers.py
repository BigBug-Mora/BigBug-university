"""Prepare a review from seller wording in the context of a single ordinary fact."""

import re
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request

from project.shared.inquiries import RESERVED_KEYS
from project.shared.inquiry_answers import (
    AnswerContext, AnswerEvidence, AnswerInput, AnswerProposal, ChatAnswerInput, ClarifyAnswer, InboxItem, StageAnswer,
)
from project.shared.seller_chat import History, read_chat_body
from .seller_chat import contains_private_detail
from .seller_evidence import ALTERNATIVE, APPROXIMATE, NUMBER, UNANSWERED, changes_in, number


def review_answer(context, wording):
    text = " ".join(wording.casefold().split()).rstrip(".")
    if UNANSWERED.search(text) or text.endswith("?"):
        return ClarifyAnswer(clarification=f"What can you confirm about {context.display_name}?")
    if context.value_kind == "number" and ALTERNATIVE.search(text):
        return ClarifyAnswer(clarification="Which value should the answer use?")
    if context.fact_key == "access_road_width":
        if re.search(r"\b(?:not|never|isn['’]t|wasn['’]t)\b", text):
            return ClarifyAnswer(clarification="What width can you confirm for the access road?")
        # Keep qualifiers with the reviewed wording. Parse the measurement
        # separately so a trailing condition cannot be taken for a road label.
        parts = re.split(r",\s+(?=measured|at\b|near\b|where\b|before\b|after\b)", wording,
                         maxsplit=1, flags=re.IGNORECASE)
        core = parts[0]
        qualifier = parts[1].strip() if len(parts) == 2 else None
        changes, reason, _ = changes_in(core, context.property_type, context.fact_key)
        widths = [item for item in changes if item.field == context.fact_key]
        if reason == "which_road":
            return ClarifyAnswer(clarification="Does that width describe the access road or the main road?")
        if len(widths) != 1:
            return ClarifyAnswer(clarification="What is the access road width in feet or metres?")
        width = widths[0]
        approximate = True if APPROXIMATE.search(text) else False if re.search(r"\bmeasured\b", text) else None
        return AnswerEvidence(value=width.value, unit=width.unit, approximate=approximate, qualifier=qualifier)
    if context.storage_kind == "dedicated":
        label = (r"(?:covered(?: parking)? (?:spaces?|spots?)|(?:parking )?spaces? (?:are )?covered)"
                 if context.fact_key == "covered_parking_spaces" else r"bedrooms?")
        match = re.fullmatch(rf"(?:(?:there are|there is|about|around|roughly|approximately)\s+)*"
                             rf"({NUMBER})(?:\s+{label})?", text)
        if match:
            value = number(match[1])
            if value == value.to_integral_value() and 0 <= value <= 32767:
                return AnswerEvidence(value=int(value), approximate=True if APPROXIMATE.search(text) else None)
        return ClarifyAnswer(clarification=f"Please give a count for {context.display_name}.")
    if context.value_kind == "boolean":
        answer = re.fullmatch(r"(yes|no|true|false)(?:[,;]\s*(.+))?", wording, re.IGNORECASE)
        if answer:
            return AnswerEvidence(value=answer[1].casefold() in ("yes", "true"), qualifier=answer[2])
        return ClarifyAnswer(clarification="Can you confirm yes or no, and include any conditions?")
    if context.value_kind == "number":
        unit = context.canonical_unit
        unit_pattern = rf"\s*{re.escape(unit.casefold())}" if unit else ""
        match = re.fullmatch(rf"(?:(?:about|around|roughly|approximately)\s+)?({NUMBER}){unit_pattern}", text)
        if match:
            return AnswerEvidence(value=format(number(match[1]), "f"), unit=unit,
                                  approximate=True if APPROXIMATE.search(text) else None)
        return ClarifyAnswer(clarification=f"Please give one numeric value{f' in {unit}' if unit else ''}.")
    if text in ("yes", "no", "true", "false"):
        return ClarifyAnswer(clarification=f"What detail can you confirm about {context.display_name}?")
    return AnswerEvidence(value=wording)


def prepare_answer(services, actor, listing, command, *, group_id=None, conversation_id=None, fact_key=None):
    if contains_private_detail(command.text) or fact_key in RESERVED_KEYS:
        raise HTTPException(422, "Review phone and exact location requests in the private disclosure inbox")
    services.seller_preparation(actor, listing)
    base = f"/internal/seller-inquiries/{listing}"
    if conversation_id is not None:
        services.seller_chat(actor, f"/internal/listings/{listing}/seller-chat/{conversation_id}", History)
    saved = services.inquiry_review(actor, f"{base}/actions/{command.action_id}", AnswerProposal)
    if saved is not None:
        if (saved.group_id != group_id or saved.conversation_id != conversation_id or saved.wording != command.text
                or (fact_key is not None and saved.fact_key != fact_key)):
            raise HTTPException(409, "Action ID belongs to another answer review")
        return saved
    if group_id is not None:
        group = services.inquiry_review(actor, f"{base}/groups/{group_id}", InboxItem)
        if fact_key is not None and fact_key != group.fact_key:
            raise HTTPException(409, "The fact does not match this inquiry group")
        fact_key = group.fact_key
    if fact_key is None:
        raise HTTPException(422, "Select an inquiry group or a fact to correct")
    context = services.inquiry_review(actor, f"{base}/facts/{fact_key}", AnswerContext)
    evidence = review_answer(context, command.text)
    if isinstance(evidence, ClarifyAnswer):
        return evidence
    proposal = StageAnswer(action_id=command.action_id, group_id=group_id, conversation_id=conversation_id,
                           reviewed_revision_id=context.revision_id, fact_key=context.fact_key,
                           wording=command.text, evidence=evidence)
    return services.inquiry_review(actor, f"{base}/proposals", AnswerProposal, command=proposal)


def inquiry_review_routes(require_actor, services):
    router = APIRouter(prefix="/listings/{listing_id}")

    async def inbox_body(request: Request):
        return await read_chat_body(request, AnswerInput)

    async def chat_body(request: Request):
        return await read_chat_body(request, ChatAnswerInput)

    @router.post("/inquiry-groups/{group_id}/answer-proposals")
    def inbox_answer(listing_id: UUID, group_id: UUID, actor=Depends(require_actor),
                     command=Depends(inbox_body)) -> AnswerProposal | ClarifyAnswer:
        return prepare_answer(services, actor, listing_id, command, group_id=group_id)

    @router.post("/seller-chat/{conversation_id}/answer-proposals")
    def chat_answer(listing_id: UUID, conversation_id: UUID, actor=Depends(require_actor),
                    command=Depends(chat_body)) -> AnswerProposal | ClarifyAnswer:
        return prepare_answer(services, actor, listing_id, command, group_id=command.group_id,
                              fact_key=command.fact_key, conversation_id=conversation_id)

    return router
