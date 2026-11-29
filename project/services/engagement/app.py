"""Engagement's internal HTTP API."""

import os
from collections.abc import Collection
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from project.services.engagement.accounts import AccountStore, AccountStoreUnavailable, DisabledAccount
from project.services.engagement.conversations import ConversationStore, conversation_routes
from project.services.engagement.disclosures import DisclosureStore, disclosure_routes
from project.services.engagement.property_client import PropertyClient
from project.services.engagement.inquiry_answers import answer_routes
from project.services.engagement.seller_chat import SellerChatStore
from project.shared.cognito import CognitoVerifier, InvalidAccessToken, VerificationUnavailable
from project.shared.service_auth import SERVICE_TOKEN_HEADER, ServiceAuthenticator
from project.shared.seller_chat import Claim, Conversation, Cursor, FinishTurn, History, SubmitTurn, TurnResult, read_chat_body
from project.shared.seller_proposals import Decision, FinalizeProposal, Proposal


NO_STORE = {"Cache-Control": "no-store"}


class ResolvedAccount(BaseModel):
    account_id: UUID


def build_app(
    store: AccountStore,
    verifier: CognitoVerifier,
    caller_auth: ServiceAuthenticator,
    resolver_callers: Collection[str],
    conversations: ConversationStore | None = None,
    disclosures: DisclosureStore | None = None,
    *,
    seller_chat: SellerChatStore | None = None,
    inquiry_property: PropertyClient | None = None,
) -> FastAPI:
    if isinstance(conversations, SellerChatStore):
        seller_chat, conversations = conversations, None
    app = FastAPI(title="EstateFlow Engagement")

    @app.middleware("http")
    async def no_store(request: Request, call_next):
        response = await call_next(request)
        response.headers.update(NO_STORE)
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, _error: RequestValidationError):
        if "disclosures" in request.url.path:
            detail = "Check the submitted disclosure parameters."
        elif "/seller-chat" in request.url.path:
            detail = "Check the requested parameters."
        else:
            detail = "Check the submitted conversation parameters."
        return JSONResponse({"detail": detail}, status_code=422, headers=NO_STORE)

    def require_actor(request: Request, allowed_callers: Collection[str]) -> UUID:
        credentials = request.headers.getlist(SERVICE_TOKEN_HEADER)
        caller = caller_auth.authenticate(credentials[0]) if len(credentials) == 1 else None
        if caller is None:
            raise HTTPException(401, "Unauthorized", headers=NO_STORE)
        if caller not in allowed_callers:
            raise HTTPException(403, "Forbidden", headers=NO_STORE)

        authorization = request.headers.getlist("Authorization")
        try:
            identity = verifier.verify_bearer(authorization[0] if len(authorization) == 1 else None)
            return store.resolve(identity)
        except InvalidAccessToken:
            raise HTTPException(401, "Unauthorized", headers=NO_STORE) from None
        except DisabledAccount:
            raise HTTPException(403, "Forbidden", headers=NO_STORE) from None
        except (VerificationUnavailable, AccountStoreUnavailable):
            raise HTTPException(503, "Service unavailable", headers=NO_STORE) from None

    require_account = require_actor

    @app.post("/internal/accounts/resolve")
    def resolve_account(request: Request, response: Response) -> ResolvedAccount:
        account_id = require_actor(request, resolver_callers)
        response.headers.update(NO_STORE)
        return ResolvedAccount(account_id=account_id)

    if seller_chat is not None:
        base = "/internal/listings/{listing_id}/seller-chat"

        def require_agent(request: Request):
            return require_account(request, {"agent"})

        async def claim_body(request: Request):
            return await read_chat_body(request, SubmitTurn)

        async def finish_body(request: Request):
            return await read_chat_body(request, FinishTurn)

        @app.post(base)
        def open_chat(listing_id: UUID, account=Depends(require_agent)) -> Conversation:
            return seller_chat.open(account, listing_id)

        @app.get(base + "/{conversation_id}")
        def history(listing_id: UUID, conversation_id: UUID, before: Cursor | None = Query(None),
                    account=Depends(require_agent)) -> History:
            return seller_chat.history(account, listing_id, conversation_id, before)

        @app.post(base + "/{conversation_id}/turns")
        def claim(listing_id: UUID, conversation_id: UUID, account=Depends(require_agent),
                  command=Depends(claim_body)) -> Claim:
            return seller_chat.claim(account, listing_id, conversation_id, command)

        @app.post(base + "/{conversation_id}/turns/{turn_id}/finish")
        def finish(listing_id: UUID, conversation_id: UUID, turn_id: UUID, account=Depends(require_agent),
                   command=Depends(finish_body)) -> TurnResult | None:
            return seller_chat.finish(account, listing_id, conversation_id, turn_id, command)

        proposal_path = base + "/{conversation_id}/proposals/{proposal_id}"

        @app.get(proposal_path)
        def get_proposal(listing_id: UUID, conversation_id: UUID, proposal_id: UUID,
                         account=Depends(require_agent)) -> Proposal:
            return seller_chat.get_proposal(account, listing_id, conversation_id, proposal_id)

        @app.post(proposal_path + "/decision")
        def decide_proposal(listing_id: UUID, conversation_id: UUID, proposal_id: UUID,
                            command: Decision, account=Depends(require_agent)) -> Proposal:
            return seller_chat.decide_proposal(account, listing_id, conversation_id, proposal_id, command)

        @app.post(proposal_path + "/finalize")
        def finalize_proposal(listing_id: UUID, conversation_id: UUID, proposal_id: UUID,
                              command: FinalizeProposal, account=Depends(require_agent)) -> Proposal:
            return seller_chat.finalize_proposal(account, listing_id, conversation_id, proposal_id, command)

    if seller_chat is not None and inquiry_property is not None:
        app.include_router(answer_routes(require_actor, seller_chat, inquiry_property))
    if conversations is not None:
        app.include_router(conversation_routes(require_actor, conversations))
    if disclosures is not None:
        app.include_router(disclosure_routes(require_actor, disclosures))

    return app


def create_app() -> FastAPI:
    db_url = os.environ["ESTATEFLOW_ENGAGEMENT_DATABASE_URL"]
    callers = {
        "frontend": os.environ["ESTATEFLOW_FRONTEND_TO_ENGAGEMENT_TOKEN"],
        "property": os.environ["ESTATEFLOW_PROPERTY_TO_ENGAGEMENT_TOKEN"],
    }
    if os.getenv("ESTATEFLOW_AGENT_TO_ENGAGEMENT_TOKEN"):
        callers["agent"] = os.environ["ESTATEFLOW_AGENT_TO_ENGAGEMENT_TOKEN"]
    disclosures = None
    inquiry_property = None
    property_origin = os.getenv("ESTATEFLOW_PROPERTY_BASE_URL")
    property_token = os.getenv("ESTATEFLOW_ENGAGEMENT_TO_PROPERTY_TOKEN")
    if property_origin and property_token:
        inquiry_property = PropertyClient(property_origin, property_token)
        disclosures = DisclosureStore(db_url, inquiry_property)
    return build_app(
        AccountStore(db_url),
        CognitoVerifier(
            os.environ["ESTATEFLOW_COGNITO_ISSUER"],
            os.environ["ESTATEFLOW_COGNITO_CLIENT_ID"],
            allow_insecure_http=os.getenv("ESTATEFLOW_TEST_ALLOW_HTTP_ISSUER") == "1",
        ),
        ServiceAuthenticator(callers),
        frozenset(callers),
        ConversationStore(db_url),
        disclosures,
        seller_chat=SellerChatStore(db_url),
        inquiry_property=inquiry_property,
    )
