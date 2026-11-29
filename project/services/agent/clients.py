"""Receiver-scoped, actor-authenticated HTTP calls; no cross-service SQL."""
from dataclasses import dataclass, field
from json import loads
from urllib.parse import urlencode, urlsplit
from uuid import UUID
import httpx2 as httpx
from fastapi import HTTPException
from project.shared.chat_evidence import BUYER_EVIDENCE_PATH, BuyerListingEvidence
from project.shared.cognito import InvalidAccessToken, VerificationUnavailable
from project.shared.service_auth import SERVICE_TOKEN_HEADER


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
             json_body=None, max_bytes=16384, forward_conflict=False):
        try:
            with httpx.Client(timeout=3, follow_redirects=False, transport=self.transport) as client:
                with client.stream(method, origin + path, headers={
                    "Authorization": authorization, SERVICE_TOKEN_HEADER: token,
                }, json=json_body) as response:
                    if response.status_code in (401, 403, 404):
                        raise HTTPException(response.status_code, "Resource unavailable")
                    if forward_conflict and response.status_code == 409:
                        raise HTTPException(409, "Turn conflict")
                    if response.status_code != 200:
                        raise HTTPException(503, "Service unavailable")
                    content = bytearray()
                    for chunk in response.iter_bytes():
                        content.extend(chunk)
                        if len(content) > max_bytes:
                            raise HTTPException(503, "Service unavailable")
                    return loads(content)
        except (httpx.HTTPError, ValueError):
            raise HTTPException(503, "Service unavailable") from None

    def resolve(self, authorization):
        result = self.call(self.engagement, "/internal/accounts/resolve", authorization,
                           self.engagement_token, "POST")
        try:
            return UUID(result["account_id"])
        except (ValueError, KeyError, TypeError):
            raise HTTPException(503, "Service unavailable") from None

    def require_revision(self, actor, command):
        result = self.call(self.property,
                           f"/internal/listings/{command.listing_id}/revisions/{command.listing_revision_id}",
                           actor.authorization, self.property_token)
        if result != {"listing_id": str(command.listing_id), "listing_revision_id": str(command.listing_revision_id)}:
            raise HTTPException(503, "Service unavailable")

    def search_published(self, actor, criteria):
        result = self.call(self.property, "/published-listings?" + urlencode(criteria),
                           actor.authorization, self.property_token, max_bytes=2 * 1024 * 1024)
        if not isinstance(result, dict) or not isinstance(result.get("items"), list):
            raise HTTPException(503, "Published search unavailable")
        return result

    def buyer_evidence(self, actor, listing_id: UUID) -> BuyerListingEvidence:
        result = self.call(self.property, BUYER_EVIDENCE_PATH.format(listing_id=listing_id),
                           actor.authorization, self.property_token, max_bytes=256 * 1024)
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
                           json_body={"listing_id": str(listing_id)})
        if not isinstance(result, dict) or "id" not in result:
            raise HTTPException(503, "Conversation unavailable")
        return result

    def get_buyer_conversation(self, actor, conversation_id: UUID, listing_id: UUID) -> dict:
        result = self.call(self.engagement, f"/conversations/{conversation_id}?listing_id={listing_id}",
                           actor.authorization, self.engagement_token, max_bytes=512 * 1024)
        if not isinstance(result, dict) or "conversation" not in result:
            raise HTTPException(503, "Conversation unavailable")
        return result

    def claim_buyer_turn(self, actor, conversation_id: UUID, *, listing_id: UUID,
                         client_action_id: UUID, user_text: str) -> dict:
        result = self.call(self.engagement, f"/conversations/{conversation_id}/turns/claim",
                           actor.authorization, self.engagement_token, "POST",
                           json_body={"listing_id": str(listing_id),
                                      "client_action_id": str(client_action_id),
                                      "user_text": user_text},
                           max_bytes=512 * 1024, forward_conflict=True)
        if not isinstance(result, dict) or result.get("state") not in ("claimed", "completed"):
            raise HTTPException(503, "Conversation unavailable")
        return result

    def complete_buyer_turn(self, actor, conversation_id: UUID, turn_id: UUID, *, listing_id: UUID,
                            claim_token: UUID, reply_body: str, reply_actions: dict | None) -> dict:
        result = self.call(self.engagement, f"/conversations/{conversation_id}/turns/{turn_id}/complete",
                           actor.authorization, self.engagement_token, "POST",
                           json_body={"listing_id": str(listing_id), "claim_token": str(claim_token),
                                      "reply_body": reply_body, "reply_actions": reply_actions},
                           max_bytes=256 * 1024, forward_conflict=True)
        if not isinstance(result, dict) or "reply_message" not in result:
            raise HTTPException(503, "Conversation unavailable")
        return result

    def fail_buyer_turn(self, actor, conversation_id: UUID, turn_id: UUID, *, listing_id: UUID,
                        claim_token: UUID, failure_code: str) -> None:
        try:
            self.call(self.engagement, f"/conversations/{conversation_id}/turns/{turn_id}/fail",
                      actor.authorization, self.engagement_token, "POST",
                      json_body={"listing_id": str(listing_id), "claim_token": str(claim_token),
                                 "failure_code": failure_code},
                      forward_conflict=True)
        except HTTPException:
            pass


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
