"""Buyer-specific private disclosure requests, seller selective grants, and protected result resolution."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
import psycopg
from psycopg.rows import dict_row

from project.services.engagement.accounts import AccountStoreUnavailable
from project.services.engagement.conversations import DisclosureNoticeOut, MessageOut
from project.services.engagement.property_client import PropertyClient


NO_STORE = {"Cache-Control": "no-store"}


class DisclosureModel(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class CreateDisclosureRequest(DisclosureModel):
    listing_id: UUID
    request_kind: Literal["phone", "exact_location"]
    action_id: UUID


class DecideDisclosureRequest(DisclosureModel):
    action_id: UUID
    outcome: Literal["granted", "declined"]
    private_detail_ids: list[UUID] | None = Field(default=None, max_length=10)


class DisclosureRequestOut(BaseModel):
    id: UUID
    listing_id: UUID
    buyer_account_id: UUID
    request_kind: Literal["phone", "exact_location"]
    status: Literal["pending", "granted", "declined"]
    requested_at: datetime
    decision_id: UUID | None = None
    outcome: Literal["granted", "declined"] | None = None
    decided_at: datetime | None = None
    granted_detail_ids: list[UUID] = Field(default_factory=list)


class CreateDisclosureOut(BaseModel):
    request: DisclosureRequestOut
    conversation_id: UUID
    notice_message: MessageOut


class ResolvedDisclosureItemOut(BaseModel):
    private_detail_id: UUID
    detail_kind: Literal["phone", "written_address", "map_pin"]
    slot_no: int
    status: Literal["active", "unavailable"]
    updated_at: datetime
    retired_at: datetime | None = None
    value: str | dict | None = None


class BuyerDisclosureResultOut(BaseModel):
    request: DisclosureRequestOut
    items: list[ResolvedDisclosureItemOut] = Field(default_factory=list)


class DecideDisclosureOut(BaseModel):
    request: DisclosureRequestOut
    conversation_id: UUID
    notice_message: MessageOut


def _notice_from_row(row: dict, request_kind: str, current_status: str, outcome: str | None) -> MessageOut:
    return MessageOut(
        id=row["id"],
        conversation_id=row["conversation_id"],
        turn_id=row.get("turn_id"),
        client_action_id=None,
        sequence_no=row["sequence_no"],
        message_kind=row["message_kind"],
        body=row.get("body"),
        reply_actions=row.get("reply_actions"),
        disclosure_notice=DisclosureNoticeOut(
            request_id=row["disclosure_request_id"],
            request_kind=request_kind,
            notice_status=outcome or "pending",
            current_status=current_status,
            decision_id=row.get("disclosure_decision_id"),
        ),
        created_at=row["created_at"],
    )


class DisclosureStore:
    def __init__(self, database_url: str, property_client: PropertyClient) -> None:
        self._database_url = database_url
        self._property = property_client

    def _connect(self):
        return psycopg.connect(
            self._database_url,
            connect_timeout=3,
            options="-c statement_timeout=5000",
            row_factory=dict_row,
        )

    def _ensure_buyer_conversation_locked(self, db, listing_id: UUID, buyer_account_id: UUID) -> UUID:
        db.execute(
            """INSERT INTO engagement.conversations (id, listing_id, participant_account_id, chat_kind)
               VALUES (%s, %s, %s, 'buyer_property')
               ON CONFLICT (listing_id, participant_account_id, chat_kind) DO NOTHING""",
            (uuid4(), listing_id, buyer_account_id),
        )
        row = db.execute(
            """SELECT id FROM engagement.conversations
               WHERE listing_id=%s AND participant_account_id=%s AND chat_kind='buyer_property'
               FOR UPDATE""",
            (listing_id, buyer_account_id),
        ).fetchone()
        if row is None:
            raise AccountStoreUnavailable
        return row["id"]

    def _append_disclosure_notice(self, db, conversation_id: UUID, request_id: UUID,
                                  decision_id: UUID | None) -> dict:
        existing = db.execute(
            """SELECT id, conversation_id, turn_id, sequence_no, message_kind, body, reply_actions,
                      disclosure_request_id, disclosure_decision_id, created_at
               FROM engagement.messages
               WHERE conversation_id=%s
                 AND message_kind='disclosure_status'
                 AND (
                     (%s::uuid IS NULL AND disclosure_request_id=%s AND disclosure_decision_id IS NULL)
                     OR
                     (%s::uuid IS NOT NULL AND disclosure_decision_id=%s)
                 )""",
            (conversation_id, decision_id, request_id, decision_id, decision_id),
        ).fetchone()
        if existing is not None:
            return existing

        next_seq = db.execute(
            """SELECT COALESCE(MAX(sequence_no), 0) + 1 AS seq
               FROM engagement.messages
               WHERE conversation_id=%s""",
            (conversation_id,),
        ).fetchone()["seq"]
        row = db.execute(
            """INSERT INTO engagement.messages
               (id, conversation_id, turn_id, sequence_no, message_kind, write_action_id,
                body, reply_actions, disclosure_request_id, disclosure_decision_id)
               VALUES (%s, %s, NULL, %s, 'disclosure_status', %s, NULL, NULL, %s, %s)
               RETURNING id, conversation_id, turn_id, sequence_no, message_kind, body, reply_actions,
                         disclosure_request_id, disclosure_decision_id, created_at""",
            (uuid4(), conversation_id, next_seq, uuid4(), request_id, decision_id),
        ).fetchone()
        db.execute("UPDATE engagement.conversations SET updated_at=now() WHERE id=%s", (conversation_id,))
        return row

    def _request_with_grants(self, db, row: dict) -> DisclosureRequestOut:
        granted_ids: list[UUID] = []
        if row.get("decision_id") is not None and row.get("outcome") == "granted":
            grants = db.execute(
                """SELECT private_detail_id
                   FROM engagement.disclosure_grants
                   WHERE decision_id=%s
                   ORDER BY detail_kind, private_detail_id""",
                (row["decision_id"],),
            ).fetchall()
            granted_ids = [g["private_detail_id"] for g in grants]
        return DisclosureRequestOut(
            id=row["id"],
            listing_id=row["listing_id"],
            buyer_account_id=row["buyer_account_id"],
            request_kind=row["request_kind"],
            status=row["status"],
            requested_at=row["requested_at"],
            decision_id=row.get("decision_id"),
            outcome=row.get("outcome"),
            decided_at=row.get("decided_at"),
            granted_detail_ids=granted_ids,
        )

    def create_request(self, buyer_account_id: UUID, authorization: str,
                       command: CreateDisclosureRequest) -> CreateDisclosureOut:
        self._property.published_summary(authorization, command.listing_id)
        try:
            with self._connect() as db:
                db.isolation_level = psycopg.IsolationLevel.READ_COMMITTED
                with db.transaction():
                    conversation_id = self._ensure_buyer_conversation_locked(
                        db, command.listing_id, buyer_account_id
                    )
                    replay = db.execute(
                        """SELECT r.id, r.listing_id, r.buyer_account_id, r.request_kind, r.status, r.requested_at,
                                  d.id AS decision_id, d.outcome, d.decided_at
                           FROM engagement.disclosure_requests r
                           LEFT JOIN engagement.disclosure_decisions d ON d.request_id=r.id
                           WHERE r.buyer_account_id=%s AND r.action_id=%s""",
                        (buyer_account_id, command.action_id),
                    ).fetchone()
                    if replay is not None:
                        if replay["listing_id"] != command.listing_id or replay["request_kind"] != command.request_kind:
                            raise HTTPException(409, "Action already used for a different disclosure request.",
                                                headers=NO_STORE)
                        notice = self._append_disclosure_notice(db, conversation_id, replay["id"], None)
                        return CreateDisclosureOut(
                            request=self._request_with_grants(db, replay),
                            conversation_id=conversation_id,
                            notice_message=_notice_from_row(
                                notice, replay["request_kind"], replay["status"], None
                            ),
                        )

                    pending = db.execute(
                        """SELECT id FROM engagement.disclosure_requests
                           WHERE listing_id=%s AND buyer_account_id=%s AND request_kind=%s AND status='pending'""",
                        (command.listing_id, buyer_account_id, command.request_kind),
                    ).fetchone()
                    if pending is not None:
                        label = "phone number" if command.request_kind == "phone" else "exact location"
                        raise HTTPException(409, f"A {label} request for this listing is already pending.",
                                            headers=NO_STORE)

                    req_id = uuid4()
                    created = db.execute(
                        """INSERT INTO engagement.disclosure_requests
                           (id, listing_id, buyer_account_id, request_kind, action_id, status)
                           VALUES (%s, %s, %s, %s, %s, 'pending')
                           RETURNING id, listing_id, buyer_account_id, request_kind, status, requested_at""",
                        (req_id, command.listing_id, buyer_account_id, command.request_kind, command.action_id),
                    ).fetchone()
                    notice = self._append_disclosure_notice(db, conversation_id, req_id, None)
                    return CreateDisclosureOut(
                        request=self._request_with_grants(db, created),
                        conversation_id=conversation_id,
                        notice_message=_notice_from_row(notice, created["request_kind"], created["status"], None),
                    )
        except psycopg.errors.UniqueViolation:
            raise HTTPException(409, "A disclosure request for this listing is already pending.",
                                headers=NO_STORE) from None
        except psycopg.Error:
            raise AccountStoreUnavailable from None

    def list_buyer_listing_requests(self, buyer_account_id: UUID, listing_id: UUID) -> list[DisclosureRequestOut]:
        try:
            with self._connect() as db:
                rows = db.execute(
                    """SELECT r.id, r.listing_id, r.buyer_account_id, r.request_kind, r.status, r.requested_at,
                              d.id AS decision_id, d.outcome, d.decided_at
                       FROM engagement.disclosure_requests r
                       LEFT JOIN engagement.disclosure_decisions d ON d.request_id=r.id
                       WHERE r.listing_id=%s AND r.buyer_account_id=%s
                       ORDER BY r.requested_at DESC, r.id DESC""",
                    (listing_id, buyer_account_id),
                ).fetchall()
                return [self._request_with_grants(db, row) for row in rows]
        except psycopg.Error:
            raise AccountStoreUnavailable from None

    def get_buyer_request_result(self, buyer_account_id: UUID, authorization: str,
                                 request_id: UUID) -> BuyerDisclosureResultOut:
        try:
            with self._connect() as db:
                row = db.execute(
                    """SELECT r.id, r.listing_id, r.buyer_account_id, r.request_kind, r.status, r.requested_at,
                              d.id AS decision_id, d.outcome, d.decided_at
                       FROM engagement.disclosure_requests r
                       LEFT JOIN engagement.disclosure_decisions d ON d.request_id=r.id
                       WHERE r.id=%s AND r.buyer_account_id=%s""",
                    (request_id, buyer_account_id),
                ).fetchone()
                if row is None:
                    raise HTTPException(404, "Disclosure request unavailable.", headers=NO_STORE)
                req_out = self._request_with_grants(db, row)
                if req_out.status != "granted" or req_out.decision_id is None:
                    return BuyerDisclosureResultOut(request=req_out, items=[])
                grants = db.execute(
                    """SELECT private_detail_id, detail_kind
                       FROM engagement.disclosure_grants
                       WHERE decision_id=%s
                       ORDER BY detail_kind, private_detail_id""",
                    (req_out.decision_id,),
                ).fetchall()
        except psycopg.Error:
            raise AccountStoreUnavailable from None

        if not grants:
            return BuyerDisclosureResultOut(request=req_out, items=[])
        resolved = self._property.resolve_grants(
            authorization, req_out.listing_id, req_out.request_kind, grants
        )
        items = [ResolvedDisclosureItemOut.model_validate(item) for item in resolved.get("items", [])]
        return BuyerDisclosureResultOut(request=req_out, items=items)

    def list_seller_inbox(self, authorization: str) -> dict:
        listings = self._property.seller_listings(authorization)
        listing_ids = [UUID(item["listing_id"]) for item in listings]
        if not listing_ids:
            return {"listings": [], "requests": []}
        try:
            with self._connect() as db:
                rows = db.execute(
                    """SELECT r.id, r.listing_id, r.buyer_account_id, r.request_kind, r.status, r.requested_at,
                              d.id AS decision_id, d.outcome, d.decided_at
                       FROM engagement.disclosure_requests r
                       LEFT JOIN engagement.disclosure_decisions d ON d.request_id=r.id
                       WHERE r.listing_id = ANY(%s)
                       ORDER BY (r.status = 'pending') DESC, r.requested_at DESC, r.id DESC""",
                    (listing_ids,),
                ).fetchall()
                requests = [self._request_with_grants(db, row) for row in rows]
                return {"listings": listings, "requests": requests}
        except psycopg.Error:
            raise AccountStoreUnavailable from None

    def get_seller_listing_disclosures(self, authorization: str, listing_id: UUID) -> dict:
        details_payload = self._property.seller_details(authorization, listing_id)
        try:
            with self._connect() as db:
                rows = db.execute(
                    """SELECT r.id, r.listing_id, r.buyer_account_id, r.request_kind, r.status, r.requested_at,
                              d.id AS decision_id, d.outcome, d.decided_at
                       FROM engagement.disclosure_requests r
                       LEFT JOIN engagement.disclosure_decisions d ON d.request_id=r.id
                       WHERE r.listing_id=%s
                       ORDER BY (r.status = 'pending') DESC, r.requested_at DESC, r.id DESC""",
                    (listing_id,),
                ).fetchall()
                requests = [self._request_with_grants(db, row) for row in rows]
                return {
                    "listing": details_payload["listing"],
                    "details": details_payload["details"],
                    "requests": requests,
                }
        except psycopg.Error:
            raise AccountStoreUnavailable from None

    def decide_request(self, seller_account_id: UUID, authorization: str,
                       request_id: UUID, command: DecideDisclosureRequest) -> DecideDisclosureOut:
        selected_ids = list(dict.fromkeys(command.private_detail_ids or []))
        if command.outcome == "granted" and not selected_ids:
            raise HTTPException(422, "Select at least one active private detail to grant.", headers=NO_STORE)
        if command.outcome == "declined" and selected_ids:
            raise HTTPException(422, "Declined requests cannot include private details.", headers=NO_STORE)

        try:
            with self._connect() as db:
                replay = db.execute(
                    """SELECT d.id AS decision_id, d.request_id, d.outcome, d.decided_at,
                              r.id, r.listing_id, r.buyer_account_id, r.request_kind, r.status, r.requested_at
                       FROM engagement.disclosure_decisions d
                       JOIN engagement.disclosure_requests r ON r.id=d.request_id
                       WHERE d.seller_account_id=%s AND d.action_id=%s""",
                    (seller_account_id, command.action_id),
                ).fetchone()
                if replay is not None:
                    req_out = self._request_with_grants(db, replay)
                    if (replay["request_id"] != request_id or replay["outcome"] != command.outcome
                            or set(req_out.granted_detail_ids) != set(selected_ids)):
                        raise HTTPException(409, "Action already used for a different disclosure decision.",
                                            headers=NO_STORE)
                    self._property.seller_details(authorization, replay["listing_id"])
                    with db.transaction():
                        conv_id = self._ensure_buyer_conversation_locked(
                            db, replay["listing_id"], replay["buyer_account_id"]
                        )
                        notice = self._append_disclosure_notice(
                            db, conv_id, replay["id"], replay["decision_id"]
                        )
                    return DecideDisclosureOut(
                        request=req_out,
                        conversation_id=conv_id,
                        notice_message=_notice_from_row(
                            notice, replay["request_kind"], replay["status"], replay["outcome"]
                        ),
                    )

                target = db.execute(
                    "SELECT id, listing_id, buyer_account_id, request_kind, status FROM engagement.disclosure_requests WHERE id=%s",
                    (request_id,),
                ).fetchone()
                if target is None:
                    raise HTTPException(404, "Disclosure request unavailable.", headers=NO_STORE)
        except HTTPException:
            raise
        except psycopg.Error:
            raise AccountStoreUnavailable from None

        verified_details: list[dict] = []
        if command.outcome == "granted":
            verified_details = self._property.verify_grant(
                authorization, target["listing_id"], target["request_kind"], selected_ids
            )
        else:
            self._property.seller_details(authorization, target["listing_id"])

        try:
            with self._connect() as db:
                db.isolation_level = psycopg.IsolationLevel.READ_COMMITTED
                with db.transaction():
                    locked = db.execute(
                        """SELECT id, listing_id, buyer_account_id, request_kind, status, requested_at
                           FROM engagement.disclosure_requests
                           WHERE id=%s
                           FOR UPDATE""",
                        (request_id,),
                    ).fetchone()
                    if locked is None:
                        raise HTTPException(404, "Disclosure request unavailable.", headers=NO_STORE)
                    if locked["status"] != "pending":
                        raise HTTPException(409, "This disclosure request has already been decided.",
                                            headers=NO_STORE)

                    decision_id = uuid4()
                    decision = db.execute(
                        """INSERT INTO engagement.disclosure_decisions
                           (id, request_id, request_kind, seller_account_id, action_id, outcome)
                           VALUES (%s, %s, %s, %s, %s, %s)
                           RETURNING id AS decision_id, outcome, decided_at""",
                        (decision_id, request_id, locked["request_kind"], seller_account_id,
                         command.action_id, command.outcome),
                    ).fetchone()
                    if command.outcome == "granted":
                        for item in verified_details:
                            db.execute(
                                """INSERT INTO engagement.disclosure_grants
                                   (decision_id, outcome, request_kind, detail_kind, private_detail_id)
                                   VALUES (%s, 'granted', %s, %s, %s)""",
                                (decision_id, locked["request_kind"], item["detail_kind"], item["id"]),
                            )
                    db.execute(
                        "UPDATE engagement.disclosure_requests SET status=%s WHERE id=%s",
                        (command.outcome, request_id),
                    )
                    conv_id = self._ensure_buyer_conversation_locked(
                        db, locked["listing_id"], locked["buyer_account_id"]
                    )
                    notice = self._append_disclosure_notice(db, conv_id, request_id, decision_id)
                    req_row = {
                        **locked,
                        "status": command.outcome,
                        "decision_id": decision["decision_id"],
                        "outcome": decision["outcome"],
                        "decided_at": decision["decided_at"],
                    }
                    return DecideDisclosureOut(
                        request=self._request_with_grants(db, req_row),
                        conversation_id=conv_id,
                        notice_message=_notice_from_row(
                            notice, locked["request_kind"], command.outcome, command.outcome
                        ),
                    )
        except psycopg.errors.UniqueViolation:
            raise HTTPException(409, "Disclosure decision conflicted with a concurrent update.",
                                headers=NO_STORE) from None
        except psycopg.Error:
            raise AccountStoreUnavailable from None


def disclosure_routes(require_actor, store: DisclosureStore) -> APIRouter:
    router = APIRouter()

    def run_store(action):
        try:
            return action()
        except AccountStoreUnavailable:
            raise HTTPException(503, "Service unavailable", headers=NO_STORE) from None

    @router.post("/disclosures/requests")
    def create_request(command: CreateDisclosureRequest, request: Request, response: Response) -> CreateDisclosureOut:
        account_id = require_actor(request, {"frontend"})
        authorization = request.headers["Authorization"]
        response.headers.update(NO_STORE)
        return run_store(lambda: store.create_request(account_id, authorization, command))

    @router.get("/disclosures/listings/{listing_id}")
    def list_buyer_listing(listing_id: UUID, request: Request, response: Response) -> list[DisclosureRequestOut]:
        account_id = require_actor(request, {"frontend"})
        response.headers.update(NO_STORE)
        return run_store(lambda: store.list_buyer_listing_requests(account_id, listing_id))

    @router.get("/disclosures/requests/{request_id}")
    def get_buyer_result(request_id: UUID, request: Request, response: Response) -> BuyerDisclosureResultOut:
        account_id = require_actor(request, {"frontend"})
        authorization = request.headers["Authorization"]
        response.headers.update(NO_STORE)
        return run_store(lambda: store.get_buyer_request_result(account_id, authorization, request_id))

    @router.get("/seller/disclosures")
    def seller_inbox(request: Request, response: Response) -> dict:
        require_actor(request, {"frontend"})
        authorization = request.headers["Authorization"]
        response.headers.update(NO_STORE)
        return run_store(lambda: store.list_seller_inbox(authorization))

    @router.get("/seller/disclosures/listings/{listing_id}")
    def seller_listing_disclosures(listing_id: UUID, request: Request, response: Response) -> dict:
        require_actor(request, {"frontend"})
        authorization = request.headers["Authorization"]
        response.headers.update(NO_STORE)
        return run_store(lambda: store.get_seller_listing_disclosures(authorization, listing_id))

    @router.post("/seller/disclosures/requests/{request_id}/decide")
    def decide_request(request_id: UUID, command: DecideDisclosureRequest,
                       request: Request, response: Response) -> DecideDisclosureOut:
        account_id = require_actor(request, {"frontend"})
        authorization = request.headers["Authorization"]
        response.headers.update(NO_STORE)
        return run_store(lambda: store.decide_request(account_id, authorization, request_id, command))

    return router
