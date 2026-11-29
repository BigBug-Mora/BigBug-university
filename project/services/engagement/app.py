"""Engagement's internal HTTP API."""

import os
from collections.abc import Collection
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from project.services.engagement.accounts import AccountStore, AccountStoreUnavailable, DisabledAccount
from project.services.engagement.conversations import ConversationStore, conversation_routes
from project.shared.cognito import CognitoVerifier, InvalidAccessToken, VerificationUnavailable
from project.shared.service_auth import SERVICE_TOKEN_HEADER, ServiceAuthenticator


NO_STORE = {"Cache-Control": "no-store"}


class ResolvedAccount(BaseModel):
    account_id: UUID


def build_app(
    store: AccountStore,
    verifier: CognitoVerifier,
    caller_auth: ServiceAuthenticator,
    resolver_callers: Collection[str],
    conversations: ConversationStore | None = None,
) -> FastAPI:
    app = FastAPI(title="EstateFlow Engagement")

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, _error: RequestValidationError):
        return JSONResponse({"detail": "Check the submitted conversation parameters."},
                            status_code=422, headers=NO_STORE)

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

    @app.post("/internal/accounts/resolve")
    def resolve_account(request: Request, response: Response) -> ResolvedAccount:
        account_id = require_actor(request, resolver_callers)
        response.headers.update(NO_STORE)
        return ResolvedAccount(account_id=account_id)

    if conversations is not None:
        app.include_router(conversation_routes(require_actor, conversations))

    return app


def create_app() -> FastAPI:
    db_url = os.environ["ESTATEFLOW_ENGAGEMENT_DATABASE_URL"]
    callers = {
        "frontend": os.environ["ESTATEFLOW_FRONTEND_TO_ENGAGEMENT_TOKEN"],
        "property": os.environ["ESTATEFLOW_PROPERTY_TO_ENGAGEMENT_TOKEN"],
    }
    if os.getenv("ESTATEFLOW_AGENT_TO_ENGAGEMENT_TOKEN"):
        callers["agent"] = os.environ["ESTATEFLOW_AGENT_TO_ENGAGEMENT_TOKEN"]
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
    )
