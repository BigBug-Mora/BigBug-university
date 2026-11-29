"""Seller inbox and immutable review proposals for ordinary inquiries."""

from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request
from psycopg import errors
from psycopg.types.json import Jsonb

from project.shared.inquiry_answers import AnswerContext, AnswerProposal, InboxItem, StageAnswer
from .seller_chat import append_message, require_scope


def inbox_rows(db, listings, group_id=None):
    return db.execute("""
        SELECT g.id, g.listing_id, g.fact_key, d.display_name, count(i.id) AS request_count,
               (array_agg(i.original_question ORDER BY i.confirmed_at, i.id))[1] AS question,
               (SELECT p.id FROM engagement.answer_proposals p
                WHERE p.listing_id=g.listing_id AND p.fact_key=g.fact_key AND p.group_id=g.id
                  AND p.action_id IS NOT NULL ORDER BY p.created_at DESC, p.id DESC LIMIT 1) AS latest_proposal_id
        FROM engagement.inquiry_groups g
        JOIN engagement.inquiries i ON i.group_id = g.id
        JOIN property.fact_definitions d ON d.fact_key = g.fact_key
        WHERE g.listing_id = ANY(%s) AND g.pending_slot IS TRUE AND (%s::uuid IS NULL OR g.id = %s)
        GROUP BY g.id, d.display_name ORDER BY g.opened_at DESC, g.id
        """, (listings, group_id, group_id)).fetchall()


def proposal_by_action(db, seller, listing, action):
    return db.execute("""
        SELECT id, listing_id, action_id, group_id, conversation_id, reviewed_revision_id, fact_key,
               wording, reviewed_evidence AS evidence, fact_version_id
        FROM engagement.answer_proposals WHERE seller_account_id=%s AND listing_id=%s AND action_id=%s
        """, (seller, listing, action)).fetchone()


def save_answer(db, seller, listing, command):
    if command.conversation_id is None and command.group_id is None:
        raise HTTPException(422, "Select an inquiry group or seller conversation")
    if command.conversation_id is not None:
        require_scope(db, seller, listing, command.conversation_id)
    db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
               (f"engagement.answer:{seller}:{listing}:{command.action_id}",))
    row = proposal_by_action(db, seller, listing, command.action_id)
    if row:
        result = AnswerProposal(**row)
        if any(getattr(result, key) != value for key, value in command):
            raise HTTPException(409, "Action ID belongs to another answer review")
        return result
    evidence = Jsonb(command.evidence.model_dump(mode="json"))
    try:
        version = db.execute("SELECT property.stage_inquiry_answer(%s,%s,%s,%s,%s,%s) AS id",
                             (listing, seller, command.reviewed_revision_id, command.fact_key,
                              evidence, uuid4())).fetchone()["id"]
    except errors.NoDataFound:
        raise HTTPException(404, "Listing unavailable") from None
    except errors.SerializationFailure:
        raise HTTPException(409, "The draft changed. Review the latest draft before proposing an answer.") from None
    except (errors.InvalidParameterValue, errors.CheckViolation):
        raise HTTPException(422, "Check the answer value and unit") from None
    if command.group_id is not None:
        groups = inbox_rows(db, [listing], command.group_id)
        if not groups or groups[0]["fact_key"] != command.fact_key:
            raise HTTPException(404, "Inquiry group unavailable")

    source = card = None
    if command.conversation_id is not None:
        conversation = command.conversation_id
        require_scope(db, seller, listing, conversation, lock=True)
        if db.execute("SELECT 1 FROM engagement.turns WHERE conversation_id=%s AND client_action_id=%s",
                      (conversation, command.action_id)).fetchone():
            raise HTTPException(409, "Action ID belongs to another seller chat turn")
        if db.execute("SELECT 1 FROM engagement.turns WHERE conversation_id=%s AND active_slot IS TRUE",
                      (conversation,)).fetchone():
            raise HTTPException(409, "Wait for the current seller chat reply before proposing an answer")
        turn = uuid4()
        db.execute("""INSERT INTO engagement.turns (id, conversation_id, client_action_id, status, finished_at)
                      VALUES (%s,%s,%s,'completed',clock_timestamp())""", (turn, conversation, command.action_id))
        source = append_message(db, conversation, turn, "user_text", command.wording)
        append_message(db, conversation, turn, "agent_reply",
                       "Review the wording before sharing it with buyers in this listing's Property Chat.")
        card = append_message(db, conversation, turn, "share_card", None)
    result = AnswerProposal(id=uuid4(), listing_id=listing, fact_version_id=version, **command.model_dump())
    db.execute("""
        INSERT INTO engagement.answer_proposals
          (id, listing_id, fact_key, group_id, seller_account_id, seller_source_message_id, share_card_message_id,
           wording, fact_version_id, proposed_field_value, reviewed_revision_id, action_id, conversation_id, reviewed_evidence)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """, (result.id, listing, command.fact_key, command.group_id, seller, source, card,
              command.wording, version, Jsonb(command.evidence.value) if version is None else None,
              command.reviewed_revision_id, command.action_id, command.conversation_id, evidence))
    return result


def answer_routes(require_actor, store, property_client):
    router = APIRouter(prefix="/internal/seller-inquiries")

    @router.get("")
    def inbox(request: Request, listing_id: UUID | None = None) -> list[InboxItem]:
        require_actor(request, {"frontend", "agent"})
        owned = [UUID(row["listing_id"]) for row in property_client.seller_listings(request.headers["Authorization"])]
        if listing_id is not None and listing_id not in owned:
            raise HTTPException(404, "Listing unavailable")
        with store.transaction() as db:
            return [InboxItem(**row) for row in inbox_rows(db, [listing_id] if listing_id else owned)]

    @router.get("/{listing_id}/groups/{group_id}")
    def group(listing_id: UUID, group_id: UUID, request: Request) -> InboxItem:
        require_actor(request, {"agent", "frontend"})
        owned = property_client.seller_listings(request.headers["Authorization"])
        if not any(UUID(row["listing_id"]) == listing_id for row in owned):
            raise HTTPException(404, "Listing unavailable")
        with store.transaction() as db:
            rows = inbox_rows(db, [listing_id], group_id)
            if not rows:
                raise HTTPException(404, "Inquiry group unavailable")
            return InboxItem(**rows[0])

    @router.get("/{listing_id}/facts/{fact_key}")
    def context(listing_id: UUID, fact_key: str, request: Request) -> AnswerContext:
        seller = require_actor(request, {"agent"})
        with store.transaction() as db:
            row = db.execute("SELECT property.inquiry_answer_context(%s,%s,%s) AS context",
                             (listing_id, seller, fact_key)).fetchone()["context"]
            if row is None:
                raise HTTPException(404, "Inquiry fact unavailable")
            return AnswerContext(**row)

    @router.get("/{listing_id}/actions/{action_id}")
    def replay(listing_id: UUID, action_id: UUID, request: Request) -> AnswerProposal | None:
        seller = require_actor(request, {"agent"})
        with store.transaction() as db:
            row = proposal_by_action(db, seller, listing_id, action_id)
            return AnswerProposal(**row) if row else None

    @router.post("/{listing_id}/proposals")
    def stage(listing_id: UUID, command: StageAnswer, request: Request) -> AnswerProposal:
        seller = require_actor(request, {"agent"})
        with store.transaction() as db:
            return save_answer(db, seller, listing_id, command)

    @router.get("/{listing_id}/proposals/{proposal_id}")
    def proposal(listing_id: UUID, proposal_id: UUID, request: Request) -> AnswerProposal:
        seller = require_actor(request, {"frontend", "agent"})
        owned = property_client.seller_listings(request.headers["Authorization"])
        if not any(UUID(row["listing_id"]) == listing_id for row in owned):
            raise HTTPException(404, "Listing unavailable")
        with store.transaction() as db:
            row = db.execute("""
                SELECT id, listing_id, action_id, group_id, conversation_id, reviewed_revision_id, fact_key,
                       wording, reviewed_evidence AS evidence, fact_version_id
                FROM engagement.answer_proposals
                WHERE listing_id=%s AND seller_account_id=%s AND id=%s AND action_id IS NOT NULL
                """, (listing_id, seller, proposal_id)).fetchone()
            if row is None:
                raise HTTPException(404, "Answer proposal unavailable")
            return AnswerProposal(**row)

    return router
