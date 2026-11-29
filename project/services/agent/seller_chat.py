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


async def preparation_reply(context):
    prompts = {
        "house": "Tell me about the house layout, land area and vehicle access. Include any details you are unsure about.",
        "apartment": "Tell me about the apartment floor, layout and parking. Include any details you are unsure about.",
        "land": "Tell me about the plot area, road access and utilities. Include any measurements that are approximate.",
    }
    return prompts[context.property_type]


async def run_reply(handler, context):
    async with asyncio.timeout(5):
        return await handler(context)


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
            return TurnResult(turn_id=claim.turn_id, status="completed", reply=claim.reply)
        if claim.claim_token is None:
            response.status_code = 202
            response.headers["Retry-After"] = "1"
            return TurnResult(turn_id=claim.turn_id, status="running")

        finish_path = f"{path}/{claim.turn_id}/finish"
        try:
            reply = from_thread.run(run_reply, reply_handler, context)
            if reply is None:
                raise ValueError("Missing seller reply")
            completion = FinishTurn(claim_token=claim.claim_token, reply=reply)
        except Exception:
            services.seller_chat(actor, finish_path, None, method="POST",
                                 command=FinishTurn(claim_token=claim.claim_token))
            raise HTTPException(503, "Seller reply unavailable. Retry this turn.") from None
        result = services.seller_chat(actor, finish_path, TurnResult, method="POST", command=completion)
        if result.turn_id != claim.turn_id or result.status != "completed":
            raise HTTPException(503, "Service unavailable")
        return result

    return router
