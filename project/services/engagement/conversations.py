"""Durable buyer/property conversations, single-active-turn claims, and ordered transcripts."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from project.services.engagement.accounts import AccountStoreUnavailable
from project.services.engagement.inquiries import inquiry_routes
from project.shared.inquiries import InquiryProgress
from project.shared.inquiry_answers import CurrentAnswerOut


NO_STORE = {"Cache-Control": "no-store"}
RECENT_HISTORY_LIMIT = 20


class ChatModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, hide_input_in_errors=True)


class OpenBuyerConversation(ChatModel):
    listing_id: UUID


class ClaimTurn(ChatModel):
    listing_id: UUID
    client_action_id: UUID
    user_text: Annotated[str, Field(min_length=1, max_length=1000)]
    claim_ttl_seconds: Annotated[int, Field(ge=5, le=60)] = 20


class CompleteTurn(ChatModel):
    listing_id: UUID
    claim_token: UUID
    reply_body: Annotated[str, Field(min_length=1, max_length=4000)]
    reply_actions: dict | None = None


class FailTurn(ChatModel):
    listing_id: UUID
    claim_token: UUID
    failure_code: Annotated[str, Field(min_length=1, max_length=64)]


class ConversationOut(BaseModel):
    id: UUID
    listing_id: UUID
    participant_account_id: UUID
    chat_kind: Literal["buyer_property", "seller_listing"]
    created_at: datetime


class TurnOut(BaseModel):
    id: UUID
    conversation_id: UUID
    client_action_id: UUID
    status: Literal["pending", "running", "completed", "failed"]
    attempt_no: int
    failure_code: str | None = None
    created_at: datetime
    finished_at: datetime | None = None


class DisclosureNoticeOut(BaseModel):
    request_id: UUID
    request_kind: Literal["phone", "exact_location"]
    notice_status: Literal["pending", "granted", "declined"]
    current_status: Literal["pending", "granted", "declined"]
    decision_id: UUID | None = None


class InquiryDeliveryOut(BaseModel):
    inquiry_id: UUID
    group_id: UUID
    resolution_id: UUID
    fact_key: str
    display_name: str
    original_question: str
    outcome: Literal["answered", "declined"]
    answer_id: UUID | None = None
    applied_revision_id: UUID | None = None
    wording: str | None = None
    resolved_at: datetime


class MessageOut(BaseModel):
    id: UUID
    conversation_id: UUID
    turn_id: UUID | None = None
    client_action_id: UUID | None = None
    sequence_no: int
    message_kind: str
    body: str | None = None
    reply_actions: dict | None = None
    disclosure_notice: DisclosureNoticeOut | None = None
    inquiry: InquiryProgress | None = None
    inquiry_delivery: InquiryDeliveryOut | None = None
    created_at: datetime


class ConversationHistoryOut(BaseModel):
    conversation: ConversationOut
    messages: list[MessageOut]
    latest_turn: TurnOut | None = None


class ClaimTurnOut(BaseModel):
    state: Literal["claimed", "completed"]
    conversation_id: UUID
    claim_token: UUID | None = None
    turn: TurnOut
    user_message: MessageOut
    reply_message: MessageOut | None = None
    recent_messages: list[MessageOut] = Field(default_factory=list)
    current_answers: dict[str, CurrentAnswerOut] = Field(default_factory=dict)


class TurnCompletionOut(BaseModel):
    turn: TurnOut
    user_message: MessageOut
    reply_message: MessageOut


class ConversationStore:
    def __init__(self, database_url: str) -> None:
        self._database_url = database_url

    def _connect(self):
        return psycopg.connect(
            self._database_url,
            connect_timeout=3,
            options="-c statement_timeout=5000",
            row_factory=dict_row,
        )

    def open_buyer_property(self, account_id: UUID, listing_id: UUID) -> ConversationOut:
        try:
            with self._connect() as db:
                db.isolation_level = psycopg.IsolationLevel.READ_COMMITTED
                row = db.execute(
                    """INSERT INTO engagement.conversations (id, listing_id, participant_account_id, chat_kind)
                       VALUES (%s, %s, %s, 'buyer_property')
                       ON CONFLICT (listing_id, participant_account_id, chat_kind) DO NOTHING
                       RETURNING id, listing_id, participant_account_id, chat_kind, created_at""",
                    (uuid4(), listing_id, account_id),
                ).fetchone()
                if row is None:
                    row = db.execute(
                        """SELECT id, listing_id, participant_account_id, chat_kind, created_at
                           FROM engagement.conversations
                           WHERE listing_id=%s AND participant_account_id=%s AND chat_kind='buyer_property'""",
                        (listing_id, account_id),
                    ).fetchone()
                if row is None:
                    raise AccountStoreUnavailable
                return ConversationOut.model_validate(row)
        except psycopg.Error:
            raise AccountStoreUnavailable from None

    def _lock_buyer_conversation(self, db, conversation_id: UUID, account_id: UUID,
                                 listing_id: UUID | None = None) -> dict:
        row = db.execute(
            """SELECT id, listing_id, participant_account_id, chat_kind, created_at
               FROM engagement.conversations
               WHERE id=%s
               FOR UPDATE""",
            (conversation_id,),
        ).fetchone()
        if (row is None or row["participant_account_id"] != account_id
                or row["chat_kind"] != "buyer_property"
                or (listing_id is not None and row["listing_id"] != listing_id)):
            raise HTTPException(404, "Conversation unavailable", headers=NO_STORE)
        return row

    def _message_fields(self) -> str:
        return "id, conversation_id, turn_id, sequence_no, message_kind, body, reply_actions, created_at"

    def _to_message_out(self, row: dict) -> MessageOut:
        notice = None
        if row["message_kind"] == "disclosure_status" and row.get("disclosure_request_id"):
            notice = DisclosureNoticeOut(
                request_id=row["disclosure_request_id"],
                request_kind=row["disclosure_request_kind"],
                notice_status=row.get("disclosure_decision_outcome") or "pending",
                current_status=row["disclosure_current_status"],
                decision_id=row.get("disclosure_decision_id"),
            )
        delivery = None
        if row["message_kind"] in ("shared_answer", "inquiry_status") and row.get("delivery_resolution_id"):
            delivery = InquiryDeliveryOut(
                inquiry_id=row["delivery_inquiry_id"],
                group_id=row["delivery_group_id"],
                resolution_id=row["delivery_resolution_id"],
                fact_key=row["delivery_fact_key"],
                display_name=row["delivery_display_name"],
                original_question=row["delivery_original_question"],
                outcome=row["delivery_outcome"],
                answer_id=row.get("delivery_answer_id"),
                applied_revision_id=row.get("delivery_applied_revision_id"),
                wording=row.get("delivery_wording"),
                resolved_at=row["delivery_resolved_at"],
            )
        return MessageOut(
            id=row["id"],
            conversation_id=row["conversation_id"],
            turn_id=row.get("turn_id"),
            client_action_id=row.get("client_action_id"),
            sequence_no=row["sequence_no"],
            message_kind=row["message_kind"],
            body=row.get("body"),
            reply_actions=row.get("reply_actions"),
            disclosure_notice=notice,
            inquiry=(InquiryProgress(inquiry_id=row["inquiry_id"], status=row["inquiry_status"])
                     if row.get("inquiry_id") else None),
            inquiry_delivery=delivery,
            created_at=row["created_at"],
        )

    def _current_answers(self, db, listing_id: UUID) -> dict[str, CurrentAnswerOut]:
        rows = db.execute(
            """SELECT ca.fact_key, sa.id AS answer_id, sa.applied_revision_id,
                      ap.fact_version_id, ap.wording, ap.reviewed_evidence AS evidence, sa.shared_at
               FROM engagement.current_answers ca
               JOIN engagement.shared_answers sa ON sa.id = ca.answer_id
               JOIN engagement.answer_proposals ap ON ap.id = sa.proposal_id
               WHERE ca.listing_id = %s AND ap.reviewed_evidence IS NOT NULL
               ORDER BY ca.fact_key""",
            (listing_id,),
        ).fetchall()
        return {row["fact_key"]: CurrentAnswerOut.model_validate(row) for row in rows}

    def _turn_fields(self) -> str:
        return "id, conversation_id, client_action_id, status, attempt_no, failure_code, created_at, finished_at"

    def get_history(self, account_id: UUID, conversation_id: UUID,
                    listing_id: UUID | None = None) -> ConversationHistoryOut:
        try:
            with self._connect() as db:
                conv = db.execute(
                    """SELECT id, listing_id, participant_account_id, chat_kind, created_at
                       FROM engagement.conversations
                       WHERE id=%s AND participant_account_id=%s AND chat_kind='buyer_property'""",
                    (conversation_id, account_id),
                ).fetchone()
                if conv is None or (listing_id is not None and conv["listing_id"] != listing_id):
                    raise HTTPException(404, "Conversation unavailable", headers=NO_STORE)
                messages = db.execute(
                    """SELECT m.id, m.conversation_id, m.turn_id, t.client_action_id,
                              m.sequence_no, m.message_kind, m.body, m.reply_actions, m.created_at,
                              m.disclosure_request_id, m.disclosure_decision_id,
                              dr.request_kind AS disclosure_request_kind,
                              dr.status AS disclosure_current_status,
                              dd.outcome AS disclosure_decision_outcome,
                              i.id AS inquiry_id, g.status AS inquiry_status,
                              idel.inquiry_id AS delivery_inquiry_id,
                              idel.group_id AS delivery_group_id,
                              idel.resolution_id AS delivery_resolution_id,
                              ir.fact_key AS delivery_fact_key,
                              fd.display_name AS delivery_display_name,
                              di.original_question AS delivery_original_question,
                              ir.outcome AS delivery_outcome,
                              ir.answer_id AS delivery_answer_id,
                              sa.applied_revision_id AS delivery_applied_revision_id,
                              ap.wording AS delivery_wording,
                              ir.resolved_at AS delivery_resolved_at
                       FROM engagement.messages m
                       LEFT JOIN engagement.turns t ON t.id=m.turn_id
                       LEFT JOIN engagement.disclosure_requests dr ON dr.id=m.disclosure_request_id
                       LEFT JOIN engagement.disclosure_decisions dd ON dd.id=m.disclosure_decision_id
                       LEFT JOIN engagement.inquiries i ON i.buyer_conversation_id=m.conversation_id AND i.offer_message_id=m.id
                       LEFT JOIN engagement.inquiry_groups g ON g.id=i.group_id
                       LEFT JOIN engagement.inquiry_deliveries idel ON idel.conversation_id=m.conversation_id AND idel.message_id=m.id
                       LEFT JOIN engagement.inquiries di ON di.id=idel.inquiry_id
                       LEFT JOIN engagement.inquiry_resolutions ir ON ir.id=idel.resolution_id
                       LEFT JOIN property.fact_definitions fd ON fd.fact_key=ir.fact_key
                       LEFT JOIN engagement.shared_answers sa ON sa.id=ir.answer_id
                       LEFT JOIN engagement.answer_proposals ap ON ap.id=sa.proposal_id
                       WHERE m.conversation_id=%s
                       ORDER BY m.sequence_no ASC""",
                    (conversation_id,),
                ).fetchall()
                latest_turn = db.execute(
                    f"""SELECT {self._turn_fields()}
                        FROM engagement.turns
                        WHERE conversation_id=%s
                        ORDER BY created_at DESC, id DESC
                        LIMIT 1""",
                    (conversation_id,),
                ).fetchone()
                return ConversationHistoryOut(
                    conversation=ConversationOut.model_validate(conv),
                    messages=[self._to_message_out(m) for m in messages],
                    latest_turn=TurnOut.model_validate(latest_turn) if latest_turn else None,
                )
        except psycopg.Error:
            raise AccountStoreUnavailable from None

    def claim_turn(self, account_id: UUID, conversation_id: UUID, command: ClaimTurn) -> ClaimTurnOut:
        try:
            with self._connect() as db:
                db.isolation_level = psycopg.IsolationLevel.READ_COMMITTED
                with db.transaction():
                    self._lock_buyer_conversation(db, conversation_id, account_id, command.listing_id)
                    existing = db.execute(
                        f"""SELECT {self._turn_fields()}, claim_token,
                                   (claim_expires_at <= now()) AS claim_expired
                            FROM engagement.turns
                            WHERE conversation_id=%s AND client_action_id=%s
                            FOR UPDATE""",
                        (conversation_id, command.client_action_id),
                    ).fetchone()
                    if existing is not None:
                        user_msg = db.execute(
                            f"""SELECT {self._message_fields()}
                                FROM engagement.messages
                                WHERE conversation_id=%s AND turn_id=%s AND message_kind='user_text'""",
                            (conversation_id, existing["id"]),
                        ).fetchone()
                        if user_msg is None or user_msg["body"] != command.user_text:
                            raise HTTPException(409, "Action already used for different message text.", headers=NO_STORE)

                        if existing["status"] == "completed":
                            reply_msg = db.execute(
                                f"""SELECT {self._message_fields()}
                                    FROM engagement.messages
                                    WHERE conversation_id=%s AND turn_id=%s AND message_kind='agent_reply'""",
                                (conversation_id, existing["id"]),
                            ).fetchone()
                            if reply_msg is None:
                                raise AccountStoreUnavailable
                            return ClaimTurnOut(
                                state="completed",
                                conversation_id=conversation_id,
                                turn=TurnOut.model_validate(existing),
                                user_message=MessageOut.model_validate(user_msg),
                                reply_message=MessageOut.model_validate(reply_msg),
                            )

                        if existing["status"] == "running" and not existing["claim_expired"]:
                            raise HTTPException(409, "Turn is currently in progress.", headers=NO_STORE)

                        if existing["status"] == "failed":
                            latest = db.execute(
                                """SELECT id FROM engagement.turns
                                   WHERE conversation_id=%s
                                   ORDER BY created_at DESC, id DESC
                                   LIMIT 1""",
                                (conversation_id,),
                            ).fetchone()
                            if latest is None or latest["id"] != existing["id"]:
                                raise HTTPException(409, "A newer turn has already started.", headers=NO_STORE)

                        claim_token = uuid4()
                        turn_row = db.execute(
                            f"""UPDATE engagement.turns
                                SET status='running', finished_at=NULL, failure_code=NULL,
                                    claim_token=%s,
                                    claim_expires_at=now() + make_interval(secs => %s),
                                    attempt_no=attempt_no + 1
                                WHERE id=%s
                                RETURNING {self._turn_fields()}""",
                            (claim_token, command.claim_ttl_seconds, existing["id"]),
                        ).fetchone()
                    else:
                        active = db.execute(
                            """SELECT id, (claim_expires_at <= now()) AS claim_expired
                               FROM engagement.turns
                               WHERE conversation_id=%s AND active_slot IS TRUE
                               FOR UPDATE""",
                            (conversation_id,),
                        ).fetchone()
                        if active is not None:
                            if not active["claim_expired"]:
                                raise HTTPException(409, "Another turn is already in progress.", headers=NO_STORE)
                            db.execute(
                                """UPDATE engagement.turns
                                   SET status='failed', finished_at=now(), failure_code='superseded',
                                       claim_token=NULL, claim_expires_at=NULL
                                   WHERE id=%s""",
                                (active["id"],),
                            )

                        next_seq = db.execute(
                            """SELECT COALESCE(MAX(sequence_no), 0) + 1 AS seq
                               FROM engagement.messages
                               WHERE conversation_id=%s""",
                            (conversation_id,),
                        ).fetchone()["seq"]
                        turn_id = uuid4()
                        claim_token = uuid4()
                        turn_row = db.execute(
                            f"""INSERT INTO engagement.turns
                                (id, conversation_id, client_action_id, status, claim_token, claim_expires_at, attempt_no)
                                VALUES (%s, %s, %s, 'running', %s, now() + make_interval(secs => %s), 1)
                                RETURNING {self._turn_fields()}""",
                            (turn_id, conversation_id, command.client_action_id, claim_token,
                             command.claim_ttl_seconds),
                        ).fetchone()
                        user_msg = db.execute(
                            f"""INSERT INTO engagement.messages
                                (id, conversation_id, turn_id, sequence_no, message_kind, write_action_id, body)
                                VALUES (%s, %s, %s, %s, 'user_text', %s, %s)
                                RETURNING {self._message_fields()}""",
                            (uuid4(), conversation_id, turn_id, next_seq, uuid4(), command.user_text),
                        ).fetchone()

                    prior = db.execute(
                        f"""SELECT {self._message_fields()}
                            FROM engagement.messages
                            WHERE conversation_id=%s AND sequence_no < %s
                            ORDER BY sequence_no DESC
                            LIMIT %s""",
                        (conversation_id, user_msg["sequence_no"], RECENT_HISTORY_LIMIT),
                    ).fetchall()
                    prior.reverse()
                    return ClaimTurnOut(
                        state="claimed",
                        conversation_id=conversation_id,
                        claim_token=claim_token,
                        turn=TurnOut.model_validate(turn_row),
                        user_message=MessageOut.model_validate(user_msg),
                        recent_messages=[MessageOut.model_validate(m) for m in prior],
                        current_answers=self._current_answers(db, command.listing_id),
                    )
        except psycopg.Error:
            raise AccountStoreUnavailable from None

    def complete_turn(self, account_id: UUID, conversation_id: UUID, turn_id: UUID,
                      command: CompleteTurn) -> TurnCompletionOut:
        try:
            with self._connect() as db:
                db.isolation_level = psycopg.IsolationLevel.READ_COMMITTED
                with db.transaction():
                    self._lock_buyer_conversation(db, conversation_id, account_id, command.listing_id)
                    turn = db.execute(
                        f"""SELECT {self._turn_fields()}, claim_token,
                                   (claim_expires_at > now()) AS claim_valid
                            FROM engagement.turns
                            WHERE conversation_id=%s AND id=%s
                            FOR UPDATE""",
                        (conversation_id, turn_id),
                    ).fetchone()
                    if turn is None:
                        raise HTTPException(404, "Turn unavailable", headers=NO_STORE)
                    if (turn["status"] != "running" or turn["claim_token"] != command.claim_token
                            or not turn["claim_valid"]):
                        raise HTTPException(409, "Turn claim is no longer active.", headers=NO_STORE)

                    next_seq = db.execute(
                        """SELECT COALESCE(MAX(sequence_no), 0) + 1 AS seq
                           FROM engagement.messages
                           WHERE conversation_id=%s""",
                        (conversation_id,),
                    ).fetchone()["seq"]
                    reply_msg = db.execute(
                        f"""INSERT INTO engagement.messages
                            (id, conversation_id, turn_id, sequence_no, message_kind, write_action_id, body, reply_actions)
                            VALUES (%s, %s, %s, %s, 'agent_reply', %s, %s, %s)
                            RETURNING {self._message_fields()}""",
                        (uuid4(), conversation_id, turn_id, next_seq, uuid4(), command.reply_body,
                         Jsonb(command.reply_actions) if command.reply_actions is not None else None),
                    ).fetchone()
                    updated_turn = db.execute(
                        f"""UPDATE engagement.turns
                            SET status='completed', finished_at=now(), claim_token=NULL,
                                claim_expires_at=NULL, failure_code=NULL
                            WHERE id=%s
                            RETURNING {self._turn_fields()}""",
                        (turn_id,),
                    ).fetchone()
                    user_msg = db.execute(
                        f"""SELECT {self._message_fields()}
                            FROM engagement.messages
                            WHERE conversation_id=%s AND turn_id=%s AND message_kind='user_text'""",
                        (conversation_id, turn_id),
                    ).fetchone()
                    return TurnCompletionOut(
                        turn=TurnOut.model_validate(updated_turn),
                        user_message=MessageOut.model_validate(user_msg),
                        reply_message=MessageOut.model_validate(reply_msg),
                    )
        except psycopg.Error:
            raise AccountStoreUnavailable from None

    def fail_turn(self, account_id: UUID, conversation_id: UUID, turn_id: UUID,
                  command: FailTurn) -> TurnOut:
        try:
            with self._connect() as db:
                db.isolation_level = psycopg.IsolationLevel.READ_COMMITTED
                with db.transaction():
                    self._lock_buyer_conversation(db, conversation_id, account_id, command.listing_id)
                    turn = db.execute(
                        f"""SELECT {self._turn_fields()}, claim_token
                            FROM engagement.turns
                            WHERE conversation_id=%s AND id=%s
                            FOR UPDATE""",
                        (conversation_id, turn_id),
                    ).fetchone()
                    if turn is None:
                        raise HTTPException(404, "Turn unavailable", headers=NO_STORE)
                    if turn["status"] != "running" or turn["claim_token"] != command.claim_token:
                        raise HTTPException(409, "Turn claim is no longer active.", headers=NO_STORE)
                    updated = db.execute(
                        f"""UPDATE engagement.turns
                            SET status='failed', finished_at=now(), claim_token=NULL,
                                claim_expires_at=NULL, failure_code=%s
                            WHERE id=%s
                            RETURNING {self._turn_fields()}""",
                        (command.failure_code, turn_id),
                    ).fetchone()
                    return TurnOut.model_validate(updated)
        except psycopg.Error:
            raise AccountStoreUnavailable from None


def conversation_routes(require_actor, store: ConversationStore) -> APIRouter:
    router = APIRouter(prefix="/conversations")
    router.include_router(inquiry_routes(require_actor, store._connect))

    def run_store(action):
        try:
            return action()
        except AccountStoreUnavailable:
            raise HTTPException(503, "Service unavailable", headers=NO_STORE) from None

    @router.post("/buyer-property")
    def open_buyer_property(command: OpenBuyerConversation, request: Request, response: Response) -> ConversationOut:
        account_id = require_actor(request, {"agent"})
        response.headers.update(NO_STORE)
        return run_store(lambda: store.open_buyer_property(account_id, command.listing_id))

    @router.get("/{conversation_id}")
    def read_history(conversation_id: UUID, request: Request, response: Response,
                     listing_id: UUID | None = Query(default=None)) -> ConversationHistoryOut:
        account_id = require_actor(request, {"frontend", "agent"})
        response.headers.update(NO_STORE)
        return run_store(lambda: store.get_history(account_id, conversation_id, listing_id))

    @router.post("/{conversation_id}/turns/claim")
    def claim_turn(conversation_id: UUID, command: ClaimTurn, request: Request,
                   response: Response) -> ClaimTurnOut:
        account_id = require_actor(request, {"agent"})
        response.headers.update(NO_STORE)
        return run_store(lambda: store.claim_turn(account_id, conversation_id, command))

    @router.post("/{conversation_id}/turns/{turn_id}/complete")
    def complete_turn(conversation_id: UUID, turn_id: UUID, command: CompleteTurn,
                      request: Request, response: Response) -> TurnCompletionOut:
        account_id = require_actor(request, {"agent"})
        response.headers.update(NO_STORE)
        return run_store(lambda: store.complete_turn(account_id, conversation_id, turn_id, command))

    @router.post("/{conversation_id}/turns/{turn_id}/fail")
    def fail_turn(conversation_id: UUID, turn_id: UUID, command: FailTurn,
                  request: Request, response: Response) -> TurnOut:
        account_id = require_actor(request, {"agent"})
        response.headers.update(NO_STORE)
        return run_store(lambda: store.fail_turn(account_id, conversation_id, turn_id, command))

    return router
