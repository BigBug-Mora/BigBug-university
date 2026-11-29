"""Resolve a saved buyer offer and record its inquiry under the listing lock."""

from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request
import psycopg
from psycopg.types.json import Jsonb
from pydantic import ValidationError

from project.shared.inquiries import (
    InquiryConfirmationState, InquiryConfirmed, InquiryOffer, InquiryProgress,
    ResolvedInquiryConfirmation, SavedInquiryOffer,
)


def read_offer(db, account_id, conversation_id, offer_id):
    row = db.execute("""
        SELECT c.listing_id, m.reply_actions, i.id AS inquiry_id, g.status
        FROM engagement.conversations c
        JOIN engagement.messages m ON m.conversation_id = c.id
        JOIN engagement.turns t ON t.conversation_id = c.id AND t.id = m.turn_id
        LEFT JOIN engagement.inquiries i ON i.buyer_conversation_id = c.id AND i.offer_message_id = m.id
        LEFT JOIN engagement.inquiry_groups g ON g.id = i.group_id
        WHERE c.id = %s AND c.participant_account_id = %s AND c.chat_kind = 'buyer_property'
          AND m.id = %s AND m.message_kind = 'agent_reply' AND t.status = 'completed'
          AND m.reply_actions ->> 'action_kind' = 'offer_inquiry'
        """, (conversation_id, account_id, offer_id)).fetchone()
    if row is None:
        raise HTTPException(404, "Inquiry offer unavailable")
    try:
        offer = InquiryOffer.model_validate(row["reply_actions"])
    except ValidationError:
        raise HTTPException(404, "Inquiry offer unavailable") from None
    inquiry = InquiryProgress(inquiry_id=row["inquiry_id"], status=row["status"]) if row["inquiry_id"] else None
    return SavedInquiryOffer(listing_id=row["listing_id"], offer=offer, inquiry=inquiry)


def confirmation_target(offer, resolution):
    if offer.key_status == "existing" and resolution is None:
        return offer.fact_key, None, None
    if offer.key_status == "proposed" and resolution is not None:
        candidate = None
        if resolution.fact_key == offer.fact_key:
            candidate = Jsonb(offer.proposed_definition.model_dump(mode="json") | {
                "matched_existing": resolution.matched_existing,
            })
        return resolution.fact_key, candidate, resolution.catalog_keys
    raise HTTPException(409, "The inquiry offer needs a current fact match")


def confirm_offer(db, account_id, conversation_id, offer_id, command):
    saved = read_offer(db, account_id, conversation_id, offer_id)
    listing_id = saved.listing_id
    published = db.execute("SELECT property.lock_published_listing_for_inquiry(%s) AS published",
                           (listing_id,)).fetchone()["published"]
    replay = db.execute("""
        SELECT i.id, i.offer_message_id, g.status
        FROM engagement.inquiries i JOIN engagement.inquiry_groups g ON g.id = i.group_id
        WHERE i.buyer_conversation_id = %s AND (i.confirmation_action_id = %s OR i.offer_message_id = %s)
        """, (conversation_id, command.action_id, offer_id)).fetchall()
    if any(row["offer_message_id"] != offer_id for row in replay):
        raise HTTPException(409, "Action ID belongs to another offer")
    if replay:
        return InquiryConfirmed(inquiry_id=replay[0]["id"], status=replay[0]["status"])
    if not published:
        raise HTTPException(404, "Listing unavailable")

    fact_key, candidate, catalog_keys = confirmation_target(saved.offer, command.resolution)
    result = db.execute("SELECT property.resolve_inquiry_fact(%s, %s, %s, %s) AS result", (
        listing_id, fact_key, candidate, catalog_keys,
    )).fetchone()["result"]
    if result in ("available", "catalog_changed"):
        return InquiryConfirmationState(outcome=result)
    if result == "unavailable":
        raise HTTPException(404, "Listing unavailable")
    if result != "missing":
        raise HTTPException(409, "The saved offer conflicts with the current fact catalog")

    group = db.execute("""
        INSERT INTO engagement.inquiry_groups (id, listing_id, fact_key) VALUES (%s, %s, %s)
        ON CONFLICT (listing_id, fact_key, pending_slot) DO NOTHING RETURNING id
        """, (uuid4(), listing_id, fact_key)).fetchone()
    if group is None:
        group = db.execute("""
            SELECT id FROM engagement.inquiry_groups
            WHERE listing_id = %s AND fact_key = %s AND pending_slot IS TRUE
            """, (listing_id, fact_key)).fetchone()
    inquiry_id = uuid4()
    db.execute("""
        INSERT INTO engagement.inquiries
            (id, listing_id, group_id, buyer_conversation_id, confirmation_action_id, original_question, offer_message_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        """, (inquiry_id, listing_id, group["id"], conversation_id, command.action_id,
              saved.offer.question_summary, offer_id))
    return InquiryConfirmed(inquiry_id=inquiry_id, status="pending")


def inquiry_routes(require_actor, connect):
    router = APIRouter()
    path = "/{conversation_id}/inquiry-offers/{offer_id}"

    @router.get(path)
    def saved_offer(conversation_id: UUID, offer_id: UUID, request: Request) -> SavedInquiryOffer:
        account_id = require_actor(request, {"agent"})
        try:
            with connect() as db:
                return read_offer(db, account_id, conversation_id, offer_id)
        except psycopg.Error:
            raise HTTPException(503, "Service unavailable") from None

    @router.post(path + "/confirm")
    def confirm(conversation_id: UUID, offer_id: UUID, command: ResolvedInquiryConfirmation,
                request: Request) -> InquiryConfirmed | InquiryConfirmationState:
        account_id = require_actor(request, {"agent"})
        try:
            with connect() as db:
                db.isolation_level = psycopg.IsolationLevel.READ_COMMITTED
                with db.transaction():
                    return confirm_offer(db, account_id, conversation_id, offer_id, command)
        except psycopg.Error:
            raise HTTPException(503, "Service unavailable") from None

    return router
