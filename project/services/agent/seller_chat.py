"""Authenticated seller turns and the bounded preparation reply."""

import asyncio
import re
import unicodedata
from uuid import UUID

from anyio import from_thread
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from project.shared.seller_chat import (
    Claim, Conversation, Cursor, FinishTurn, History, SubmitTurn, TurnResult, read_chat_body,
)
from project.shared.seller_proposals import Decision, FinalizeProposal, Proposal


PHONE = re.compile(
    r"(?<![\w.])(?:\+\s*\d(?:[ .()-]*\d){6,14}|(?:\(0\d{2}\)|0\d{2})(?:[ .()-]*\d){7})"
    r"(?!\w|\.\d)|\b(?:phone|mobile|tel|whatsapp|call me)\s*(?:number\b)?\s*(?:[:=]|is\b|at\b)?"
    r"\s*\+?\(?\d(?:[ .()-]*\d){6,14}", re.IGNORECASE,
)
COORDINATES = re.compile(
    r"(?<!\d)[+-]?\d{1,3}\.\d+\s*°?\s*[NS]?\s*[,; /]\s*[+-]?\d{1,3}\.\d+\s*°?\s*[EW]?"
    r"|\d{1,3}\s*°\s*\d{1,2}\s*['′]", re.IGNORECASE,
)
ADDRESS = re.compile(
    r"\b(?:exact address|street address|postal address|latitude|longitude|gps coordinates)\s*(?:[:=]|is\b)"
    r"|\b(?:no\.?\s*)?\d{1,7}(?:[/\-]\d+)?[a-z]?\s*,?\s+(?:[\w.'’\-]+\s+){1,6}"
    r"(?:road|rd|street|st|lane|ln|avenue|ave|drive|dr|place|pl|way|close|court|crescent)\b", re.IGNORECASE,
)


def contains_private_detail(text):
    normalized = unicodedata.normalize("NFKC", text)
    normalized = "".join(" " if char.isspace() else char for char in normalized
                         if unicodedata.category(char) != "Cf")
    return any(pattern.search(normalized) for pattern in (PHONE, COORDINATES, ADDRESS))


async def run_reply(handler, context, text, follow_up):
    async with asyncio.timeout(12):
        return await handler(context, text, follow_up)


def seller_routes(require_actor, services, reply_handler):
    router = APIRouter(prefix="/listings/{listing_id}/seller-chat")

    def internal_path(listing_id, conversation_id=None):
        path = f"/internal/listings/{listing_id}/seller-chat"
        return path if conversation_id is None else f"{path}/{conversation_id}"

    async def submit_body(request: Request):
        return await read_chat_body(request, SubmitTurn)

    @router.post("")
    def open_chat(listing_id: UUID, actor=Depends(require_actor)) -> Conversation:
        services.seller_preparation(actor, listing_id)
        return services.seller_chat(actor, internal_path(listing_id), Conversation, method="POST")

    @router.get("/{conversation_id}")
    def history(listing_id: UUID, conversation_id: UUID, before: Cursor | None = Query(None),
                actor=Depends(require_actor)) -> History:
        services.seller_preparation(actor, listing_id)
        path = internal_path(listing_id, conversation_id)
        if before is not None:
            path += f"?before={before}"
        result = services.seller_chat(actor, path, History)
        if result.conversation_id != conversation_id:
            raise HTTPException(503, "Service unavailable")
        return result

    @router.post(
        "/{conversation_id}/turns",
        responses={202: {"model": TurnResult}},
        openapi_extra={"requestBody": {"required": True, "content": {
            "application/json": {"schema": SubmitTurn.model_json_schema()},
        }}},
    )
    def turn(listing_id: UUID, conversation_id: UUID, response: Response, actor=Depends(require_actor),
             command=Depends(submit_body)) -> TurnResult:
        context = services.seller_preparation(actor, listing_id)
        if contains_private_detail(command.text):
            raise HTTPException(422, "Enter phone and exact location details in the protected listing editor")
        path = internal_path(listing_id, conversation_id) + "/turns"
        claim = services.seller_chat(actor, path, Claim, method="POST", command=command)
        if claim.status == "completed":
            return TurnResult(turn_id=claim.turn_id, status="completed", reply=claim.reply,
                              proposal=claim.proposal, follow_up=claim.follow_up)
        if claim.claim_token is None:
            response.status_code = 202
            response.headers["Retry-After"] = "1"
            return TurnResult(turn_id=claim.turn_id, status="running")

        finish_path = f"{path}/{claim.turn_id}/finish"
        try:
            reply = from_thread.run(run_reply, reply_handler, context, command.text, claim.previous_follow_up)
            completion = FinishTurn(claim_token=claim.claim_token, reply=reply.reply, proposal=reply.proposal,
                                    follow_up=reply.follow_up)
            if completion.proposal:
                try:
                    services.validate_proposal(actor, listing_id, completion.proposal)
                except HTTPException as error:
                    if error.status_code not in (409, 422):
                        raise
                    message = ("The draft changed while this reply was prepared. Review it and describe the changes again."
                               if error.status_code == 409 else "Those values do not fit the saved draft. Check the counts and units.")
                    completion = FinishTurn(claim_token=claim.claim_token, reply=message)
        except Exception:
            services.seller_chat(actor, finish_path, None, method="POST",
                                 command=FinishTurn(claim_token=claim.claim_token))
            raise HTTPException(503, "Seller reply unavailable. Retry this turn.") from None
        result = services.seller_chat(actor, finish_path, TurnResult, method="POST", command=completion)
        if result.turn_id != claim.turn_id or result.status != "completed":
            raise HTTPException(503, "Service unavailable")
        return result

    @router.get("/{conversation_id}/proposals/{proposal_id}")
    def get_proposal(listing_id: UUID, conversation_id: UUID, proposal_id: UUID,
                     actor=Depends(require_actor)) -> Proposal:
        services.seller_preparation(actor, listing_id)
        path = f"{internal_path(listing_id, conversation_id)}/proposals/{proposal_id}"
        return services.seller_chat(actor, path, Proposal)

    @router.post("/{conversation_id}/proposals/{proposal_id}/decision", responses={409: {"model": Proposal}})
    def decide_proposal(listing_id: UUID, conversation_id: UUID, proposal_id: UUID, command: Decision,
                        response: Response, actor=Depends(require_actor)) -> Proposal:
        services.seller_preparation(actor, listing_id)
        path = f"{internal_path(listing_id, conversation_id)}/proposals/{proposal_id}"
        proposal = services.seller_chat(actor, path + "/decision", Proposal, method="POST", command=command)
        if proposal.id != proposal_id or proposal.listing_id != listing_id:
            raise HTTPException(503, "Service unavailable")
        if proposal.status == "applying":
            try:
                saved = services.apply_proposal(actor, proposal)
                final = FinalizeProposal(status="confirmed", applied_revision_id=saved.revision_id)
            except HTTPException as error:
                if error.status_code != 409:
                    raise
                final = FinalizeProposal(status="stale")
            proposal = services.seller_chat(actor, path + "/finalize", Proposal, method="POST", command=final)
        if proposal.status == "stale":
            response.status_code = 409
        return proposal

    return router
