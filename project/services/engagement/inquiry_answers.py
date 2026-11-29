"""Seller inbox, immutable review proposals, and atomic share/decline resolution."""

from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request
from psycopg import errors
from psycopg.types.json import Jsonb

from project.shared.inquiry_answers import (
    AnswerContext, AnswerProposal, DeclinedInquiryOut, InboxItem,
    SellerDecisionAction, SharedAnswerOut, StageAnswer,
)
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
        SELECT p.id, p.listing_id, p.action_id, p.group_id, p.conversation_id, p.reviewed_revision_id,
               p.fact_key, p.wording, p.reviewed_evidence AS evidence, p.fact_version_id,
               sa.id AS shared_answer_id, sa.applied_revision_id
        FROM engagement.answer_proposals p
        LEFT JOIN engagement.shared_answers sa ON sa.proposal_id = p.id
        WHERE p.seller_account_id=%s AND p.listing_id=%s AND p.action_id=%s
        """, (seller, listing, action)).fetchone()


def save_answer(db, seller, listing, command):
    if command.conversation_id is None and command.group_id is None:
        raise HTTPException(422, "Select an inquiry group or seller conversation")
    with db.transaction():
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


def deliver_to_group(db, listing, group_id, resolution_id, message_kind):
    inquiries = db.execute("""
        SELECT id, buyer_conversation_id
        FROM engagement.inquiries
        WHERE listing_id = %s AND group_id = %s
        ORDER BY buyer_conversation_id ASC, confirmed_at ASC, id ASC
        """, (listing, group_id)).fetchall()
    if not inquiries:
        return 0
    conv_ids = sorted({row["buyer_conversation_id"] for row in inquiries})
    db.execute("""
        SELECT id FROM engagement.conversations
        WHERE id = ANY(%s)
        ORDER BY id ASC
        FOR UPDATE
        """, (conv_ids,)).fetchall()
    for row in inquiries:
        conv_id = row["buyer_conversation_id"]
        message_id = uuid4()
        next_seq = db.execute("""
            SELECT COALESCE(MAX(sequence_no), 0) + 1 AS seq
            FROM engagement.messages
            WHERE conversation_id = %s
            """, (conv_id,)).fetchone()["seq"]
        db.execute("""
            INSERT INTO engagement.messages
                (id, conversation_id, turn_id, sequence_no, message_kind, write_action_id, body, reply_actions)
            VALUES (%s, %s, NULL, %s, %s, %s, NULL, NULL)
            """, (message_id, conv_id, next_seq, message_kind, uuid4()))
        db.execute("""
            INSERT INTO engagement.inquiry_deliveries
                (inquiry_id, resolution_id, group_id, conversation_id, message_id)
            VALUES (%s, %s, %s, %s, %s)
            """, (row["id"], resolution_id, group_id, conv_id, message_id))
    db.execute("UPDATE engagement.conversations SET updated_at = now() WHERE id = ANY(%s)", (conv_ids,))
    return len(inquiries)


def _replay_shared_answer(db, seller, listing, proposal_id, action_id):
    shared = db.execute("""
        SELECT sa.id, sa.listing_id, sa.fact_key, sa.proposal_id, sa.applied_revision_id,
               sa.supersedes_answer_id, sa.shared_at, ap.group_id,
               ir.id AS resolution_id,
               (SELECT count(*) FROM engagement.inquiry_deliveries idel
                WHERE idel.resolution_id = ir.id) AS delivered_count
        FROM engagement.shared_answers sa
        JOIN engagement.answer_proposals ap ON ap.id = sa.proposal_id
        LEFT JOIN engagement.inquiry_resolutions ir ON ir.answer_id = sa.id
        WHERE sa.shared_by_account_id = %s AND sa.share_action_id = %s
        """, (seller, action_id)).fetchone()
    if shared is None:
        return None
    if shared["listing_id"] != listing or shared["proposal_id"] != proposal_id:
        raise HTTPException(409, "Action ID belongs to another answer share")
    return SharedAnswerOut(**shared)


def share_answer(db, seller, listing, proposal_id, command):
    with db.transaction():
        owned = db.execute(
            "SELECT property.lock_owned_listing_for_inquiry(%s, %s) AS owned",
            (listing, seller),
        ).fetchone()["owned"]
        if not owned:
            raise HTTPException(404, "Listing unavailable")

        replay = _replay_shared_answer(db, seller, listing, proposal_id, command.action_id)
        if replay is not None:
            return replay

        if db.execute(
            "SELECT 1 FROM engagement.inquiry_resolutions WHERE seller_account_id = %s AND action_id = %s",
            (seller, command.action_id),
        ).fetchone():
            raise HTTPException(409, "Action ID belongs to another inquiry decision")

        proposal = db.execute("""
            SELECT id, listing_id, fact_key, group_id, wording, fact_version_id,
                   reviewed_evidence, reviewed_revision_id
            FROM engagement.answer_proposals
            WHERE id = %s AND listing_id = %s AND seller_account_id = %s AND action_id IS NOT NULL
            """, (proposal_id, listing, seller)).fetchone()
        if proposal is None:
            raise HTTPException(404, "Answer proposal unavailable")

        if db.execute(
            "SELECT 1 FROM engagement.shared_answers WHERE proposal_id = %s",
            (proposal_id,),
        ).fetchone():
            raise HTTPException(409, "This answer proposal has already been shared")

        group_id = proposal["group_id"]
        if group_id is not None:
            group = db.execute("""
                SELECT id, status FROM engagement.inquiry_groups
                WHERE id = %s AND listing_id = %s FOR UPDATE
                """, (group_id, listing)).fetchone()
            if group is None:
                raise HTTPException(404, "Inquiry group unavailable")
            if group["status"] != "pending":
                raise HTTPException(409, "This inquiry group has already been resolved")

        try:
            applied_revision_id = db.execute(
                "SELECT property.apply_inquiry_answer(%s, %s, %s, %s, %s, %s) AS id",
                (
                    listing,
                    seller,
                    proposal["reviewed_revision_id"],
                    proposal["fact_key"],
                    proposal["fact_version_id"],
                    Jsonb(proposal["reviewed_evidence"]),
                ),
            ).fetchone()["id"]
        except errors.NoDataFound:
            raise HTTPException(404, "Listing unavailable") from None
        except errors.SerializationFailure:
            raise HTTPException(
                409,
                "The draft changed for this fact. Review a new answer against the latest draft before sharing.",
            ) from None
        except (errors.InvalidParameterValue, errors.CheckViolation):
            raise HTTPException(422, "Check the answer value against the current draft") from None

        current = db.execute("""
            SELECT answer_id FROM engagement.current_answers
            WHERE listing_id = %s AND fact_key = %s FOR UPDATE
            """, (listing, proposal["fact_key"])).fetchone()
        supersedes_id = current["answer_id"] if current else None
        answer_id = uuid4()
        shared_at = db.execute("""
            INSERT INTO engagement.shared_answers
                (id, listing_id, fact_key, proposal_id, applied_revision_id,
                 supersedes_answer_id, shared_by_account_id, share_action_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING shared_at
            """, (
            answer_id, listing, proposal["fact_key"], proposal_id, applied_revision_id,
            supersedes_id, seller, command.action_id,
        )).fetchone()["shared_at"]
        db.execute("""
            INSERT INTO engagement.current_answers (listing_id, fact_key, answer_id)
            VALUES (%s, %s, %s)
            ON CONFLICT (listing_id, fact_key)
            DO UPDATE SET answer_id = EXCLUDED.answer_id
            """, (listing, proposal["fact_key"], answer_id))

        resolution_id = None
        delivered_count = 0
        if group_id is not None:
            resolution_id = uuid4()
            db.execute("""
                INSERT INTO engagement.inquiry_resolutions
                    (id, listing_id, fact_key, group_id, seller_account_id, action_id, outcome, answer_id)
                VALUES (%s, %s, %s, %s, %s, %s, 'answered', %s)
                """, (resolution_id, listing, proposal["fact_key"], group_id, seller, command.action_id, answer_id))
            db.execute(
                "UPDATE engagement.inquiry_groups SET status = 'answered' WHERE id = %s AND listing_id = %s",
                (group_id, listing),
            )
            delivered_count = deliver_to_group(db, listing, group_id, resolution_id, "shared_answer")

        return SharedAnswerOut(
            id=answer_id,
            listing_id=listing,
            fact_key=proposal["fact_key"],
            proposal_id=proposal_id,
            applied_revision_id=applied_revision_id,
            supersedes_answer_id=supersedes_id,
            shared_at=shared_at,
            group_id=group_id,
            resolution_id=resolution_id,
            delivered_count=delivered_count,
        )


def decline_group(db, seller, listing, group_id, command):
    with db.transaction():
        owned = db.execute(
            "SELECT property.lock_owned_listing_for_inquiry(%s, %s) AS owned",
            (listing, seller),
        ).fetchone()["owned"]
        if not owned:
            raise HTTPException(404, "Listing unavailable")

        if db.execute(
            "SELECT 1 FROM engagement.shared_answers WHERE shared_by_account_id = %s AND share_action_id = %s",
            (seller, command.action_id),
        ).fetchone():
            raise HTTPException(409, "Action ID belongs to another answer share")

        replay = db.execute("""
            SELECT ir.id AS resolution_id, ir.listing_id, ir.group_id, ir.fact_key,
                   ir.outcome, ir.resolved_at,
                   (SELECT count(*) FROM engagement.inquiry_deliveries idel
                    WHERE idel.resolution_id = ir.id) AS delivered_count
            FROM engagement.inquiry_resolutions ir
            WHERE ir.seller_account_id = %s AND ir.action_id = %s
            """, (seller, command.action_id)).fetchone()
        if replay is not None:
            if replay["listing_id"] != listing or replay["group_id"] != group_id or replay["outcome"] != "declined":
                raise HTTPException(409, "Action ID belongs to another inquiry decision")
            return DeclinedInquiryOut(**replay)

        group = db.execute("""
            SELECT id, fact_key, status FROM engagement.inquiry_groups
            WHERE id = %s AND listing_id = %s FOR UPDATE
            """, (group_id, listing)).fetchone()
        if group is None:
            raise HTTPException(404, "Inquiry group unavailable")
        if group["status"] != "pending":
            raise HTTPException(409, "This inquiry group has already been resolved")

        resolution_id = uuid4()
        resolved_at = db.execute("""
            INSERT INTO engagement.inquiry_resolutions
                (id, listing_id, fact_key, group_id, seller_account_id, action_id, outcome, answer_id)
            VALUES (%s, %s, %s, %s, %s, %s, 'declined', NULL)
            RETURNING resolved_at
            """, (resolution_id, listing, group["fact_key"], group_id, seller, command.action_id)).fetchone()["resolved_at"]
        db.execute(
            "UPDATE engagement.inquiry_groups SET status = 'declined' WHERE id = %s AND listing_id = %s",
            (group_id, listing),
        )
        delivered_count = deliver_to_group(db, listing, group_id, resolution_id, "inquiry_status")
        return DeclinedInquiryOut(
            resolution_id=resolution_id,
            listing_id=listing,
            group_id=group_id,
            fact_key=group["fact_key"],
            resolved_at=resolved_at,
            delivered_count=delivered_count,
        )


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
                SELECT p.id, p.listing_id, p.action_id, p.group_id, p.conversation_id, p.reviewed_revision_id,
                       p.fact_key, p.wording, p.reviewed_evidence AS evidence, p.fact_version_id,
                       sa.id AS shared_answer_id, sa.applied_revision_id
                FROM engagement.answer_proposals p
                LEFT JOIN engagement.shared_answers sa ON sa.proposal_id = p.id
                WHERE p.listing_id=%s AND p.seller_account_id=%s AND p.id=%s AND p.action_id IS NOT NULL
                """, (listing_id, seller, proposal_id)).fetchone()
            if row is None:
                raise HTTPException(404, "Answer proposal unavailable")
            return AnswerProposal(**row)

    @router.post("/{listing_id}/proposals/{proposal_id}/share")
    def share(listing_id: UUID, proposal_id: UUID, command: SellerDecisionAction,
              request: Request) -> SharedAnswerOut:
        seller = require_actor(request, {"frontend", "agent"})
        with store.transaction() as db:
            return share_answer(db, seller, listing_id, proposal_id, command)

    @router.post("/{listing_id}/groups/{group_id}/decline")
    def decline(listing_id: UUID, group_id: UUID, command: SellerDecisionAction,
                request: Request) -> DeclinedInquiryOut:
        seller = require_actor(request, {"frontend", "agent"})
        with store.transaction() as db:
            return decline_group(db, seller, listing_id, group_id, command)

    return router
