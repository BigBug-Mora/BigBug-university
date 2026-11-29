"""Receiver-scoped, actor-authenticated HTTP calls; no cross-service SQL."""
import json
from dataclasses import dataclass, field
from urllib.parse import urlencode, urlsplit
from uuid import UUID
import httpx2 as httpx
from fastapi import HTTPException
from pydantic import TypeAdapter, ValidationError
from project.shared.chat_evidence import BUYER_EVIDENCE_PATH, BuyerListingEvidence
from project.shared.cognito import InvalidAccessToken, VerificationUnavailable
from project.shared.inquiries import InquiryConfirmationState, InquiryConfirmed, SavedInquiryOffer
from project.shared.service_auth import SERVICE_TOKEN_HEADER
from project.shared.seller_chat import PREPARATION_PATH, Preparation
from project.shared.seller_proposals import APPLY_PROPOSAL_PATH, VALIDATE_PROPOSAL_PATH, AppliedProposal


@dataclass(frozen=True)
class Actor:
    account_id: UUID
    authorization: str = field(repr=False)


class Services:
    def __init__(self, engagement, property_origin, engagement_token, property_token, transport=None):
        for origin in (engagement, property_origin):
            url = urlsplit(origin)
            if (url.scheme not in ("http", "https") or not url.hostname or url.username is not None
                    or url.path not in ("", "/") or url.query or url.fragment):
                raise ValueError("Configure service origins without credentials or paths")
        self.engagement, self.property = engagement.rstrip("/"), property_origin.rstrip("/")
        self.engagement_token, self.property_token = engagement_token, property_token
        self.transport = transport

    def call(self, origin, path, authorization, token, method="GET", *,
             body=None, limit=16384, forward_conflict=False):
        try:
            with httpx.Client(timeout=3, follow_redirects=False, transport=self.transport) as client:
                with client.stream(method, origin + path, headers={
                    "Authorization": authorization, SERVICE_TOKEN_HEADER: token,
                    "Accept-Encoding": "identity",
                }, json=body) as response:
                    if response.status_code in (401, 403, 404):
                        raise HTTPException(response.status_code, "Resource unavailable")
                    if response.status_code == 409 and (
                            forward_conflict or "/seller-chat" in path
                            or "/seller-preparation/proposals/" in path or path.startswith("/internal/seller-inquiries/")):
                        raise HTTPException(409, "Chat action conflicts with current state")
                    if response.status_code == 422 and ("/seller-preparation/proposals/" in path
                                                        or path.startswith("/internal/seller-inquiries/")):
                        raise HTTPException(422, "Check the proposed facts")
                    encoding = response.headers.get("Content-Encoding", "identity").lower()
                    if response.status_code != 200 or encoding != "identity":
                        raise HTTPException(503, "Service unavailable")
                    payload = bytearray()
                    for chunk in response.iter_bytes():
                        if len(payload) + len(chunk) > limit:
                            raise HTTPException(503, "Service unavailable")
                        payload.extend(chunk)
                    return json.loads(payload)
        except (httpx.HTTPError, ValueError):
            raise HTTPException(503, "Service unavailable") from None

    def resolve(self, authorization):
        result = self.call(self.engagement, "/internal/accounts/resolve", authorization,
                           self.engagement_token, "POST")
        try:
            return UUID(result["account_id"])
        except (ValueError, KeyError, TypeError):
            raise HTTPException(503, "Service unavailable") from None

    def seller_chat(self, actor, path, model, *, method="GET", command=None):
        result = self.call(self.engagement, path, actor.authorization, self.engagement_token, method,
                           body=command.model_dump(mode="json") if command is not None else None,
                           limit=65_536)
        return parse_response(model, result)

    def seller_preparation(self, actor, listing_id):
        path = PREPARATION_PATH.format(listing_id=listing_id)
        context = parse_response(Preparation, self.call(self.property, path, actor.authorization, self.property_token))
        if context.listing_id != listing_id:
            raise HTTPException(503, "Service unavailable")
        return context

    def inquiry_review(self, actor, path, model, *, command=None):
        payload = self.call(self.engagement, path, actor.authorization, self.engagement_token,
                            "POST" if command is not None else "GET",
                            body=command.model_dump(mode="json") if command is not None else None)
        if payload is None and "/actions/" in path:
            return None
        return parse_response(model, payload)

    def validate_proposal(self, actor, listing_id, proposal):
        path = VALIDATE_PROPOSAL_PATH.format(listing_id=listing_id)
        result = self.call(self.property, path, actor.authorization, self.property_token, "POST",
                           body=proposal.model_dump(mode="json"))
        parse_response(None, result)

    def apply_proposal(self, actor, proposal):
        path = APPLY_PROPOSAL_PATH.format(listing_id=proposal.listing_id, proposal_id=proposal.id)
        body = proposal.model_dump(mode="json", include={"base_revision_id", "changes"})
        return parse_response(AppliedProposal, self.call(
            self.property, path, actor.authorization, self.property_token, "POST", body=body,
        ))

    def search_published(self, actor, criteria):
        result = self.call(self.property, "/published-listings?" + urlencode(criteria),
                           actor.authorization, self.property_token, limit=2 * 1024 * 1024)
        if not isinstance(result, dict) or not isinstance(result.get("items"), list):
            raise HTTPException(503, "Published search unavailable")
        return result

    def buyer_evidence(self, actor, listing_id: UUID) -> BuyerListingEvidence:
        result = self.call(self.property, BUYER_EVIDENCE_PATH.format(listing_id=listing_id),
                           actor.authorization, self.property_token, limit=256 * 1024)
        try:
            evidence = BuyerListingEvidence.model_validate(result)
        except ValueError:
            raise HTTPException(503, "Listing evidence unavailable") from None
        if evidence.listing_id != listing_id:
            raise HTTPException(503, "Listing evidence unavailable")
        return evidence

    def open_buyer_conversation(self, actor, listing_id: UUID) -> dict:
        result = self.call(self.engagement, "/conversations/buyer-property",
                           actor.authorization, self.engagement_token, "POST",
                           body={"listing_id": str(listing_id)})
        if not isinstance(result, dict) or "id" not in result:
            raise HTTPException(503, "Conversation unavailable")
        return result

    def get_buyer_conversation(self, actor, conversation_id: UUID, listing_id: UUID) -> dict:
        result = self.call(self.engagement, f"/conversations/{conversation_id}?listing_id={listing_id}",
                           actor.authorization, self.engagement_token, limit=512 * 1024)
        if not isinstance(result, dict) or "conversation" not in result:
            raise HTTPException(503, "Conversation unavailable")
        return result

    def saved_inquiry_offer(self, actor, conversation_id, offer_id):
        path = f"/conversations/{conversation_id}/inquiry-offers/{offer_id}"
        payload = self.call(self.engagement, path, actor.authorization, self.engagement_token)
        return parse_response(SavedInquiryOffer, payload)

    def confirm_inquiry(self, actor, conversation_id, offer_id, command):
        path = f"/conversations/{conversation_id}/inquiry-offers/{offer_id}/confirm"
        payload = self.call(self.engagement, path, actor.authorization, self.engagement_token, "POST",
                            body=command.model_dump(mode="json"), forward_conflict=True)
        try:
            return TypeAdapter(InquiryConfirmed | InquiryConfirmationState).validate_python(payload)
        except ValidationError:
            raise HTTPException(503, "Inquiry confirmation unavailable") from None

    def claim_buyer_turn(self, actor, conversation_id: UUID, *, listing_id: UUID,
                         client_action_id: UUID, user_text: str) -> dict:
        result = self.call(self.engagement, f"/conversations/{conversation_id}/turns/claim",
                           actor.authorization, self.engagement_token, "POST",
                           body={"listing_id": str(listing_id),
                                 "client_action_id": str(client_action_id),
                                 "user_text": user_text},
                           limit=512 * 1024, forward_conflict=True)
        if not isinstance(result, dict) or result.get("state") not in ("claimed", "completed"):
            raise HTTPException(503, "Conversation unavailable")
        return result

    def complete_buyer_turn(self, actor, conversation_id: UUID, turn_id: UUID, *, listing_id: UUID,
                            claim_token: UUID, reply_body: str, reply_actions: dict | None) -> dict:
        result = self.call(self.engagement, f"/conversations/{conversation_id}/turns/{turn_id}/complete",
                           actor.authorization, self.engagement_token, "POST",
                           body={"listing_id": str(listing_id), "claim_token": str(claim_token),
                                 "reply_body": reply_body, "reply_actions": reply_actions},
                           limit=256 * 1024, forward_conflict=True)
        if not isinstance(result, dict) or "reply_message" not in result:
            raise HTTPException(503, "Conversation unavailable")
        return result

    def fail_buyer_turn(self, actor, conversation_id: UUID, turn_id: UUID, *, listing_id: UUID,
                        claim_token: UUID, failure_code: str) -> None:
        try:
            self.call(self.engagement, f"/conversations/{conversation_id}/turns/{turn_id}/fail",
                      actor.authorization, self.engagement_token, "POST",
                      body={"listing_id": str(listing_id), "claim_token": str(claim_token),
                            "failure_code": failure_code},
                      forward_conflict=True)
        except HTTPException:
            pass

    def require_revision(self, actor, command):
        showcase = command.job_kind == "generate_showcase"
        path = f"/internal/listings/{command.listing_id}/revisions/{command.listing_revision_id}"
        if showcase:
            path += "?include_showcase=true"
        result = self.call(self.property,
                           path,
                           actor.authorization, self.property_token)
        if not isinstance(result, dict) or (showcase and "expected_showcase_id" not in result):
            raise HTTPException(503, "Service unavailable")
        try:
            pointer = result.pop("expected_showcase_id") if showcase else None
            expected = UUID(pointer) if pointer is not None else None
        except (ValueError, AttributeError, TypeError):
            raise HTTPException(503, "Service unavailable") from None
        if result != {"listing_id": str(command.listing_id), "listing_revision_id": str(command.listing_revision_id)}:
            raise HTTPException(503, "Service unavailable")
        return expected


def parse_response(model, result):
    if model is None and result is None:
        return None
    try:
        return model.model_validate(result)
    except (ValidationError, AttributeError):
        raise HTTPException(503, "Service unavailable") from None


class Authentication:
    def __init__(self, verifier, callers, services):
        self.verifier, self.callers, self.services = verifier, callers, services

    def require(self, request):
        credentials = request.headers.getlist(SERVICE_TOKEN_HEADER)
        if len(credentials) != 1 or self.callers.authenticate(credentials[0]) != "frontend":
            raise HTTPException(401, "Unauthorized")
        values = request.headers.getlist("Authorization")
        try:
            authorization = values[0] if len(values) == 1 else None
            self.verifier.verify_bearer(authorization)
            return Actor(self.services.resolve(authorization), authorization)
        except InvalidAccessToken:
            raise HTTPException(401, "Unauthorized") from None
        except VerificationUnavailable:
            raise HTTPException(503, "Service unavailable") from None
