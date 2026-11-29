"""Seller conversation scope and transactional turn lifecycle."""

from contextlib import contextmanager
from uuid import uuid4

import psycopg
from fastapi import HTTPException
from psycopg.rows import dict_row

from project.shared.seller_chat import Claim, Conversation, HISTORY_PAGE_SIZE, History, Message, TurnResult
from . import seller_proposals as proposals


class SellerChatStore:
    def __init__(self, database_url):
        self.database_url = database_url

    @contextmanager
    def transaction(self):
        try:
            with psycopg.connect(self.database_url, row_factory=dict_row, connect_timeout=3,
                                 options="-c statement_timeout=5000") as db:
                yield db
        except psycopg.Error:
            raise HTTPException(503, "Chat store unavailable") from None

    def open(self, account, listing):
        with self.transaction() as db:
            db.execute("""
                INSERT INTO engagement.conversations (id, listing_id, participant_account_id, chat_kind)
                VALUES (%s, %s, %s, 'seller_listing')
                ON CONFLICT (listing_id, participant_account_id, chat_kind) DO NOTHING
            """, (uuid4(), listing, account))
            row = db.execute("""
                SELECT id FROM engagement.conversations
                WHERE listing_id=%s AND participant_account_id=%s AND chat_kind='seller_listing'
            """, (listing, account)).fetchone()
            return Conversation(conversation_id=row["id"])

    def history(self, account, listing, conversation, before):
        with self.transaction() as db:
            require_scope(db, account, listing, conversation)
            rows = db.execute("""
                SELECT m.turn_id, m.sequence_no, m.message_kind AS kind,
                       m.body, t.status AS turn_status,
                       CASE WHEN m.message_kind='user_text' THEN t.client_action_id END AS client_action_id,
                       CASE WHEN m.message_kind='agent_reply' THEN t.seller_follow_up END AS follow_up,
                       to_jsonb(p) - 'conversation_id' AS proposal,
                       a.id AS answer_proposal_id
                FROM engagement.messages m JOIN engagement.turns t
                    ON (t.conversation_id, t.id) = (m.conversation_id, m.turn_id)
                LEFT JOIN engagement.seller_proposals p
                    ON (p.conversation_id, p.turn_id) = (t.conversation_id, t.id)
                    AND m.message_kind='agent_reply'
                LEFT JOIN engagement.messages card ON card.conversation_id = m.conversation_id
                    AND card.turn_id = m.turn_id AND card.message_kind = 'share_card' AND m.message_kind='agent_reply'
                LEFT JOIN engagement.answer_proposals a ON a.share_card_message_id = card.id
                WHERE m.conversation_id=%s AND (%s::bigint IS NULL OR m.sequence_no < %s)
                  AND m.message_kind IN ('user_text', 'agent_reply')
                ORDER BY m.sequence_no DESC LIMIT %s
            """, (conversation, before, before, HISTORY_PAGE_SIZE + 1)).fetchall()
        page = rows[:HISTORY_PAGE_SIZE]
        for row in page:
            row["proposal"] = proposals.from_row(row["proposal"], listing)
        return History(conversation_id=conversation, messages=[Message(**row) for row in reversed(page)],
                       next_before=page[-1]["sequence_no"] if len(rows) > HISTORY_PAGE_SIZE else None)

    def claim(self, account, listing, conversation, command):
        with self.transaction() as db:
            require_scope(db, account, listing, conversation, lock=True)
            existing = db.execute("""
                SELECT t.id, t.status, u.body AS submitted, a.body AS reply, t.seller_follow_up,
                       to_jsonb(p) - 'conversation_id' AS proposal
                FROM engagement.turns t
                JOIN engagement.messages u ON (u.conversation_id, u.turn_id)=(t.conversation_id,t.id)
                    AND u.message_kind='user_text'
                LEFT JOIN engagement.messages a ON (a.conversation_id, a.turn_id)=(t.conversation_id,t.id)
                    AND a.message_kind='agent_reply'
                LEFT JOIN engagement.seller_proposals p ON (p.conversation_id,p.turn_id)=(t.conversation_id,t.id)
                WHERE t.conversation_id=%s AND t.client_action_id=%s
            """, (conversation, command.client_action_id)).fetchone()
            if existing and existing["submitted"] != command.text:
                raise HTTPException(409, "Action already used for different text")
            if existing and existing["status"] == "completed":
                return Claim(turn_id=existing["id"], status="completed", reply=existing["reply"],
                             proposal=proposals.from_row(existing["proposal"], listing),
                             follow_up=existing["seller_follow_up"])

            latest = db.execute("""
                SELECT t.id, t.status, t.claim_expires_at > clock_timestamp() AS active
                FROM engagement.messages m JOIN engagement.turns t
                    ON (t.conversation_id, t.id) = (m.conversation_id, m.turn_id)
                WHERE m.conversation_id=%s AND m.message_kind='user_text'
                ORDER BY m.sequence_no DESC LIMIT 1
            """, (conversation,)).fetchone()
            if existing and (latest is None or existing["id"] != latest["id"]):
                raise HTTPException(409, "Turn was superseded")
            if latest and latest["active"]:
                if existing:
                    return Claim(turn_id=existing["id"], status="running")
                raise HTTPException(409, "Another turn is running")

            if existing:
                turn_id = existing["id"]
            else:
                if latest and latest["status"] in ("pending", "running"):
                    clear_claim(db, conversation, latest["id"], "failed")
                turn_id = uuid4()
                db.execute("""
                    INSERT INTO engagement.turns (id, conversation_id, client_action_id, status)
                    VALUES (%s, %s, %s, 'pending')
                """, (turn_id, conversation, command.client_action_id))
                append_message(db, conversation, turn_id, "user_text", command.text)

            token = uuid4()
            db.execute("""
                UPDATE engagement.turns SET status='running', finished_at=NULL,
                    claim_token=%s, claim_expires_at=clock_timestamp()+interval '30 seconds'
                WHERE conversation_id=%s AND id=%s
            """, (token, conversation, turn_id))
            previous = db.execute("""
                SELECT t.seller_follow_up
                FROM engagement.messages m JOIN engagement.turns t
                    ON (m.conversation_id, m.turn_id)=(t.conversation_id,t.id)
                WHERE m.conversation_id=%s AND m.message_kind='agent_reply' AND t.status='completed'
                ORDER BY m.sequence_no DESC LIMIT 1
            """, (conversation,)).fetchone()
            return Claim(turn_id=turn_id, status="running", claim_token=token,
                         previous_follow_up=previous["seller_follow_up"] if previous else None)

    def finish(self, account, listing, conversation, turn_id, command):
        with self.transaction() as db:
            require_scope(db, account, listing, conversation, lock=True)
            status = "failed" if command.reply is None else "completed"
            updated = db.execute("""
                UPDATE engagement.turns SET status=%s, finished_at=clock_timestamp(),
                    claim_token=NULL, claim_expires_at=NULL, seller_follow_up=%s
                WHERE conversation_id=%s AND id=%s AND status='running'
                  AND claim_token=%s AND claim_expires_at > clock_timestamp()
                RETURNING id
            """, (status, command.follow_up, conversation, turn_id, command.claim_token)).fetchone()
            if updated is None:
                raise HTTPException(409, "Turn claim is no longer current")
            if command.reply is not None:
                append_message(db, conversation, turn_id, "agent_reply", command.reply)
                proposal = proposals.create(db, listing, conversation, turn_id, command.proposal) if command.proposal else None
                return TurnResult(turn_id=turn_id, status="completed", reply=command.reply,
                                  proposal=proposal, follow_up=command.follow_up)
            return None

    def get_proposal(self, account, listing, conversation, proposal):
        with self.transaction() as db:
            require_scope(db, account, listing, conversation)
            return proposals.get(db, listing, conversation, proposal)

    def decide_proposal(self, account, listing, conversation, proposal, command):
        with self.transaction() as db:
            require_scope(db, account, listing, conversation)
            return proposals.decide(db, listing, conversation, proposal, command.decision)

    def finalize_proposal(self, account, listing, conversation, proposal, command):
        with self.transaction() as db:
            require_scope(db, account, listing, conversation)
            return proposals.finalize(db, listing, conversation, proposal, command)


def require_scope(db, account, listing, conversation, *, lock=False):
    row = db.execute("""
        SELECT id FROM engagement.conversations WHERE id=%s AND listing_id=%s
            AND participant_account_id=%s AND chat_kind='seller_listing'
    """, (conversation, listing, account)).fetchone()
    if row is None:
        raise HTTPException(404, "Conversation unavailable")
    if lock:
        # Serialize writers without granting UPDATE on conversation identity columns.
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                   (f"engagement.turn:{conversation}",))


def clear_claim(db, conversation, turn_id, status):
    db.execute("""
        UPDATE engagement.turns SET status=%s, finished_at=clock_timestamp(),
            claim_token=NULL, claim_expires_at=NULL WHERE conversation_id=%s AND id=%s
    """, (status, conversation, turn_id))


def append_message(db, conversation, turn_id, kind, text):
    message_id = uuid4()
    db.execute("""
        INSERT INTO engagement.messages (id, conversation_id, turn_id, sequence_no,
                                         message_kind, write_action_id, body)
        SELECT %s, %s, %s, coalesce(max(sequence_no), 0)+1, %s, %s, %s
        FROM engagement.messages WHERE conversation_id=%s
    """, (message_id, conversation, turn_id, kind, uuid4(), text, conversation))
    return message_id
